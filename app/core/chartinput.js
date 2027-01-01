// Reading what a person types into the chart editor: times, and the new value of one item. Pure functions, no page.
import { ChartError, NAMES, SCALE_PRESETS, parseChordSymbol, parsePitchClass, parseScaleText, scaleBase, noteName } from "./chart.js";

// "2:05.5" minutes and seconds; "125.5s" seconds; "5" bar 5; "5.2" bar 5 beat 2; "5.2.50" bar 5 beat 2 and a half.
export function parseTimeText(text, tm) {
  const s = String(text).trim();
  let m;
  if ((m = /^(\d+):(\d{1,2}(?:\.\d+)?)$/.exec(s))) return Number(m[1]) * 60 + Number(m[2]);
  if ((m = /^(\d+(?:\.\d+)?)\s*s$/i.exec(s))) return Number(m[1]);
  if ((m = /^(\d+)(?:\.(\d+)(?:\.(\d+))?)?$/.exec(s))) {
    const bar = Number(m[1]), beat = m[2] ? Number(m[2]) : 1, pct = m[3] ? Number(m[3]) / 100 : 0;
    if (bar < 1 || beat < 1) throw new ChartError("bars and beats count from 1");
    return tm.timeAt(bar, beat + pct);
  }
  throw new ChartError(`cannot read the time "${text}". Use 2:05.5, 125.5s, 5 (bar 5), 5.2 (bar 5 beat 2) or 5.2.50`);
}

// A note as typed: "C4", "F#3", "Bb4" (middle C is C4 = 60) or a MIDI number.
export function parseNoteText(text) {
  const s = String(text).trim();
  if (/^\d+$/.test(s)) { const n = Number(s); if (n > 127) throw new ChartError("notes go up to 127"); return n; }
  const m = /^([A-Ga-g][#b\u266f\u266d]?)(-?\d)$/.exec(s);
  if (!m) throw new ChartError(`cannot read the note "${text}" (try C4, F#3, Bb4 or a number)`);
  const n = (Number(m[2]) + 1) * 12 + parsePitchClass(m[1]);
  if (n < 0 || n > 127) throw new ChartError("that note is outside the range 0 to 127");
  return n;
}

// "A minor pentatonic", "A Blues", "C 0 2 4 7 9", "C D E G A"  ->  { base, steps }
export function parseScaleValue(text) {
  const [first, ...rest] = String(text).trim().split(/\s+/);
  if (!first) throw new ChartError("write the scale as its tonic and a name or notes, for example A Minor pentatonic");
  const tonic = parsePitchClass(first), tail = rest.join(" ").trim();
  if (!tail) throw new ChartError(`which scale? Presets: ${Object.keys(SCALE_PRESETS).join(", ")}; or list notes such as C D E G A`);
  const preset = Object.keys(SCALE_PRESETS).find((k) => k.toLowerCase() === tail.toLowerCase());
  const names = !/^\d/.test(tail);                                           // "C D E G A" lists the tonic too; "C 0 2 4" gives semitones
  return { base: scaleBase(tonic), steps: preset ? [...SCALE_PRESETS[preset]] : parseScaleText(names ? `${first} ${tail}` : tail, tonic) };
}

// What to type to change an item, shown as the label's hint.
export const valueHint = (it) => ({
  chord: "Chord, for example Am or F#m; add the word high for the higher octave",
  tempo: "Tempo in beats per minute, for example 96.5",
  sig: "Time signature, for example 3/4",
  scale: "Scale: tonic and a preset or notes, for example A Minor pentatonic or C D E G A",
  note: "Note, then length in seconds and loudness, for example C4 0.5 90",
  mark: "Controller number and value, for example 76 127",
  cue: "A strum cue has no value to change; change its time",
}[it.kind] ?? "");

// The current value as text, the way it would be typed.
export function valueText(it) {
  switch (it.kind) {
    case "chord": return NAMES[it.root] + (it.quality === "minor" ? "m" : "") + (it.shift ? " high" : "");
    case "tempo": return String(Math.round(it.bpm * 100) / 100);
    case "sig": return `${it.num}/${it.den}`;
    case "scale": return `${NAMES[it.base % 12]} ${it.steps.join(" ")}`;
    case "note": return `${noteName(it.pitch)} ${Math.round(it.len * 1000) / 1000} ${it.vel}`;
    case "mark": return `${it.cc} ${it.value}`;
    default: return "";
  }
}

// -> the fields to change on `it`
export function parseItemValue(it, text) {
  const s = String(text).trim();
  switch (it.kind) {
    case "chord": {
      const high = /\bhigh\b/i.test(s), p = parseChordSymbol(s.replace(/\bhigh\b/i, "").trim());
      return { root: p.root, quality: p.quality, shift: high ? 1 : 0 };
    }
    case "tempo": {
      const bpm = Number(s);
      if (!(bpm >= 20 && bpm <= 400)) throw new ChartError("a tempo is between 20 and 400 BPM");
      return { bpm };
    }
    case "sig": {
      const m = /^(\d{1,2})\s*\/\s*(1|2|4|8|16)$/.exec(s);
      if (!m || Number(m[1]) < 1) throw new ChartError('a time signature looks like 4/4, 3/4 or 6/8');
      return { num: Number(m[1]), den: Number(m[2]) };
    }
    case "scale": return parseScaleValue(s);
    case "note": {
      const [p, l, v] = s.split(/\s+/);
      const out = { pitch: parseNoteText(p) };
      if (l !== undefined) { const len = Number(l); if (!(len > 0 && len < 60)) throw new ChartError("a note length is in seconds, for example 0.5"); out.len = len; }
      if (v !== undefined) { const vel = Number(v); if (!(vel >= 1 && vel <= 126)) throw new ChartError("loudness is 1 to 126 (127 is used by the scale)"); out.vel = vel; }
      return out;
    }
    case "mark": {
      const [c, v] = s.split(/\s+/).map(Number);
      if (!(c >= 0 && c <= 127 && v >= 0 && v <= 127)) throw new ChartError("write the controller number and its value, both 0 to 127, for example 76 127");
      return { cc: c, value: v };
    }
    default: throw new ChartError(valueHint(it));
  }
}
