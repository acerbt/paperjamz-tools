// Tempo mapping: turn beat times into the chart's tempo changes and bars.
//   1. parseBeats: a beat list from Beat This! (https://github.com/CPJKU/beat_this, `beat_this song.mp3 -o song.beats`) or any
//      file with one beat time (seconds) per line, optionally followed by the beat's number within its bar (1 = downbeat).
//   2. tempoMapFromBeats: fits constant-tempo stretches to the beats (each stretch starts exactly on a beat).
//   3. estimateBeats: a rough built-in estimate from the audio itself, for when no Beat This! list is at hand.
// The fitting and the estimator are written here, not taken from the original program or from Beat This!.
import { fft } from "./fingerprint.js";
import { newChart, itemsOf, add } from "./chart.js";

export class BeatError extends Error {}

// -> [{ t, n }] (n = the beat's number in its bar, or null). Accepts tab, space, comma or semicolon separated columns; lines that do not
// start with a number (headers, comments) are skipped.
export function parseBeats(text) {
  const out = [];
  for (const line of String(text).split(/\r?\n/)) {
    const cols = line.trim().split(/[\t ,;]+/);
    const t = Number(cols[0]);
    if (!cols[0] || !Number.isFinite(t) || t < 0) continue;
    const n = cols.length > 1 && /^\d+$/.test(cols[1]) ? Number(cols[1]) : null;
    out.push({ t, n });
  }
  out.sort((a, b) => a.t - b.t);
  if (out.length < 4) throw new BeatError("a beat list needs at least four beats");
  const gaps = out.slice(1).map((b, i) => b.t - out[i].t);
  if (Math.min(...gaps) < 0.1) throw new BeatError(`two beats are ${Math.round(Math.min(...gaps) * 1000)} ms apart; this is not a list of one time per beat`);
  return out;
}

// Greedy fit: a stretch runs from one beat to a later one and is kept while every beat in between is within `tolerance` seconds
// of an even grid drawn between the two. Each stretch gives one tempo; the next starts on the beat where the last ended.
export function tempoSegments(times, tolerance = 0.04) {
  const n = times.length, segs = [];
  let i = 0;
  while (i < n - 1) {
    let j = i + 1;
    const fits = (end) => {
      const L = (times[end] - times[i]) / (end - i);
      for (let k = i + 1; k < end; k++) if (Math.abs(times[k] - (times[i] + (k - i) * L)) > tolerance) return false;
      return true;
    };
    while (j + 1 < n && fits(j + 1)) j++;
    segs.push({ from: i, to: j, t: times[i], bpm: (60 * (j - i)) / (times[j] - times[i]) });
    i = j;
  }
  return segs;
}

// beats: from parseBeats. -> { tempo: [{t, bpm}], sigs: [{t, num, den}], origin, bars, notes }.
// With beat numbers, a bar starts at each "1" and the time signature follows the count; without them every `perBar` beats start a bar,
// counting from beat number `firstDownbeat` (1-based) of the list.
export function tempoMapFromBeats(beats, { tolerance = 0.04, perBar = 4, firstDownbeat = 1 } = {}) {
  const times = beats.map((b) => b.t), notes = [];
  const numbered = beats.some((b) => b.n !== null) && beats.every((b) => b.n !== null);
  let downIdx = [];
  if (numbered) downIdx = beats.map((b, i) => (b.n === 1 ? i : -1)).filter((i) => i >= 0);
  else for (let i = firstDownbeat - 1; i < beats.length; i += perBar) downIdx.push(i);
  if (!downIdx.length) throw new BeatError("there is no downbeat (a beat numbered 1) in the list");
  const segs = tempoSegments(times, tolerance);
  const tempo = segs.map((s, k) => ({ t: k === 0 ? 0 : s.t, bpm: s.bpm }));
  // the last stretch carries on at its own tempo; the lead-in before the first beat uses the first tempo
  const sigs = [{ t: 0, num: numbered ? 4 : perBar, den: 4 }];
  let prevCount = null;
  const counts = downIdx.slice(1).map((d, k) => d - downIdx[k]);
  counts.forEach((c, k) => {
    const next = counts[k + 1] ?? c, prev = counts[k - 1] ?? c;
    const lone = c !== prev && c !== next && prev === next;                      // a single odd bar is a tracker slip, not a new meter
    if (lone) { notes.push(`bar ${k + 1} has ${c} beats instead of ${prev}; treated as a tracker slip`); return; }
    if (c !== prevCount) { sigs.push({ t: times[downIdx[k]], num: c, den: 4 }); prevCount = c; }
  });
  if (prevCount === null) prevCount = perBar;
  const origin = times[downIdx[0]];
  // a signature change at the first downbeat replaces the default one at 0
  const first = sigs.findIndex((s) => Math.abs(s.t - origin) < 1e-9);
  if (first > 0) { sigs[0] = { ...sigs[first], t: 0 }; sigs.splice(first, 1); }
  const lead = downIdx[0];
  if (lead) notes.push(`${lead} beat${lead === 1 ? "" : "s"} before the first downbeat form a lead-in`);
  const bpms = segs.map((s) => s.bpm);
  notes.push(`${segs.length} tempo stretch${segs.length === 1 ? "" : "es"}, ${Math.min(...bpms).toFixed(1)} to ${Math.max(...bpms).toFixed(1)} BPM, ${downIdx.length} bars`);
  return { tempo, sigs: dedupeSigs(sigs), origin, bars: downIdx.length, notes };
}

function dedupeSigs(sigs) {
  return sigs.filter((s, i) => i === 0 || s.num !== sigs[i - 1].num || s.den !== sigs[i - 1].den);
}

