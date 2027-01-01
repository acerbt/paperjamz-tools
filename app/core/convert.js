// Chart zip + your own audio -> a song file for one instrument. A port of what the original program's converter does
// (read from the Mac plug-in; docs/CONVERT.md lists each step and how sure we are of it):
//   1. audio to mono, 18750 Hz; 2. scale so the peak is 1.0; 3. turn it DOWN (never up) if it is louder than the
//   reference level; 4. fingerprint it and compare with the chart's fingerprint to get an offset; 5. an offset over 5 s is
//   ignored; a positive offset puts silence in front of the audio, a negative one moves every chart event later;
//   6. IMA-ADPCM; 7. write the chart's part for the chosen instrument (track id 1 guitar, 2 microphone, 3 drums) with the
//   chart's own title, artist and duration, WITHOUT the fingerprint.
import { listZip, readZipEntry } from "./zip.js";
import { parseSong, buildSong, EVENT_RATE } from "./pjsong.js";
import { resample, toMono, toInt16, SONG_RATE } from "./resample.js";
import { encodeFrames } from "./adpcm.js";
import { eventsFromChart } from "./chart.js";
import { fingerprintFromAudio, decodeFingerprint, compareFingerprints, FP_BLOCK } from "./fingerprint.js";

export const INSTRUMENT_IDS = { guitar: 1, mic: 2, drums: 3 };
export const SIG_LETTER = { guitar: "G", mic: "M", drums: "D" };
export const MAX_OFFSET = 5;                    // seconds; the original ignores a bigger offset
export const MIN_QUALITY = 0.4;                 // the original's floor when it must choose between several charts
export const SLOT_BYTES = 0x200000;
const REFERENCE_DB = -28.575862884521484;       // the original's level target (a 32-bit float, 0xc1e49b5e)

// Peak-normalise to +-1.0, clipping anything the scaling pushes past it (as the original does).
export function normalizePeak(x) {
  let peak = 0;
  for (let i = 0; i < x.length; i++) peak = Math.max(peak, Math.abs(x[i]));
  if (peak > 0 && peak !== 1) { const k = 1 / peak; for (let i = 0; i < x.length; i++) x[i] = Math.max(-1, Math.min(1, x[i] * k)); }
  return x;
}

// The level of the loud parts: RMS of each whole 50 ms block, sorted, the value 95% of the way up, in dB.
export function loudnessDb(x, rate = SONG_RATE) {
  const size = Math.floor(rate / 20), blocks = Math.floor(x.length / size);
  if (blocks < 1) throw new Error("there is not enough audio to measure its level");
  const rms = new Float64Array(blocks);
  for (let b = 0; b < blocks; b++) { let s = 0; for (let i = b * size; i < (b + 1) * size; i++) s += x[i] * x[i]; rms[b] = Math.sqrt(s / size); }
  rms.sort();
  return 20 * Math.log10(rms[Math.floor(blocks * 0.95)]);
}

// Gain that brings the loud parts to the reference level; applied only when it is below 1 (never makes anything louder).
export function levelGain(x) {
  const g = 10 ** ((REFERENCE_DB - loudnessDb(x)) / 20);
  return g < 1 ? g : 1;
}

// channels: array of Float32Array at `rate`. -> Float32Array at 18750 Hz, mono.
// level: "peak" (default) scales the peak to full scale and stops; "original" then also turns loud music down to the original
// program's reference level, which comes out quiet; "none" leaves the volume as it is.
export function prepareAudio(channels, rate, level = "peak") {
  const mono = Float32Array.from(toMono(channels));
  const x = rate === SONG_RATE ? mono : resample(mono, rate, SONG_RATE);
  if (level === "none") return x;
  normalizePeak(x);
  if (level !== "original") return x;
  const g = levelGain(x);
  if (g < 1) for (let i = 0; i < x.length; i++) x[i] *= g;
  return x;
}

// Some charts on the server are the template song itself under a .zip name (it starts with "PJS*", not "PK").
export const isBareSong = (b) => b.length > 20 && b[0] === 0x50 && b[1] === 0x4a && b[2] === 0x53 && b[3] === 0x2a;

// Opens a chart zip (or a bare template song): the song, its fingerprint, and which instruments it has a part for.
export async function readChart(zipBytes) {
  let song, file;
  if (isBareSong(zipBytes)) { song = parseSong(zipBytes); file = "(not zipped)"; }
  else {
    const files = listZip(zipBytes).filter((f) => !f.dir && /\.pjs$/i.test(f.name));
    if (files.length !== 1) throw new Error(files.length ? "this zip holds more than one song file, which this program does not know how to choose between" : "this zip holds no song file");
    song = parseSong(await readZipEntry(zipBytes, files[0]));
    file = files[0].name;
  }
  const text = (id) => { const m = song.meta.find(([i]) => i === id); return m ? new TextDecoder("latin1").decode(m[1]) : ""; };
  const fpMeta = song.meta.find(([i]) => i === 0x2000);
  let fingerprint = null, fingerprintError = "";
  if (fpMeta) { try { fingerprint = decodeFingerprint(fpMeta[1]); } catch (e) { fingerprintError = e.message; } }
  const parts = Object.entries(INSTRUMENT_IDS).filter(([, id]) => song.events.some(([t]) => t === id)).map(([n]) => n);
  return { song, title: text(1), artist: text(2), fingerprint, fingerprintError, parts, file };
}

