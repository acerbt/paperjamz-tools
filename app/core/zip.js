// Lists what is inside a zip file, from its central directory, without unpacking anything. Used to show what a downloaded
// chart zip holds. Reads names, sizes and compression methods only; it never decompresses or runs anything.
const u16 = (d, o) => d[o] | (d[o + 1] << 8);
const u32 = (d, o) => (d[o] | (d[o + 1] << 8) | (d[o + 2] << 16) | (d[o + 3] << 24)) >>> 0;

export function listZip(d) {
  if (!(d instanceof Uint8Array) || d.length < 22) throw new Error("not a zip file (too short)");
  let eocd = -1;
  for (let i = d.length - 22; i >= Math.max(0, d.length - 22 - 65535); i--) if (u32(d, i) === 0x06054b50) { eocd = i; break; }
  if (eocd < 0) throw new Error("not a zip file (no end-of-archive record)");
  const count = u16(d, eocd + 10), start = u32(d, eocd + 16);
  const out = [];
  let o = start;
  for (let i = 0; i < count; i++) {
    if (o + 46 > d.length || u32(d, o) !== 0x02014b50) throw new Error("the zip's file list is damaged");
    const method = u16(d, o + 10), csize = u32(d, o + 20), size = u32(d, o + 24), nl = u16(d, o + 28), xl = u16(d, o + 30), cl = u16(d, o + 32);
    if (o + 46 + nl > d.length) throw new Error("the zip's file list is damaged");
    const name = new TextDecoder().decode(d.subarray(o + 46, o + 46 + nl));
    out.push({ name, size, csize, method, crc: u32(d, o + 16), offset: u32(d, o + 42), dir: name.endsWith("/") });
    o += 46 + nl + xl + cl;
  }
  return out;
}

// Reads one file out of a zip (stored or deflated), checking its CRC-32. Nothing is written anywhere.
import { crc32 } from "./crc32.js";

export async function readZipEntry(d, entry) {
  // `entry` comes from listZip. The local header is re-read for its own name and extra lengths.
  const o = entry.offset;
  if (u32(d, o) !== 0x04034b50) throw new Error("the zip's local header is damaged");
  const start = o + 30 + u16(d, o + 26) + u16(d, o + 28);
  const raw = d.subarray(start, start + entry.csize);
  let out;
  if (entry.method === 0) out = raw.slice();
  else if (entry.method === 8) {
    const ds = new DecompressionStream("deflate-raw");
    const stream = new Blob([raw]).stream().pipeThrough(ds);
    out = new Uint8Array(await new Response(stream).arrayBuffer());
  } else throw new Error(`the zip uses compression method ${entry.method}, which this program does not read`);
  if (out.length !== entry.size) throw new Error("the file inside the zip has the wrong size");
  if (entry.crc !== undefined && crc32(out) !== entry.crc) throw new Error("the file inside the zip fails its CRC-32 check");
  return out;
}
