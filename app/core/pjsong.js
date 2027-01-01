// Read and write whole .pjs / .pjd song containers (port of paperjamz/pjs.py: parse, build, makeSong).
// Layout (little-endian u32): signature, version, offsets of the meta, stream and event sections; see docs/FORMAT.md.
import { SPF } from "./adpcm.js";

export const EVENT_RATE = 18750;
const u32 = (d, o) => (d[o] | (d[o + 1] << 8) | (d[o + 2] << 16) | (d[o + 3] << 24)) >>> 0;
const pad4 = (n) => -n & 3;
const w32 = (arr, v) => arr.push(v & 255, (v >>> 8) & 255, (v >>> 16) & 255, (v >>> 24) & 255);

export function parseSong(d) {
  const sig = String.fromCharCode(...d.subarray(0, 4));
  if (!/^PJS[GDM*]$/.test(sig)) throw new Error("This is not a Paper Jamz song file.");
  const version = u32(d, 4), offMeta = u32(d, 8), offStreams = u32(d, 12), offEvents = u32(d, 16);
  if (Math.max(offMeta, offStreams, offEvents) > d.length) throw new Error("The song file's section table points outside the file.");
  const song = { sig, version, guid: d.slice(offMeta, offMeta + 16) };
  let p = offMeta + 16;
  const nm = u32(d, p);
  song.meta = [];
  for (let i = 0; i < nm; i++) {
    const id = u32(d, p + 4 + 8 * i), off = u32(d, p + 8 + 8 * i), ln = u32(d, off);
    song.meta.push([id, d.slice(off + 4, off + 4 + ln)]);
  }
  const ns = u32(d, offStreams);
  const pairs = [];
  for (let i = 0; i < ns; i++) pairs.push([u32(d, offStreams + 4 + 8 * i), u32(d, offStreams + 8 + 8 * i)]);
  song.streams = pairs.map(([id, off], i) => {
    const nxt = i + 1 < pairs.length ? pairs[i + 1][1] : offEvents;
    const words = [];
    for (let o = off; o + 4 <= nxt; o += 4) words.push(u32(d, o));
    const entry = { id, kind: words[0], off: words[1], tail: words.slice(2) };
    const o = entry.off;
    if (u32(d, o) !== 2 || u32(d, o + 16) !== SPF) throw new Error("An audio stream in this song is not in the expected format.");
    const rate = u32(d, o + 4), nsamples = u32(d, o + 8), nb = u32(d, o + 12);
    return { entry, rate, nsamples, data: d.slice(o + 20, o + 16 + nb) };
  });
  const ne = u32(d, offEvents);
  song.events = [];
  for (let i = 0; i < ne; i++) {
    const tid = u32(d, offEvents + 4 + 8 * i), off = u32(d, offEvents + 8 + 8 * i), cnt = u32(d, off), recs = [];
    for (let k = 0; k < cnt; k++) { const r = off + 4 + 8 * k; recs.push([u32(d, r), d[r + 4], d[r + 5], d[r + 6], d[r + 7]]); }
    song.events.push([tid, recs]);
  }
  return song;
}

export function buildSong(song) {
  const out = [];
  const meta = song.meta, tabLen = 4 + 8 * meta.length, offMeta = 0x14;
  const metaBytes = [...song.guid];
  w32(metaBytes, meta.length);
  let rel = 16 + tabLen;
  const vals = [];
  const ptrs = [];
  for (const [id, v] of meta) { ptrs.push([id, rel + vals.length]); w32(vals, v.length); vals.push(...v); }
  for (const [id, r] of ptrs) { w32(metaBytes, id); w32(metaBytes, offMeta + r); }
  metaBytes.push(...vals);
  while (metaBytes.length & 3) metaBytes.push(0);
  const offStreams = offMeta + metaBytes.length;
  const streams = song.streams, tracks = song.events, nSt = streams.length;
  const stLen = 4 + 8 * nSt + streams.reduce((n, s) => n + 8 + 4 * s.entry.tail.length, 0);
  const offEvents = offStreams + stLen;
  const evLen = 4 + 8 * tracks.length + tracks.reduce((n, [, r]) => n + 4 + 8 * r.length, 0);
  let pos = offEvents + evLen;
  const blobs = [], soffs = [];
  streams.forEach((s, i) => {
    soffs.push(pos);
    const blob = [];
    for (const v of [2, s.rate, s.nsamples, s.data.length + 4, SPF]) w32(blob, v);
    for (const b of s.data) blob.push(b);
    if (i !== nSt - 1) for (let k = pad4(blob.length); k > 0; k--) blob.push(0);
    blobs.push(blob); pos += blob.length;
  });
  const st = [];
  w32(st, nSt);
  let p = offStreams + 4 + 8 * nSt;
  for (const s of streams) { w32(st, s.entry.id); w32(st, p); p += 8 + 4 * s.entry.tail.length; }
  streams.forEach((s, i) => { w32(st, s.entry.kind); w32(st, soffs[i]); for (const t of s.entry.tail) w32(st, t); });
  const ev = [];
  w32(ev, tracks.length);
  p = offEvents + 4 + 8 * tracks.length;
  for (const [tid, recs] of tracks) { w32(ev, tid); w32(ev, p); p += 4 + 8 * recs.length; }
  for (const [, recs] of tracks) { w32(ev, recs.length); for (const r of recs) { w32(ev, r[0]); ev.push(r[1], r[2], r[3], r[4]); } }
  const head = [...Array.from(song.sig, (c) => c.charCodeAt(0))];
  for (const v of [song.version, offMeta, offStreams, offEvents]) w32(head, v);
  const bytes = Uint8Array.from([...head, ...metaBytes, ...st, ...ev, ...blobs.flat()]);
  let at = offMeta + 16 + 4 + 8 * meta.length;       // id 0x10000 holds the total file size
  for (const [id, v] of meta) {
    if (id === 0x10000) { new DataView(bytes.buffer).setUint32(at + 4, bytes.length, true); break; }
    at += 4 + v.length;
  }
  return bytes;
}

const latin1 = (s) => Uint8Array.from(Array.from(s, (c) => c.charCodeAt(0) & 255));
const le32 = (v) => { const a = []; w32(a, v); return Uint8Array.from(a); };

// streams: [{ rate, nsamples, data }]; events: [[time, b0, b1, b2, b3]...] time-sorted. guid: 16 bytes.
export function makeSong(sig, title, artist, guid, streams, events, endTime = null) {
  const n0 = Math.floor((streams[0].nsamples * EVENT_RATE) / streams[0].rate);
  const end = endTime ?? n0;
  const meta = [[0x10000, le32(0)], [0x1000, le32(Math.floor(end / EVENT_RATE))], [1, latin1(title)], [2, latin1(artist)]];
  return {
    sig, version: 0x10001, guid, meta, events: [[1, events]],
    streams: streams.map((s, i) => ({ entry: { id: i + 1, kind: 1, off: 0, tail: [end, 0x1000] }, rate: s.rate, nsamples: s.nsamples, data: s.data })),
  };
}
