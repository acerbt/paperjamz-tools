// Audio in, 16-bit mono at the song's rate out. Windowed-sinc low-pass and resample, with the cut-off below the new Nyquist
// frequency so nothing above it folds back as noise. Pure JavaScript, so the same code runs in the page and in the tests.
export const SONG_RATE = 18750;

// channels: array of Float32Array (any count; averaged to mono). Returns Float32Array at `dstRate`, values in -1..1.
export function toMono(channels) {
  if (channels.length === 1) return channels[0];
  const n = channels[0].length, out = new Float32Array(n), k = 1 / channels.length;
  for (const c of channels) for (let i = 0; i < n; i++) out[i] += c[i] * k;
  return out;
}

export function resample(src, srcRate, dstRate = SONG_RATE, { taps = 24 } = {}) {
  if (srcRate === dstRate) return Float32Array.from(src);
  const ratio = srcRate / dstRate;                       // source samples per output sample
  const cutoff = Math.min(1, dstRate / srcRate) * 0.94;  // fraction of the source Nyquist kept
  const half = Math.ceil(taps / Math.min(1, cutoff));    // taps each side, in source samples when decimating
  const RES = 512;                                       // table entries per source sample
  const table = new Float32Array(2 * half * RES + 2);
  for (let i = 0; i < table.length; i++) {
    const x = i / RES - half;                            // distance in source samples
    const w = 0.5 + 0.5 * Math.cos((Math.PI * x) / half);  // Hann window
    const a = Math.PI * x * cutoff;
    table[i] = (x === 0 ? cutoff : (Math.sin(a) / (Math.PI * x))) * w;
  }
  const n = Math.floor(src.length / ratio), out = new Float32Array(n);
  for (let j = 0; j < n; j++) {
    const c = j * ratio, lo = Math.ceil(c - half), hi = Math.floor(c + half);
    let acc = 0, norm = 0;
    for (let i = lo; i <= hi; i++) {
      const t = (i - c + half) * RES, k = Math.floor(t), f = t - k;
      const wgt = table[k] * (1 - f) + table[k + 1] * f;
      norm += wgt;
      if (i >= 0 && i < src.length) acc += src[i] * wgt;
    }
    out[j] = norm ? acc / norm : 0;
  }
  return out;
}

export function toInt16(f) {
  const out = new Int16Array(f.length);
  for (let i = 0; i < f.length; i++) { const v = Math.round(f[i] * 32767); out[i] = v > 32767 ? 32767 : v < -32768 ? -32768 : v; }
  return out;
}

// Move audio later (seconds > 0: silence in front) or earlier (seconds < 0: that much cut from the start).
export function shiftSamples(samples, seconds, rate = SONG_RATE) {
  const n = Math.round(Math.abs(seconds) * rate);
  if (n === 0) return samples;
  if (seconds > 0) { const out = new Int16Array(n + samples.length); out.set(samples, n); return out; }
  return samples.slice(Math.min(n, samples.length));
}