// Replaces the chart's tempo changes, time signatures and bar 1 with a map from tempoMapFromBeats. Other items stay where they are.
export function applyTempoMap(chart, map) {
  chart.items = chart.items.filter((i) => i.kind !== "tempo" && i.kind !== "sig");
  for (const t of map.tempo) add(chart, { kind: "tempo", t: t.t, bpm: t.bpm });
  for (const s of map.sigs) add(chart, { kind: "sig", t: s.t, num: s.num, den: s.den });
  chart.origin = map.origin;
  return chart;
}

// ---------------------------------------------------------------------------------------------- a rough estimate from audio
const FRAME = 512, HOP = 128;

// Onset strength per hop: positive change of log-magnitude in the bands that carry drums and strums (about 100 Hz to 5 kHz).
export function onsetEnvelope(x, rate = 18750) {
  const n = Math.max(0, Math.floor((x.length - FRAME) / HOP)), env = new Float32Array(n);
  const win = new Float64Array(FRAME).map((_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / FRAME));
  const lo = Math.max(1, Math.round((100 * FRAME) / rate)), hi = Math.min(FRAME / 2 - 1, Math.round((5000 * FRAME) / rate));
  let prev = new Float64Array(hi + 1);
  const re = new Float64Array(FRAME), im = new Float64Array(FRAME);
  for (let f = 0; f < n; f++) {
    for (let i = 0; i < FRAME; i++) { re[i] = x[f * HOP + i] * win[i]; im[i] = 0; }
    fft(re, im, -1);
    let flux = 0;
    const cur = new Float64Array(hi + 1);
    for (let k = lo; k <= hi; k++) {
      cur[k] = Math.log1p(100 * Math.hypot(re[k], im[k]));
      const d = cur[k] - prev[k];
      if (d > 0) flux += d;
    }
    env[f] = flux;
    prev = cur;
  }
  // remove the slow trend and scale, so quiet and loud songs look alike
  const m = movingAverage(env, 43);
  let peak = 1e-9;
  for (let i = 0; i < n; i++) { env[i] = Math.max(0, env[i] - m[i]); peak = Math.max(peak, env[i]); }
  for (let i = 0; i < n; i++) env[i] /= peak;
  return env;
}

function movingAverage(a, w) {
  const out = new Float32Array(a.length), h = w >> 1;
  let sum = 0, lo = 0, hi = 0;
  for (let i = 0; i < a.length; i++) {
    const L = Math.max(0, i - h), H = Math.min(a.length - 1, i + h);
    while (hi <= H) sum += a[hi++];
    while (lo < L) sum -= a[lo++];
    out[i] = sum / (H - L + 1);
  }
  return out;
}

// -> { beats: [{t, n: null}], bpm, confidence }. x: mono samples at 18750 Hz. `bpmRange` limits the tempo searched.
export function estimateBeats(x, rate = 18750, { bpmRange = [70, 180] } = {}) {
  const env = onsetEnvelope(x, rate), fps = rate / HOP;
  if (env.length < fps * 8) throw new BeatError("the audio is too short to find a tempo (it needs about 8 seconds)");
  // tempo: autocorrelation of the onset envelope, with a gentle preference for tempos near 110 BPM
  const lagMin = Math.floor((fps * 60) / bpmRange[1]), lagMax = Math.ceil((fps * 60) / bpmRange[0]);
  let best = lagMin, bestScore = -1, total = 0;
  for (let lag = lagMin; lag <= lagMax; lag++) {
    let s = 0;
    for (let i = lag; i < env.length; i++) s += env[i] * env[i - lag];
    s /= env.length - lag;
    const bpm = (fps * 60) / lag, prior = Math.exp(-0.5 * Math.pow(Math.log2(bpm / 110) / 0.9, 2));
    const sc = s * prior;
    total += sc;
    if (sc > bestScore) { bestScore = sc; best = lag; }
  }
  // a tempo and its half look alike in an autocorrelation; prefer the faster one when it is nearly as strong
  const acAt = (lag) => { let s = 0; for (let i = lag; i < env.length; i++) s += env[i] * env[i - lag]; return s / (env.length - lag); };
  const half = Math.round(best / 2);
  const period = half >= lagMin && acAt(half) >= 0.8 * acAt(best) ? half : best;
  // beats: dynamic programming (each beat is near one period after the last and sits on a strong onset)
  const n = env.length, score = new Float64Array(n), from = new Int32Array(n).fill(-1);
  const tight = 100;
  for (let i = 0; i < n; i++) {
    let bestPrev = -1, bestVal = 0;
    for (let j = Math.max(0, i - Math.round(2 * period)); j <= i - Math.round(period / 2); j++) {
      const v = score[j] - tight * Math.pow(Math.log((i - j) / period), 2);
      if (bestPrev < 0 || v > bestVal) { bestPrev = j; bestVal = v; }
    }
    score[i] = env[i] + (bestPrev >= 0 ? bestVal : 0);
    from[i] = bestPrev;
  }
  let end = n - 1;
  for (let i = n - 1; i > Math.max(0, n - Math.round(period)); i--) if (score[i] > score[end]) end = i;
  const idx = [];
  for (let i = end; i >= 0; i = from[i]) { idx.push(i); if (from[i] < 0) break; }
  idx.reverse();
  const beats = idx.map((i) => ({ t: (i * HOP + FRAME / 2) / rate, n: null }));
  const conf = Math.min(1, bestScore / (total / (lagMax - lagMin + 1)) / 6);
  return { beats, bpm: (fps * 60) / period, confidence: conf };
}
