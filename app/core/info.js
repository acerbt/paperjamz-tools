// Parsing of what a unit holds, from dumps or live reads (ported from paperjamz/dfuprobe.py).
import { crc32 } from "./crc32.js";
import { INFO_TAG } from "./dfu.js";

const u16 = (b, i) => b[i] | (b[i + 1] << 8);
const u32 = (b, i) => (b[i] | (b[i + 1] << 8) | (b[i + 2] << 16) | (b[i + 3] << 24)) >>> 0;

// True if the last 4 bytes (little endian) equal the standard CRC-32 of everything before them
// (the original's blockValid_; that the polynomial is the standard one is still unconfirmed).
export function crcOk(block) {
  if (block.length < 8) return false;
  return crc32(block, 0, block.length - 4) === u32(block, block.length - 4);
}

export function parseInfo(block) {
  const text = Array.from(block.subarray(0, block.length - 4), (c) => String.fromCharCode(c)).join("");
  const strings = (text.match(/[\x20-\x7e]{3,}/g) ?? []).slice(0, 40);
  const tag = String.fromCharCode(...block.subarray(0, 4));
  return {
    tag, tagOk: tag === INFO_TAG,
    u16A: u16(block, 4), u16B: u16(block, 6),
    crcOk: crcOk(block), crcStored: u32(block, block.length - 4), crcComputed: crc32(block, 0, block.length - 4),
    strings, erased: block.every((x) => x === 0xff),
  };
}

const hex8 = (n) => n.toString(16).padStart(8, "0");

export function describeInfo(info) {
  if (info.erased) {
    return [
      "The information block at 0x40000 is blank: every byte is 0xFF.",
      "The original program expects the tag PJPU there, so this unit does not have the usual information block.",
    ];
  }
  const printable = /^[\x20-\x7e]{4}$/.test(info.tag);
  const tag = printable ? `"${info.tag}"` : [...info.tag].map((c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join(" ");
  const lines = [
    `tag ${tag} (${info.tagOk ? "PJPU as expected" : "NOT PJPU"})`,
    `u16 fields after the tag: ${info.u16A}, ${info.u16B} (the app expects 1 and 0)`,
    `trailing CRC-32: stored ${hex8(info.crcStored)}, computed ${hex8(info.crcComputed)} -> ${info.crcOk ? "match" : "no match"}`,
  ];
  for (const s of info.strings) lines.push("text: " + s);
  return lines;
}

// Runs of consecutive blocks that are not all 0xFF. `blocks` is a Map(blockNumber -> Uint8Array).
export function regions(blocks) {
  const used = [...blocks].filter(([, d]) => d.some((x) => x !== 0xff)).map(([b]) => b).sort((a, b) => a - b);
  const runs = [];
  for (const b of used) {
    if (runs.length && b === runs[runs.length - 1][1] + 1) runs[runs.length - 1][1] = b;
    else runs.push([b, b]);
  }
  return runs;
}

// For each non-erased `size`-byte chunk of a dump: { address, crcOk }. The app checks firmware banks this way.
export function chunkCrcs(blob, size = 0x10000) {
  const out = [];
  for (let off = 0; off + size <= blob.length; off += size) {
    const chunk = blob.subarray(off, off + size);
    if (chunk.some((x) => x !== 0xff)) out.push({ address: off, crcOk: crcOk(chunk) });
  }
  return out;
}

export function summarizeExtent(blocks) {
  let top = null;
  for (const [b, d] of blocks) if (d.some((x) => x !== 0xff) && (top === null || b > top)) top = b;
  return top;
}
