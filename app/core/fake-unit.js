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
  // Options for write tests: `image` (a flash to start from), `eraseSize` (bytes erased together when a block is
  // programmed; 0x1000 is what the guitar's leftovers suggest), `failBlock` (that block's status comes back as an error),
  // `corruptBlock` (that block is stored wrong), `busyPolls` (how many times a block reports "busy" first) and
  // `manifest` ("idle" returns to dfuIDLE after the closing block, "stuck" stays in dfuMANIFEST-SYNC).
  constructor({ state = 0, badBlock = null, missingOpens = 0, image = null, eraseSize = 0x1000, failBlock = null,
    corruptBlock = null, busyPolls = 0, manifest = "idle" } = {}) {
    Object.assign(this, { image: image ?? makeImage(), state, gen: 0, log: [], badBlock, status: 0, missingOpens, openCount: 0,
      eraseSize, failBlock, corruptBlock, busyPolls, manifest, erased: new Set(), programmed: new Set(), lastBlock: null, writes: [] });
  }
  // NOR flash: a unit that is erased turns to 0xFF, programming can only clear bits. Each erase unit is erased the first
  // time a download touches it, so later blocks of the same download do not wipe earlier ones.
  program(block, data) {
    const addr = block * 0x1000;
    const unit = Math.floor(addr / this.eraseSize);
    if (!this.erased.has(unit)) { this.image.fill(0xff, unit * this.eraseSize, (unit + 1) * this.eraseSize); this.erased.add(unit); }
    // A block sent twice in one download (the original's placeholder, then the real first block) is simply replaced: the
    // unit has to erase it again, which this stands in for.
    if (this.programmed.has(block)) this.image.set(data, addr);
    else for (let i = 0; i < data.length; i++) this.image[addr + i] &= data[i];
    this.programmed.add(block);
    if (this.corruptBlock === block) this.image[addr + 7] ^= 1;
    this.writes.push(block);
  }
  async open() {
    if (this.missingOpens) { this.missingOpens--; throw new UsbError("device not present"); }
    // WinUSB allows one handle at a time: a connection that was never closed locks everyone else out.
    if (this.openCount > 0 && this.singleHandle !== false) throw new UsbError("The unit is in use by another program. Close the original Paper Jamz Pro program and try again.");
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
    if (request === GETSTATUS) {
      if (u.state === 3 || u.state === 4) {
        if (u.busyPolls > 0) { u.busyPolls--; u.state = 4; return Uint8Array.of(u.status, 10, 0, 0, 4, 0); }
        if (u.failBlock !== null && u.failBlock === u.lastBlock) { u.status = 3; u.state = 10; }
        else u.state = 5;
      } else if (u.state === 6 && u.manifest === "idle") u.state = 2;
      return Uint8Array.of(u.status, 0, 0, 0, u.state, 0);
    }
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
    else if (request === ABORT && [3, 5, 6, 7, 9].includes(u.state)) { u.state = 2; u.erased.clear(); u.programmed.clear(); }
  }

  // DFU_DNLOAD. Only the writer module ever calls this.
  async download(block, data) {
    this._alive();
    const u = this.u;
    u.log.push([0x21, 1, block, 0, data.length]);
    if (data.length > 0x1000) throw new UsbError("stall");
    if (data.length === 0) {
      if (u.state !== 5) throw new UsbError("stall");
      u.state = 6; u.erased.clear(); u.programmed.clear();
      return;
    }
    if (u.state !== 2 && u.state !== 5) throw new UsbError("stall");
    if (u.state === 2) { u.erased.clear(); u.programmed.clear(); } // a new download session starts
    u.lastBlock = block;
    if (u.failBlock !== block) u.program(block, data);
    u.state = 3;
  }
}
export { DfuError };
