// Synthetic files and flash images for tests. Nothing here is WowWee content: the audio is a counter pattern.
import { makeImage } from "../core/fake-unit.js";
import { GUITAR } from "../core/layout.js";

const le = (...w) => { const b = new Uint8Array(4 * w.length); const v = new DataView(b.buffer); w.forEach((x, i) => v.setUint32(4 * i, x >>> 0, true)); return b; };
const cat = (...parts) => { const n = parts.reduce((a, p) => a + p.length, 0); const o = new Uint8Array(n); let at = 0; for (const p of parts) { o.set(p, at); at += p.length; } return o; };
const str = (s) => Uint8Array.from([...s].map((c) => c.charCodeAt(0)));
const val = (b) => cat(le(b.length), b);

function metaSection(start, { title, artist, declare }) {
  const entries = [[1, val(str(title))], [2, val(str(artist))]];
  if (declare) entries.push([0x10000, val(le(0))]); // patched with the real size later
  const tableLen = 4 + 8 * entries.length;
  let at = start + 16 + tableLen;
  const pairs = [], vals = [];
  for (const [id, v] of entries) { pairs.push(le(id, at)); vals.push(v); at += v.length; }
  const sizeAt = declare ? at - 4 : -1;
  let sec = cat(new Uint8Array(16).fill(0x11), le(entries.length), ...pairs, ...vals);
  const pad = (-sec.length) & 3;
  sec = cat(sec, new Uint8Array(pad));
  return { sec, sizeAt };
}

// A song in the layout shown by the shipped songs ("meta-streams-events") or the original converter ("meta-events-streams").
export function makeSong({ title = "Test Song", artist = "Test Artist", audioBytes = 6000, events = 3, declare = true, order = "streams-first" } = {}) {
  const { sec: meta, sizeAt } = metaSection(0x14, { title, artist, declare });
  const offMeta = 0x14;
  const tableA = 4 + 8 + 16;   // streams table: count, one pair, one 4-word entry
  const tableB = 4 + 8 + 4 + 8 * events;
  const first = offMeta + meta.length;
  const offStreams = order === "streams-first" ? first : first + tableB;
  const offEvents = order === "streams-first" ? first + tableA : first;
  const audioAt = first + tableA + tableB;
  const data = Uint8Array.from({ length: audioBytes }, (_, i) => (i * 7 + 3) & 0xff);
  const audio = cat(le(2, 18750, audioBytes * 2, audioBytes + 4, 507), data);
  const streams = cat(le(1), le(1, offStreams + 12), le(1, audioAt, 1000, 0));
  const track = cat(le(events), ...Array.from({ length: events }, (_, i) => cat(le(i * 100), Uint8Array.of(0x90, 60 + i, 100, 0))));
  const evt = cat(le(1), le(1, offEvents + 12), track);
  const body = order === "streams-first" ? [streams, evt] : [evt, streams];
  const out = cat(str("PJSG"), le(0x00010001, offMeta, offStreams, offEvents), meta, ...body, audio);
  if (declare) new DataView(out.buffer).setUint32(sizeAt, out.length, true);
  return out;
}

export function makeInstrument({ title = "Test Instrument", size = 20000, declare = true } = {}) {
  const { sec: meta, sizeAt } = metaSection(0x14, { title, artist: "-", declare });
  const out = new Uint8Array(size);
  out.set(cat(str("PJIG"), le(0x00010001, 0x14, 0x14 + meta.length, 0x14 + meta.length + 0x40), meta), 0);
  for (let i = 0x14 + meta.length; i < size; i++) out[i] = (i * 13) & 0xff;
  if (declare) new DataView(out.buffer).setUint32(sizeAt, size, true);
  return out;
}

// A whole 8 MiB flash with the guitar's observed shape: info block, an instrument and three songs in their slots, each
// file followed by 0xFF up to the next 4 KiB boundary and then by older, unrelated data (never blank).
export function makeFlash({ songs, instrument } = {}) {
  const img = makeImage();
  let x = 0x9e3779b9;
  const next = () => { x ^= x << 13; x >>>= 0; x ^= x >>> 17; x ^= x << 5; x >>>= 0; return x; };
  for (let a = 0x50000; a < img.length; a++) img[a] = next() & 0xfe; // old data, never 0xFF
  const put = (addr, file) => {
    img.set(file, addr);
    const end = Math.ceil(file.length / 4096) * 4096;
    img.fill(0xff, addr + file.length, addr + end);
  };
  put(0x50000, instrument ?? makeInstrument({ title: "Old Instrument", size: 70000 }));
  const defaults = [
    makeSong({ title: "Old One", audioBytes: 40000, declare: false, order: "events-first" }),
    makeSong({ title: "Old Two", audioBytes: 9000 }),
    makeSong({ title: "Old Three", audioBytes: 12000 }),
  ];
  GUITAR.regions.filter((r) => r.kind === "song").forEach((r, i) => put(r.start, (songs ?? defaults)[i] ?? defaults[i]));
  return img;
}