// The offset that lines your audio up with the chart: { offset, quality, used } (`used` false if it was over the limit).
export function findOffset(audio, chart) {
  if (!chart.fingerprint) throw new Error(chart.fingerprintError || "this chart has no fingerprint to line the audio up with");
  const r = compareFingerprints(fingerprintFromAudio(audio), chart.fingerprint);
  return { offset: r.offset, quality: r.quality, used: Math.abs(r.offset) < MAX_OFFSET };
}

const toTicks = (seconds) => Math.trunc(Math.abs(seconds) * EVENT_RATE);

// Applies an offset: > 0 silence in front of the audio, < 0 every chart event later (in 1/18750 s ticks, as the original).
export function applyOffset(audio, events, seconds) {
  if (seconds > 0) {
    const pad = toTicks(seconds), out = new Float32Array(pad + audio.length);
    out.set(audio, pad);
    return { audio: out, events, padded: pad, moved: 0 };
  }
  if (seconds < 0) {
    const d = toTicks(seconds);
    return { audio, events: events.map((r) => [r[0] + d, r[1], r[2], r[3], r[4]]), padded: 0, moved: d };
  }
  return { audio, events, padded: 0, moved: 0 };
}

// chart: from readChart. audio: Float32Array at 18750 Hz from prepareAudio. instrument: "guitar" | "mic" | "drums".
// offset: seconds to apply (positive delays the audio, negative delays the chart's events); see findOffset.
export function makeSongFile(chart, audio, instrument, offset = 0) {
  const id = INSTRUMENT_IDS[instrument];
  if (!id) throw new Error(`unknown instrument ${instrument}`);
  const track = chart.song.events.find(([t]) => t === id);
  if (!track) throw new Error(`this chart has no ${instrument} part (it has: ${chart.parts.join(", ") || "none"})`);
  const done = applyOffset(audio, track[1], offset);
  const pcm = toInt16(done.audio);
  if (pcm.length < 2 * FP_BLOCK) throw new Error("the audio is too short");
  const data = encodeFrames(pcm);
  const song = {
    sig: "PJS" + SIG_LETTER[instrument], version: 0x10001, guid: chart.song.guid,
    meta: chart.song.meta.filter(([i]) => i !== 0x2000).map(([i, v]) => [i, Uint8Array.from(v)]),
    events: [[id, done.events]],
    streams: [{ entry: { id: 1, kind: 1, off: 0, tail: [pcm.length, 0x1000] }, rate: SONG_RATE, nsamples: pcm.length, data }],
  };
  const bytes = buildSong(song);
  return { bytes, seconds: pcm.length / SONG_RATE, padded: done.padded / EVENT_RATE, moved: done.moved / EVENT_RATE, slots: bytes.length / SLOT_BYTES };
}

// A file name the library accepts (letters, digits, space . _ -), without overwriting what is there.
export function songFileName(chart, instrument, taken = []) {
  const clean = (s) => s.replace(/[^A-Za-z0-9 ._-]+/g, "").replace(/\s+/g, " ").trim();
  const base = clean(`${chart.title || "Song"} - ${chart.artist || "Unknown"} ${instrument}`).slice(0, 80) || `song ${instrument}`;
  let name = `${base}.pjs`, n = 2;
  while (taken.some((t) => t.toLowerCase() === name.toLowerCase())) name = `${base} ${n++}.pjs`;
  return name;
}

// A song made from an edited chart (core/chart.js) and the person's own audio (Float32Array at 18750 Hz from prepareAudio).
// offset: seconds, as for makeSongFile (positive delays the audio, negative delays the chart).
export function makeSongFromChart(chart, audio, offset = 0) {
  const id = INSTRUMENT_IDS[chart.instrument];
  if (!id) throw new Error(`unknown instrument ${chart.instrument}`);
  const end = (audio.length + (offset > 0 ? toTicks(offset) : 0)) / EVENT_RATE;          // the song ends where its audio ends
  const done = applyOffset(audio, eventsFromChart({ ...chart, end }), offset);
  const pcm = toInt16(done.audio);
  if (pcm.length < 2 * FP_BLOCK) throw new Error("the audio is too short");
  const guid = chart.guid ? Uint8Array.from(chart.guid) : globalThis.crypto.getRandomValues(new Uint8Array(16));
  const latin1 = (s) => Uint8Array.from(Array.from(String(s), (c) => c.charCodeAt(0) & 255));
  const le32 = (v) => Uint8Array.of(v & 255, (v >>> 8) & 255, (v >>> 16) & 255, (v >>> 24) & 255);
  const song = {
    sig: "PJS" + SIG_LETTER[chart.instrument], version: 0x10001, guid,
    meta: [[0x10000, le32(0)], [0x1000, le32(Math.floor(pcm.length / SONG_RATE))], [1, latin1(chart.title || "Untitled")], [2, latin1(chart.artist || "")]],
    events: [[id, done.events]],
    streams: [{ entry: { id: 1, kind: 1, off: 0, tail: [pcm.length, 0x1000] }, rate: SONG_RATE, nsamples: pcm.length, data: encodeFrames(pcm) }],
  };
  const bytes = buildSong(song);
  return { bytes, seconds: pcm.length / SONG_RATE, padded: done.padded / EVENT_RATE, moved: done.moved / EVENT_RATE, slots: bytes.length / SLOT_BYTES };
}
