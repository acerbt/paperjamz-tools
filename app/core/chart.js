// The chart model behind the editor: what a guitar, microphone or drum song's event track says, as things a person edits
// (tempo changes, time signatures, scale, chords, strum cues, melody notes, markers), and the conversion to and from the
// 8-byte event records in a song file. Conventions are those of the shipped songs and the chart templates; see
// docs/COMPOSE.md and docs/CHART_EDITOR.md. Nothing here has been run on a real instrument.
import { EVENT_RATE } from "./pjsong.js";

export { EVENT_RATE };
export const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
export const ROOT_LOW = 52;                       // chord roots sit in 52..63 (E3 to D#4); shift 1 is an octave higher
export const KEY_LOW = 60;                        // scale notes start in 60..71
export const INSTRUMENTS = { guitar: 1, mic: 2, drums: 3 };
export const SCALE_PRESETS = {
  "Major pentatonic": [0, 2, 4, 7, 9],
  "Minor pentatonic": [0, 3, 5, 7, 10],
  "Blues": [0, 3, 5, 6, 7, 10],
  "Major": [0, 2, 4, 5, 7, 9, 11],
  "Natural minor": [0, 2, 3, 5, 7, 8, 10],
  "Dorian": [0, 2, 3, 5, 7, 9, 10],
  "Mixolydian": [0, 2, 4, 5, 7, 9, 10],
  "Harmonic minor": [0, 2, 3, 5, 7, 8, 11],
};
const BASE_PC = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const ORDER = { tempo: 0, sig: 1, scale: 2, cue: 3, chord: 4, note: 5, mark: 6 };

export class ChartError extends Error {}

// ------------------------------------------------------------------ names
export const noteName = (n) => NAMES[((n % 12) + 12) % 12] + (Math.floor(n / 12) - 1);
export const chordName = (c) => NAMES[c.root] + (c.quality === "minor" ? "m" : "");
export const scaleBase = (tonic) => KEY_LOW + ((((tonic - KEY_LOW) % 12) + 12) % 12);
export const scaleNotes = (s) => s.steps.map((x) => s.base + x);
export const chordNotes = (c) => { const r = ROOT_LOW + ((((c.root - ROOT_LOW) % 12) + 12) % 12) + 12 * (c.shift || 0); return [r, r + (c.quality === "minor" ? 3 : 4), r + 7]; };

