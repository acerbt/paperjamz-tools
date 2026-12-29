// Read-only backup of a unit's whole flash. Nothing here can write to a unit.
import { readBlocks, BLOCK } from "./dfu.js";

// The guitar's flash is probably 8 MiB (three 0x230000 song slots end at 0x7C0000). That is inferred, not verified:
// if the unit stops answering earlier, the backup says exactly where and is marked incomplete.
export const FLASH_GUESS = 0x800000;

export async function sha256Hex(bytes) {
  const d = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Reads [start, end) block by block. On any failure returns what was read so far.
export async function readRange(dfu, start, end, onProgress = () => {}) {
  const first = start / BLOCK, count = (end - start) / BLOCK;
  const out = new Uint8Array(end - start);
  let got = 0;
  try {
    for await (const [b, data] of readBlocks(dfu, first, count)) {
      out.set(data, (b - first) * BLOCK);
      got++;
      onProgress(got, count);
    }
  } catch (e) {
    return { data: out.subarray(0, got * BLOCK), complete: false, error: e.message };
  }
  return { data: out, complete: true };
}

function firstDifference(a, b) {
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return i;
  return -1;
}

// Reads the whole flash `passes` times and requires every pass to be identical, so a flaky read cannot become a "backup".
export async function backupFlash(dfu, { end = FLASH_GUESS, passes = 2, onProgress = () => {} } = {}) {
  let reference = null;
  for (let pass = 1; pass <= passes; pass++) {
    const r = await readRange(dfu, 0, end, (done, total) => onProgress({ pass, passes, done, total }));
    if (!r.complete) {
      return { ok: false, reason: `the read stopped at 0x${r.data.length.toString(16)}: ${r.error}`, data: r.data, size: r.data.length, sha256: await sha256Hex(r.data) };
    }
    if (reference === null) { reference = r.data; continue; }
    const at = firstDifference(reference, r.data);
    if (at >= 0) {
      return { ok: false, reason: `two reads of the same flash disagree, first at 0x${at.toString(16)}`, data: reference, size: reference.length, sha256: await sha256Hex(reference) };
    }
  }
  return { ok: true, data: reference, size: reference.length, sha256: await sha256Hex(reference), passes };
}
