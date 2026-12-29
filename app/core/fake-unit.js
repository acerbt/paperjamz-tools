// A simulated unit for tests and for running the app with no hardware. It holds no proprietary data:
// the image is synthetic. Behaviour mirrors what the real guitar did in docs/DEVICE.md (state machine, re-enumeration).
import { DETACH, CLRSTATUS, ABORT, UPLOAD, GETSTATE, GETSTATUS, DfuError } from "./dfu.js";
import { crc32 } from "./crc32.js";

export class UsbError extends Error { constructor(m) { super(m); this.name = "UsbError"; } }

export function makeImage() {
  const img = new Uint8Array(0x800000).fill(0xff);   // 8 MiB, like the real flash is believed to be
  for (let i = 0; i < 0x1000; i++) img[0x1000 + i] = i & 0xff;
  img.fill(0, 0x2000, 0x3000);
  const info = new Uint8Array(0x1000);
  info.set([..."PJPU"].map((c) => c.charCodeAt(0)), 0);
  info[4] = 1;
  info.set([..."Paper Jamz Pro Guitar\0"].map((c) => c.charCodeAt(0)), 16);
  info.set([..."1.02\0"].map((c) => c.charCodeAt(0)), 48);
  new DataView(info.buffer).setUint32(0x1000 - 4, crc32(info, 0, 0x1000 - 4), true);
  img.set(info, 0x40000);
  return img;
}

export class FakeUnit {
  constructor({ state = 0, badBlock = null, missingOpens = 0 } = {}) {
    Object.assign(this, { image: makeImage(), state, gen: 0, log: [], badBlock, status: 0, missingOpens, openCount: 0 });
  }
  async open() {
    if (this.missingOpens) { this.missingOpens--; throw new UsbError("device not present"); }
    return new FakeTransport(this, this.gen);
  }
}

class FakeTransport {
  constructor(unit, gen) { this.u = unit; this.gen = gen; unit.openCount++; }
  async close() { this.u.openCount--; }
  _alive() { if (this.gen !== this.u.gen) throw new UsbError("device went away"); }

  async controlIn(request, value, length) {
    this._alive();
    const u = this.u;
    u.log.push([0xa1, request, value, 0, length]);
    if (request === GETSTATE) return Uint8Array.of(u.state);
    if (request === GETSTATUS) return Uint8Array.of(u.status, 0, 0, 0, u.state, 0);
    if (request === UPLOAD) {
      if (u.state !== 2 && u.state !== 9) throw new UsbError("stall");
      const addr = value * 0x1000;
      if (addr + length > u.image.length) throw new UsbError("stall");
      u.state = 9;
      u.status = u.badBlock === value ? 5 : 0;
      return u.image.slice(addr, addr + length);
    }
    throw new UsbError("stall");
  }

  async controlOut(request, value = 0) {
    this._alive();
    const u = this.u;
    u.log.push([0x21, request, value, 0, 0]);
    if (request === DETACH && (u.state === 0 || u.state === 2)) { u.state = u.state === 0 ? 2 : 0; u.gen++; }
    else if (request === CLRSTATUS && u.state === 10) { u.state = 2; u.status = 0; }
    else if (request === ABORT && [3, 5, 6, 7, 9].includes(u.state)) u.state = 2;
  }
}
export { DfuError };
