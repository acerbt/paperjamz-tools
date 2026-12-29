// Read-only DFU 1.1 layer for Paper Jamz Pro units (ported from paperjamz/dfuprobe.py; see docs/DEVICE.md).
//
// The host (native side) supplies a Transport with two async methods and nothing else:
//     controlIn(request, value, length)  -> Uint8Array   (class request, device to host, bmRequestType 0xA1, wIndex 0)
//     controlOut(request, value)         -> void         (class request, host to device, bmRequestType 0x21, no data)
//     close()                            -> void
// There is deliberately no DNLOAD (0x21/1) here, and `Dfu.out` refuses it, so nothing in this file can write to a unit.
// A future write layer must live in its own module and need a separate, explicit user go-ahead.

export const VID = 0x1a88;
export const PIDS = { 0x000a: "microphone", 0x000b: "guitar", 0x000c: "drums" };
export const BLOCK = 0x1000;
export const INFO_ADDR = 0x40000;
export const INFO_TAG = "PJPU";

export const DETACH = 0, DNLOAD = 1, UPLOAD = 2, GETSTATUS = 3, CLRSTATUS = 4, GETSTATE = 5, ABORT = 6;
export const STATE_NAMES = ["appIDLE", "appDETACH", "dfuIDLE", "dfuDNLOAD-SYNC", "dfuDNBUSY", "dfuDNLOAD-IDLE",
  "dfuMANIFEST-SYNC", "dfuMANIFEST", "dfuMANIFEST-WAIT-RESET", "dfuUPLOAD-IDLE", "dfuERROR"];
const SAFE_OUT = new Set([DETACH, CLRSTATUS, ABORT]);

export class DfuError extends Error {
  constructor(message) { super(message); this.name = "DfuError"; }
}

const sleepReal = (ms) => new Promise((r) => setTimeout(r, ms));

export class Dfu {
  constructor(transport) { this.t = transport; }

  async close() {
    try { await this.t.close(); } catch { /* the unit may already be gone */ }
  }

  async getState() {
    const d = await this.t.controlIn(GETSTATE, 0, 1);
    if (d.length !== 1) throw new DfuError(`GETSTATE returned ${d.length} bytes`);
    return d[0];
  }

  async getStatus() {
    const d = await this.t.controlIn(GETSTATUS, 0, 6);
    if (d.length !== 6) throw new DfuError(`GETSTATUS returned ${d.length} bytes`);
    // The DFU spec says the 3-byte poll timeout is little endian; the original app assembles it big endian.
    // Both are kept until a real reply settles which one the unit means.
    return {
      status: d[0],
      pollLE: d[1] | (d[2] << 8) | (d[3] << 16),
      pollBE: (d[1] << 16) | (d[2] << 8) | d[3],
      state: d[4], string: d[5], raw: Uint8Array.from(d),
    };
  }

  async upload(block) {
    if (!Number.isInteger(block) || block < 0 || block > 0xffff) throw new DfuError(`block number ${block} does not fit in 16 bits`);
    const d = await this.t.controlIn(UPLOAD, block, BLOCK);
    if (d.length !== BLOCK) throw new DfuError(`UPLOAD of block ${block} returned ${d.length} bytes, expected ${BLOCK}`);
    return d;
  }

  async out(request) {
    if (!SAFE_OUT.has(request)) throw new DfuError(`refusing to send DFU request ${request} (only detach, clrstatus, abort are allowed)`);
    await this.t.controlOut(request, 0);
  }
  detach() { return this.out(DETACH); }
  clrStatus() { return this.out(CLRSTATUS); }
  abort() { return this.out(ABORT); }
}

// From Device::changeMode_: drive the unit to appIDLE (target 0) or dfuIDLE (target 2).
// `open()` must return a fresh Transport each time (the unit re-enumerates after a reset).
export async function changeMode(open, target, { timeoutMs = 5000, stepMs = 100, log = () => {}, sleep = sleepReal } = {}) {
  if (target !== 0 && target !== 2) throw new DfuError("target must be 0 (appIDLE) or 2 (dfuIDLE)");
  let dfu = null;
  for (let waited = 0; waited < timeoutMs; waited += stepMs) {
    try {
      if (dfu === null) dfu = new Dfu(await open());
      const state = await dfu.getState();
      log(`state ${state} (${STATE_NAMES[state] ?? "?"})`);
      if (state === 0) {
        if (target === 0) return dfu;
        log("appIDLE: sending DFU_DETACH");
        await dfu.detach();
      } else if (state === 2) {
        if (target === 2) return dfu;
        log("dfuIDLE: sending DFU_DETACH to go back to normal mode");
        await dfu.detach();
      } else if (state === 10) {
        log("dfuERROR: sending DFU_CLRSTATUS");
        await dfu.clrStatus();
      } else if (state === 3 || state === 5 || state === 6 || state === 7 || state === 9) {
        log(`state ${state}: sending DFU_ABORT`);
        await dfu.abort();
      } // states 1, 4 and 8 mean "wait"
    } catch (e) {
      // After DETACH the unit resets itself, so the next transfer is expected to fail.
      if (!(e instanceof DfuError) && e?.name !== "UsbError") throw e;
      // Another program (or a connection of ours that was never closed) holds the unit: waiting will not help.
      if (/in use by another program/i.test(e.message)) { if (dfu) await dfu.close(); throw e; }
      log(`device not answering (${e.message}); looking for it again`);
      if (dfu) await dfu.close();
      dfu = null;
    }
    await sleep(stepMs);
  }
  throw new DfuError(`Timeout waiting for device to get to ${target === 2 ? "dfuIDLE" : "appIDLE"}.`);
}

// Drive the unit back to normal mode and CLOSE the connection that comes back. changeMode returns an open connection, and
// WinUSB lets only one be open: callers that drop it lock every later open out ("in use by another program").
export async function leaveDfu(open, opts) {
  const dfu = await changeMode(open, 0, opts);
  await dfu.close();
}

// Read `count` 4 KiB blocks from `firstBlock`; any non-zero DFU status stops the read, as in the original.
export async function* readBlocks(dfu, firstBlock, count, progress) {
  for (let i = 0; i < count; i++) {
    const b = firstBlock + i;
    const data = await dfu.upload(b);
    const st = await dfu.getStatus();
    if (st.status !== 0) throw new DfuError(`DFU status is not ok! (block ${b}, status ${st.status})`);
    if (progress) progress(b, i + 1, count);
    yield [b, data];
  }
}

export async function readBytes(dfu, addr, size, progress) {
  if (size <= 0) return new Uint8Array(0);
  const first = addr >>> 12, last = (addr + size - 1) >>> 12;
  const out = new Uint8Array((last - first + 1) * BLOCK);
  let at = 0;
  for await (const [, data] of readBlocks(dfu, first, last - first + 1, progress)) { out.set(data, at); at += BLOCK; }
  const skip = addr - first * BLOCK;
  return out.slice(skip, skip + size);
}
