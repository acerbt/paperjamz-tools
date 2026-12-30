// Reader for the firmware container (.pjf, magic "PJFF"); a port of paperjamz/pjf.py. Read-only: it never decodes or
// changes the payload (the sections are the 64 KiB firmware banks exactly as they are stored in the unit's flash).
import { crc32 } from "./crc32.js";

export const SECTION_SIZE = 0x10000;
const u32 = (d, o) => (d[o] | (d[o + 1] << 8) | (d[o + 2] << 16) | (d[o + 3] << 24)) >>> 0;
const text = (d, o, n) => String.fromCharCode(...d.subarray(o, o + n));

// -> { ok, problems[], sections: [{ index, bank, deviceCode, version, built, start, payload, crcOk }] }
export function parsePjf(d) {
  const r = { ok: false, problems: [], sections: [] };
  const bad = (m) => { r.problems.push(m); return r; };
  if (!(d instanceof Uint8Array) || d.length < 0x10 || text(d, 0, 4) !== "PJFF") return bad("Not a Paper Jamz firmware file (it does not start with PJFF).");
  const count = u32(d, 8), headerLen = u32(d, 12);
  if (count < 1 || count > 16 || headerLen > d.length) return bad("The firmware file header is not plausible.");
  if (d.length !== headerLen + count * SECTION_SIZE) return bad(`The file holds ${d.length - headerLen} bytes of firmware but ${count} section(s) need ${count * SECTION_SIZE}: it looks cut short or changed.`);
  for (let i = 0; i < count; i++) {
    const off = u32(d, 0x10 + 8 * i);
    if (off + 4 > d.length) return bad("A section header points outside the file.");
    const n = u32(d, off);
    if (n > 32 || off + 4 + 8 * n > d.length) return bad("A section header is not plausible.");
    const f = {};
    for (let k = 0; k < n; k++) {
      const tag = u32(d, off + 4 + 8 * k) & 0xffff, vo = u32(d, off + 8 + 8 * k);
      if (vo + 4 > d.length) return bad("A section field points outside the file.");
      const ln = u32(d, vo);
      if (vo + 4 + ln > d.length) return bad("A section field runs past the end of the file.");
      f[tag] = d.subarray(vo + 4, vo + 4 + ln);
    }
    const num = (k) => (f[k] && f[k].length === 4 ? u32(f[k], 0) : null);
    const str = (k) => (f[k] ? text(f[k], 0, f[k].length) : null);
    const payload = d.subarray(headerLen + i * SECTION_SIZE, headerLen + (i + 1) * SECTION_SIZE);
    r.sections.push({
      index: i, bank: num(2), deviceCode: (str(3) ?? "").replace(/^0+/, ""), version: str(4), built: str(5), start: num(6), payload,
      crcOk: crc32(payload, 0, SECTION_SIZE - 4) === u32(payload, SECTION_SIZE - 4),
    });
  }
  r.ok = true;
  return r;
}
