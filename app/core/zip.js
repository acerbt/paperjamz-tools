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
    out.push({ name, size, csize, method, dir: name.endsWith("/") });
    o += 46 + nl + xl + cl;
  }
  return out;
}