export function parsePitchClass(text) {
  const m = /^([A-Ga-g])([#b\u266f\u266d]?)$/.exec(String(text).trim());
  if (!m) throw new ChartError(`cannot read the note "${text}" (try C, F#, Bb)`);
  return (BASE_PC[m[1].toUpperCase()] + ({ "#": 1, "\u266f": 1, b: -1, "\u266d": -1, "": 0 })[m[2]] + 12) % 12;
}

// "F#m7" -> { root: 6, quality: "minor", approx: true }. Only major and minor exist on the instruments; anything richer is the nearest.
export function parseChordSymbol(sym) {
  const m = /^([A-Ga-g])([#b\u266f\u266d]?)(.*)$/.exec(String(sym).trim());
  if (!m) throw new ChartError(`cannot read the chord "${sym}" (try C, Am, F#m7, Bb)`);
  const root = (BASE_PC[m[1].toUpperCase()] + ({ "#": 1, "\u266f": 1, b: -1, "\u266d": -1, "": 0 })[m[2]] + 12) % 12;
  const low = m[3].split("/")[0].toLowerCase();
  const minor = (low.startsWith("m") && !low.startsWith("maj")) || low.startsWith("-") || low.startsWith("dim");
  return { root, quality: minor ? "minor" : "major", approx: !["", "m", "min", "-", "maj", "major", "minor"].includes(low) };
}

// "Am", "A minor", "F#", "Bb major" -> { tonic, mode }
export function parseKey(text) {
  const m = /^([A-Ga-g])([#b\u266f\u266d]?)\s*(minor|min|m|major|maj)?$/.exec(String(text).trim());
  if (!m) throw new ChartError(`cannot read the key "${text}" (try Am, C, F#m, "D minor")`);
  return { tonic: parsePitchClass(m[1] + m[2]), mode: ["m", "min", "minor"].includes(m[3] ?? "") ? "minor" : "major" };
}

// A scale from a list the user typed: note names ("C D# F G") relative to the tonic, or semitone numbers ("0 3 5 7 10").
export function parseScaleText(text, tonic) {
  const parts = String(text).split(/[\s,]+/).filter(Boolean);
  if (!parts.length) throw new ChartError("the scale has no notes");
  const steps = parts.map((p) => (/^\d+$/.test(p) ? Number(p) : (parsePitchClass(p) - tonic + 120) % 12));
  const out = [...new Set(steps)].sort((a, b) => a - b);
  if (out.length > 12 || out.some((s) => s > 24)) throw new ChartError("a scale holds at most twelve different notes");
  return out;
}

export function makeScale(tonic, steps, t = 0) { return { kind: "scale", t, base: scaleBase(tonic), steps: [...steps] }; }
export const scaleTonic = (s) => s.base % 12;
export function presetOf(steps) {
  const key = JSON.stringify(steps);
  return Object.keys(SCALE_PRESETS).find((k) => JSON.stringify(SCALE_PRESETS[k]) === key) ?? null;
}
export const defaultScaleSteps = (instrument, mode = "major") =>
  instrument === "guitar" ? SCALE_PRESETS[mode === "minor" ? "Minor pentatonic" : "Major pentatonic"] : SCALE_PRESETS[mode === "minor" ? "Natural minor" : "Major"];

// ------------------------------------------------------------------ the chart
export function newChart({ title = "", artist = "", instrument = "guitar", bpm = 120, num = 4, den = 4, end = 60, key = null } = {}) {
  if (!INSTRUMENTS[instrument]) throw new ChartError(`unknown instrument ${instrument}`);
  const c = { version: 1, title, artist, instrument, end, origin: 0, nextUid: 1, items: [], sections: {}, guid: null };
  add(c, { kind: "tempo", t: 0, bpm });
  add(c, { kind: "sig", t: 0, num, den });
  if (key) add(c, makeScale(key.tonic, defaultScaleSteps(instrument, key.mode)));
  return c;
}

export function add(chart, item) {
  const it = { ...item, uid: chart.nextUid++ };
  if (!(it.kind in ORDER)) throw new ChartError(`unknown kind ${it.kind}`);
  chart.items.push(it);
  sortItems(chart);
  return it;
}
export function remove(chart, uid) { const n = chart.items.length; chart.items = chart.items.filter((i) => i.uid !== uid); return chart.items.length < n; }
export function sortItems(chart) { chart.items.sort((a, b) => a.t - b.t || ORDER[a.kind] - ORDER[b.kind] || a.uid - b.uid); }
export const itemsOf = (chart, kind) => chart.items.filter((i) => i.kind === kind);
export const byUid = (chart, uid) => chart.items.find((i) => i.uid === uid) ?? null;

// ------------------------------------------------------------------ timing: seconds <-> quarters <-> bars and beats
export class Timing {
  constructor(chart) {
    this.origin = chart.origin || 0;
    const tempo = itemsOf(chart, "tempo").map((x) => ({ t: x.t, bpm: x.bpm }));
    if (!tempo.length) tempo.push({ t: 0, bpm: 120 });
    tempo[0] = { t: Math.min(tempo[0].t, 0), bpm: tempo[0].bpm };          // the first tempo holds from the very start
    this.segs = [];
    let q = 0;
    tempo.forEach((s, i) => {
      this.segs.push({ t: s.t, q, spq: 60 / s.bpm });
      if (i + 1 < tempo.length) q += (tempo[i + 1].t - s.t) / (60 / s.bpm);
    });
    const sigs = itemsOf(chart, "sig").map((x) => ({ t: x.t, num: x.num, den: x.den }));
    this.qOrigin = this.quarters(this.origin);
    let first = { num: 4, den: 4 };
    for (const s of sigs) if (s.t <= this.origin + 1e-9) first = s;
    this.bars = [{ q: this.qOrigin, bar: 1, num: first.num, den: first.den }];
    for (const s of sigs) {
      if (s.t <= this.origin + 1e-9) continue;
      const last = this.bars.at(-1), qs = this.quarters(s.t), len = (last.num * 4) / last.den;
      this.bars.push({ q: qs, bar: last.bar + Math.max(1, Math.ceil((qs - last.q) / len - 1e-6)), num: s.num, den: s.den });
    }
  }
  quarters(t) {
    let s = this.segs[0];
    for (const g of this.segs) if (g.t <= t + 1e-12) s = g;
    return s.q + (t - s.t) / s.spq;
  }
  seconds(q) {
    let s = this.segs[0];
    for (const g of this.segs) if (g.q <= q + 1e-12) s = g;
    return s.t + (q - s.q) * s.spq;
  }
  bpmAt(t) { let s = this.segs[0]; for (const g of this.segs) if (g.t <= t + 1e-12) s = g; return 60 / s.spq; }
  barAtQ(q) { let b = this.bars[0]; for (const x of this.bars) if (x.q <= q + 1e-9) b = x; return b; }
  // { bar, beat, frac, text }: beat counts from 1 in units of the signature's note value; frac is 0..1 through the beat.
  position(t) {
    const q = this.quarters(t);
    if (q < this.qOrigin - 1e-9) {
      const bq = 4 / this.bars[0].den, n = (this.qOrigin - q) / bq;
      return { bar: 0, beat: 0, frac: 0, text: `${n.toFixed(2)} beats before bar 1` };
    }
    const b = this.barAtQ(q), beatQ = 4 / b.den, barQ = b.num * beatQ, into = q - b.q;
    const bars = Math.floor(into / barQ + 1e-9), inBar = into - bars * barQ;
    const beat = Math.floor(inBar / beatQ + 1e-9), frac = Math.max(0, inBar / beatQ - beat);
    return { bar: b.bar + bars, beat: beat + 1, frac, text: `bar ${b.bar + bars} beat ${beat + 1}${frac > 0.004 ? ` + ${Math.round(frac * 100)}%` : ""}` };
  }
  // quarter position of bar `bar`, beat `beat` (1-based, may be fractional)
  quarterAt(bar, beat = 1) {
    let b = this.bars[0];
    for (const x of this.bars) if (x.bar <= bar) b = x;
    return b.q + (bar - b.bar) * ((b.num * 4) / b.den) + (beat - 1) * (4 / b.den);
  }
  timeAt(bar, beat = 1) { return this.seconds(this.quarterAt(bar, beat)); }
  beatQ(t) { return 4 / this.barAtQ(this.quarters(t)).den; }
  // grid lines are multiples of `unit` quarter notes counted from bar 1
  snapQ(q, unit) { return this.qOrigin + Math.round((q - this.qOrigin) / unit) * unit; }
  stepQ(q, unit, dir) {
    const k = (q - this.qOrigin) / unit, r = Math.round(k);
    if (Math.abs(k - r) < 1e-6) return this.qOrigin + (r + dir) * unit;
    return this.qOrigin + (dir > 0 ? Math.ceil(k) : Math.floor(k)) * unit;
  }
}

// ------------------------------------------------------------------ chart -> event records
const tick = (s) => Math.round(s * EVENT_RATE);
const DEFAULT_TEMPO_IN = { guitar: true, mic: false, drums: true };
const DEFAULT_SIG_IN = { guitar: false, mic: false, drums: true };

// -> time-sorted [time@18750, b0, b1, b2, b3] records, in the order the shipped songs use at one instant:
// tempo, time signature, strum cue / markers, note-offs, key note-ons, chord and melody note-ons, all-notes-off.
export function eventsFromChart(chart, opts = {}) {
  const ins = chart.instrument;
  const withTempo = opts.tempo ?? DEFAULT_TEMPO_IN[ins], withSigs = opts.sigs ?? DEFAULT_SIG_IN[ins];
  const out = [];
  let seq = 0;
  const put = (t, prio, rec) => out.push({ t, prio, seq: seq++, rec: [t, ...rec] });
  const end = tick(chart.end);
  if (withTempo) {
    const seen = new Set();
    for (const x of itemsOf(chart, "tempo")) {
      const t = tick(x.t), us = Math.round(60e6 / x.bpm);
      if (seen.has(t)) continue;
      seen.add(t);
      put(t, 0, [0xff, 0x51, 0x03, (us >> 16) & 255]);
      put(t, 0.1, [(us >> 8) & 255, us & 255, 0, 0]);
    }
  }
  if (withSigs) {
    for (const x of itemsOf(chart, "sig")) {
      const t = tick(x.t);
      put(t, 0.2, [0xff, 0x58, 0x04, x.num]);
      put(t, 0.3, [Math.round(Math.log2(x.den)), 24, 8, 0]);
    }
  }
  let prev = [];
  for (const s of itemsOf(chart, "scale")) {
    const t = tick(s.t);
    for (const n of prev) put(t, 2, [0x81, n, 0, 0]);
    prev = scaleNotes(s);
    for (const n of prev) put(t, 3, [0x91, n, 127, 0]);
  }
  for (const n of prev) put(end, 2, [0x81, n, 0, 0]);
  if (ins === "guitar") {
    for (const c of itemsOf(chart, "cue")) put(tick(c.t), 1, [0xb0, 85, 0, 0]);
    let cur = [];
    for (const c of itemsOf(chart, "chord")) {
      const t = tick(c.t);
      for (const n of cur) put(t, 2.5, [0x80, n, 0, 0]);
      cur = chordNotes(c);
      for (const n of cur) put(t, 4, [0x90, n, 127, 0]);
    }
    for (const n of cur) put(end, 2.5, [0x80, n, 0, 0]);
    put(end, 9, [0xb0, 123, 0, 0]);
  } else if (ins === "mic") {
    for (const m of itemsOf(chart, "mark")) put(tick(m.t), 1, [0xb0, m.cc, m.value, 0]);
    for (const n of itemsOf(chart, "note")) {
      const ch = n.ch ?? 0;
      put(tick(n.t), 4, [0x90 | ch, n.pitch, n.vel, 0]);
      put(tick(n.t + n.len), 2.5, [0x80 | ch, n.pitch, 0, 0]);
    }
  } else {
    put(end, 9, [0xb1, 123, 0, 0]);
  }
  for (const r of chart.extra ?? []) put(r[0], 1.5, r.slice(1));
  out.sort((a, b) => a.t - b.t || a.prio - b.prio || a.seq - b.seq);
  return out.map((e) => e.rec);
}

// ------------------------------------------------------------------ event records -> chart
// records: [[time, b0, b1, b2, b3]...] of one track. Anything not understood is kept in chart.extra and written back as it was.
export function chartFromEvents(records, instrument, { title = "", artist = "", guid = null } = {}) {
  const chart = newChart({ title, artist, instrument, end: 0 });
  chart.items = []; chart.nextUid = 1; chart.guid = guid ? [...guid] : null; chart.extra = [];
  const secs = (t) => t / EVENT_RATE;
  const recs = [...records].sort((a, b) => a[0] - b[0]);
  const ons = new Map();                                    // ch0 note-ons waiting for their note-off
  const groups = new Map();                                 // time -> ch0 note-ons at that time (guitar chords)
  const keyOn = new Map();                                  // time -> ch1 note-ons (scale)
  let last = 0;
  for (let i = 0; i < recs.length; i++) {
    const [t, a, b, c, d] = recs[i];
    last = Math.max(last, t);
    if (a === 0xff && b === 0x51 && c === 3 && recs[i + 1] && recs[i + 1][0] === t) {
      const us = (d << 16) | (recs[i + 1][1] << 8) | recs[i + 1][2];
      if (us > 0) add(chart, { kind: "tempo", t: secs(t), bpm: 60e6 / us });
      i++; continue;
    }
    if (a === 0xff && b === 0x58 && c === 4 && recs[i + 1] && recs[i + 1][0] === t) {
      add(chart, { kind: "sig", t: secs(t), num: d, den: 2 ** recs[i + 1][1] });
      i++; continue;
    }
    const hi = a & 0xf0, ch = a & 15;
    if (hi === 0x90 && d === 0 && c > 0) {
      if (ch === 1 && c === 127) { if (!keyOn.has(t)) keyOn.set(t, []); keyOn.get(t).push(b); }          // the scale
      else if (instrument === "mic") { const k = `${ch}:${b}`; if (!ons.has(k)) ons.set(k, []); ons.get(k).push({ t, vel: c, ch }); }
      else if (ch === 0) { if (!groups.has(t)) groups.set(t, []); groups.get(t).push(b); }
      else chart.extra.push([t, a, b, c, d]);
      continue;
    }
    if (hi === 0x80 && instrument === "mic") {
      const o = ons.get(`${ch}:${b}`)?.shift();
      if (o) { add(chart, { kind: "note", t: secs(o.t), len: secs(t - o.t), pitch: b, vel: o.vel, ch }); }
      continue;
    }
    if (hi === 0x80) continue;                              // guitar chords end by themselves when the next one starts; scale notes end at the end
    if ((a === 0xb0 || a === 0xb1) && b === 123) continue;
    if (a === 0xb0 && b === 85 && instrument === "guitar") { add(chart, { kind: "cue", t: secs(t) }); continue; }
    if (a === 0xb0 && instrument === "mic") { add(chart, { kind: "mark", t: secs(t), cc: b, value: c }); continue; }
    chart.extra.push([t, a, b, c, d]);
  }
  for (const [t, notes] of [...groups].sort((x, y) => x[0] - y[0])) {
    const n = [...notes].sort((x, y) => x - y), root = n[0];
    const third = n.find((x) => x - root === 3 || x - root === 4);
    const pc = root % 12, shift = root >= ROOT_LOW + 12 ? 1 : 0;
    if (notes.length !== 3 || !third || !n.includes(root + 7)) chart.extra.push(...notes.map((x) => [t, 0x90, x, 127, 0]));
    else add(chart, { kind: "chord", t: secs(t), root: pc, quality: third - root === 3 ? "minor" : "major", shift });
  }
  for (const [t, notes] of [...keyOn].sort((x, y) => x[0] - y[0])) {
    const n = [...new Set(notes)].sort((x, y) => x - y);
    add(chart, { kind: "scale", t: secs(t), base: n[0], steps: n.map((x) => x - n[0]) });
  }
  if (!itemsOf(chart, "tempo").length) add(chart, { kind: "tempo", t: 0, bpm: 120, synthetic: true });
  if (!itemsOf(chart, "sig").length) add(chart, { kind: "sig", t: 0, num: 4, den: 4, synthetic: true });
  chart.end = secs(last);
  return chart;
}

// ------------------------------------------------------------------ chord chart text
// "key=Am" lines and bars of chords:  | Am | F | C G | Am |   or   Am F C G   (one bar per word).  % repeats the previous bar,
// - (or x, .) holds the previous chord. Placed on the chart's own bars, starting at `startBar`.
export function chordsFromText(chart, text, startBar = 1) {
  const timing = new Timing(chart), chords = [], notes = [];
  let bar = startBar, prevBar = [], key = null, approx = 0;
  for (const raw of String(text).replace(/\u2502/g, "|").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const d = /^(tempo|bpm|time|key|cue)\s*=\s*(\S.*)$/i.exec(line);
    if (d) {
      if (d[1].toLowerCase() === "key") key = parseKey(d[2]);
      else notes.push(`"${line}" was ignored: the tempo, time signature and strum cues come from the chart itself`);
      continue;
    }
    const bars = line.includes("|") ? line.replace(/^\||\|$/g, "").split("|").map((b) => b.trim()) : line.split(/\s+/);
    for (const b of bars) {
      if (!b) continue;
      let toks = b.split(/\s+/);
      if (toks.length === 1 && toks[0] === "%") toks = prevBar;
      prevBar = toks;
      const barQ = timing.quarterAt(bar + 1) - timing.quarterAt(bar), q0 = timing.quarterAt(bar), share = barQ / toks.length;
      toks.forEach((tk, i) => {
        if (["-", "x", "X", "."].includes(tk)) return;
        const p = parseChordSymbol(tk);
        if (p.approx) approx++;
        const prev = chords.at(-1);
        if (prev && prev.root === p.root && prev.quality === p.quality) return;
        chords.push({ kind: "chord", t: timing.seconds(q0 + i * share), root: p.root, quality: p.quality, shift: 0 });
      });
      bar++;
    }
  }
  if (!chords.length) throw new ChartError("the chord text has no chords");
  if (approx) notes.push(`${approx} chord${approx === 1 ? "" : "s"} had more than a major or minor triad; the nearest triad is used`);
  return { chords, endBar: bar, endTime: timing.timeAt(bar), key, notes };
}

// ------------------------------------------------------------------ copy, paste and named sections
const PASTE_KINDS = { guitar: ["chord", "cue"], mic: ["note", "mark"], drums: [] };
export const copyKinds = (chart) => PASTE_KINDS[chart.instrument];

// A clip keeps positions and lengths in quarter notes, so it lands on the beat in a part with another tempo.
export function extractClip(chart, fromBar, toBar, kinds = copyKinds(chart)) {
  if (!(toBar >= fromBar)) throw new ChartError("the last bar must not come before the first");
  const tm = new Timing(chart), q0 = tm.quarterAt(fromBar), q1 = tm.quarterAt(toBar + 1);
  const items = [];
  for (const it of chart.items) {
    if (!kinds.includes(it.kind)) continue;
    const q = tm.quarters(it.t);
    if (q < q0 - 1e-6 || q >= q1 - 1e-6) continue;
    const c = { ...it, dq: q - q0 };
    delete c.uid; delete c.t;
    if (it.kind === "note") { c.lenQ = tm.quarters(it.t + it.len) - q; delete c.len; }
    items.push(c);
  }
  return { lenQ: q1 - q0, beatsFrom: fromBar, barsLong: toBar - fromBar + 1, items };
}

// Places a clip so it starts at time `at` (seconds). `replace` first removes what is in the way. -> the new items.
export function pasteClip(chart, clip, at, { replace = false } = {}) {
  const tm = new Timing(chart), q0 = tm.quarters(at);
  if (replace) {
    const kinds = new Set(clip.items.map((i) => i.kind)), t1 = tm.seconds(q0 + clip.lenQ);
    chart.items = chart.items.filter((i) => !(kinds.has(i.kind) && i.t >= at - 1e-9 && i.t < t1 - 1e-9));
  }
  const made = [];
  for (const c of clip.items) {
    const { dq, lenQ, ...rest } = c, t = tm.seconds(q0 + dq);
    const it = { ...rest, t };
    if (lenQ !== undefined) it.len = tm.seconds(q0 + dq + lenQ) - t;
    made.push(add(chart, it));
  }
  return made;
}

export function saveSection(chart, name, fromBar, toBar) {
  const n = String(name).trim();
  if (!n) throw new ChartError("give the section a name");
  const clip = extractClip(chart, fromBar, toBar);
  if (!clip.items.length) throw new ChartError(`bars ${fromBar} to ${toBar} hold nothing to save`);
  chart.sections[n] = clip;
  return clip;
}

// names: section names in order, laid end to end from `at`. -> { end (seconds), placed }
export function arrange(chart, names, at, { replace = true } = {}) {
  const tm0 = new Timing(chart);
  let q = tm0.quarters(at), placed = 0;
  for (const n of names) {
    const clip = chart.sections[n];
    if (!clip) throw new ChartError(`there is no section called "${n}"`);
    const tm = new Timing(chart);
    placed += pasteClip(chart, clip, tm.seconds(q), { replace }).length;
    q += clip.lenQ;
  }
  return { end: new Timing(chart).seconds(q), placed };
}

// ------------------------------------------------------------------ one line per item, for the list
const mmss = (t) => { const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s.toFixed(3).padStart(6, "0")}`; };
export const clock = mmss;
export function describeItem(chart, it, tm = new Timing(chart)) {
  const pos = tm.position(it.t).text;
  let what;
  switch (it.kind) {
    case "tempo": what = `tempo ${it.bpm.toFixed(2)} BPM`; break;
    case "sig": what = `time signature ${it.num}/${it.den}`; break;
    case "scale": what = `scale ${NAMES[scaleTonic(it)]} ${presetOf(it.steps) ?? "custom"}: ${scaleNotes(it).map((n) => NAMES[n % 12]).join(" ")}`; break;
    case "cue": what = "strum cue"; break;
    case "chord": what = `chord ${chordName(it)}${it.shift ? " (high)" : ""}`; break;
    case "note": what = `note ${noteName(it.pitch)}, ${it.len.toFixed(2)} s, loudness ${it.vel}`; break;
    case "mark": what = `marker CC ${it.cc} = ${it.value}`; break;
    default: what = it.kind;
  }
  return `${mmss(it.t)}, ${pos}: ${what}`;
}
