// Reviewing and repairing a beat list before it becomes the chart's tempo map: halve or double the tempo, fill skipped beats, drop
// doubled ones, change the meter, choose the first downbeat, move beats to the nearest sound onset. Every function returns a new
// list of { t, down } (down = this beat starts a bar) and leaves its input alone. The ideas (review first, half/double, repair, meter
// override, snapping) follow what beat-mapping tools for REAPER offer; the code is written here.
import { BeatError, onsetEnvelope } from "./beats.js";

const median = (a) => { const s = [...a].sort((x, y) => x - y); return s.length ? s[s.length >> 1] : 0; };
const gaps = (b) => b.slice(1).map((x, i) => x.t - b[i].t);
const copy = (b) => b.map((x) => ({ t: x.t, down: !!x.down }));
export const firstDown = (b) => Math.max(0, b.findIndex((x) => x.down));

// Every other beat is dropped, starting from the first downbeat; bar starts stay where they were.
export function halve(beats) {
  const f = firstDown(beats), out = [];
  beats.forEach((b, i) => { if (i < f ? (f - i) % 2 === 0 : (i - f) % 2 === 0) out.push({ t: b.t, down: b.down }); });
  return out;
}

// A beat is put halfway between each pair of beats; the new ones start no bar.
export function double(beats) {
  const out = [];
  beats.forEach((b, i) => { out.push({ t: b.t, down: b.down }); if (i + 1 < beats.length) out.push({ t: (b.t + beats[i + 1].t) / 2, down: false }); });
  return out;
}

// Fills a skipped beat (a gap of two or more beats) and drops a beat that sits far too close to the one before (a doubled beat).
// A bar start is never dropped. -> { beats, filled, dropped }
export function repair(beats) {
  const P = median(gaps(beats));
  if (!P) throw new BeatError("there are too few beats to repair");
  const out = [];
  let filled = 0, dropped = 0;
  for (const b of beats) {
    const prev = out.at(-1);
    if (prev) {
      const g = b.t - prev.t;
      if (g < 0.55 * P && !b.down) { dropped++; continue; }
      const n = Math.round(g / P);
      if (n >= 2 && Math.abs(g / n - P) < 0.25 * P) for (let k = 1; k < n; k++) { out.push({ t: prev.t + (g * k) / n, down: false }); filled++; }
    }
    out.push({ t: b.t, down: b.down });
  }
  return { beats: out, filled, dropped };
}

// `meter` beats to a bar from the first downbeat on (beats before it are a lead-in). meter null leaves the flags as they are.
export function setMeter(beats, meter) {
  if (!meter) return copy(beats);
  const f = firstDown(beats);
  return beats.map((b, i) => ({ t: b.t, down: i >= f && (i - f) % meter === 0 }));
}

// Beat `index` starts bar 1. Beats before it become a lead-in; later bars keep the meter the list had (or `meter`).
export function setFirstDownbeat(beats, index, meter = null) {
  const m = meter ?? detectMeter(beats) ?? 4;
  return beats.map((b, i) => ({ t: b.t, down: i >= index && (i - index) % m === 0 }));
}

export function toggleDown(beats, index) { const o = copy(beats); if (o[index]) o[index].down = !o[index].down; return o; }
export function removeBeat(beats, index) { const o = copy(beats); o.splice(index, 1); return o; }
export function addBeat(beats, t) {
  if (beats.some((b) => Math.abs(b.t - t) < 0.05)) throw new BeatError("there is already a beat within 50 ms of that time");
  return [...copy(beats), { t, down: false }].sort((a, b) => a.t - b.t);
}
export function moveBeat(beats, index, dt) {
  const o = copy(beats);
  o[index].t = Math.max(0, o[index].t + dt);
  return o.sort((a, b) => a.t - b.t);
}

// The usual number of beats in a bar, or null with fewer than two bar starts.
export function detectMeter(beats) {
  const d = beats.map((b, i) => (b.down ? i : -1)).filter((i) => i >= 0), c = d.slice(1).map((x, k) => x - d[k]);
  if (!c.length) return null;
  const n = new Map();
  for (const v of c) n.set(v, (n.get(v) ?? 0) + 1);
  return [...n].sort((a, b) => b[1] - a[1])[0][0];
}

// Each beat moves to the strongest sound onset within `window` seconds (the curve has about 7 ms resolution). x: mono audio at `rate`.
export function snapToOnsets(beats, x, rate = 18750, window = 0.03) {
  const env = onsetEnvelope(x, rate), hop = 128, half = 256, w = Math.round((window * rate) / hop);
  let moved = 0;
  const out = beats.map((b) => {
    const c = Math.round((b.t * rate - half) / hop);
    let best = -1, at = c;
    for (let f = Math.max(0, c - w); f <= Math.min(env.length - 1, c + w); f++) if (env[f] > best) { best = env[f]; at = f; }
    if (best < 0.05 || at === c) return { t: b.t, down: b.down };
    moved++;
    return { t: (at * hop + half) / rate, down: b.down };
  });
  return { beats: out.sort((a, b) => a.t - b.t), moved };
}

// What the review window says about the list.
export function report(beats) {
  if (beats.length < 4) return { text: `${beats.length} beats: too few to report.`, bpm: 0 };
  const g = gaps(beats), bpm = 60 / median(g), sm = [];
  for (let i = 0; i + 4 <= g.length; i++) sm.push(60 / (g.slice(i, i + 4).reduce((a, b) => a + b, 0) / 4));
  const lo = Math.min(...sm), hi = Math.max(...sm), m = detectMeter(beats), f = firstDown(beats);
  const odd = g.filter((x) => Math.abs(x - 60 / bpm) > 0.3 * (60 / bpm)).length;
  const parts = [`${beats.length} beats, about ${bpm.toFixed(1)} BPM (${lo.toFixed(1)} to ${hi.toFixed(1)})`,
    m ? `${m} beats to a bar` : "no bars marked", `first downbeat at ${beats[f].t.toFixed(3)} s${f ? ` after ${f} lead-in beat${f === 1 ? "" : "s"}` : ""}`];
  if (odd) parts.push(`${odd} uneven gap${odd === 1 ? "" : "s"} (Repair fills skipped beats and drops doubled ones)`);
  if (bpm < 70) parts.push("this looks slow: if it feels twice as fast, use Double");
  if (bpm > 180) parts.push("this looks fast: if it feels half as fast, use Halve");
  return { text: parts.join("; ") + ".", bpm, meter: m };
}

// The sounds for listening to the list: a click on every beat, a higher one on downbeats. -> planPreview-shaped items
export function clickPlan(beats, from = 0) {
  return beats.filter((b) => b.t >= from - 1e-9).map((b) => ({ t: b.t, kind: b.down ? "accent" : "click", dur: b.down ? 0.05 : 0.04, freqs: [b.down ? 1500 : 1000] }));
}
