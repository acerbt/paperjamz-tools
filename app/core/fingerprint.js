// The "fingerprint" the chart files carry (meta id 0x2000, "PJFP") and the match against your own recording.
//
// Read from the original converter (the Mac plug-in's Fingerprint class; see docs/CONVERT.md for what was read and how):
//  * the audio is mono at 18750 Hz; each block of 64 samples gives ONE complex number: a Goertzel measurement at 1000 Hz
//    (normalised frequency 1000/18750), so 18750/64 = 292.97 numbers a second;
//  * all the numbers are then scaled together so the largest real or imaginary part is 127, and stored as signed bytes;
//  * two fingerprints are compared by circular cross-correlation (FFT, both padded with zeros to a power of two), the peak
//    is refined with a three-point parabola, and the lag in blocks gives the offset: offset seconds = lag * 64 / 18750;
//  * quality = peak / energy of your fingerprint, clamped to 0..1.
// A positive offset means your audio comes EARLIER than the chart expects, a negative one LATER.
export const FP_RATE = 18750, FP_BLOCK = 64;

const W = 2 * Math.PI * Math.fround(1000 / 18750);     // 0x3d5a740e as a 32-bit float, times 2 pi

// One block: the Goertzel recurrence, then (cos w * s1 - s2, sin w * s1).
function goertzel(x, at, n) {
  const c = 2 * Math.cos(W);
  let s1 = 0, s2 = 0;
  for (let i = 0; i < n; i++) { const s = x[at + i] + c * s1 - s2; s2 = s1; s1 = s; }
  return [Math.cos(W) * s1 - s2, Math.sin(W) * s1];
}

// samples: Float32Array at 18750 Hz. Returns { re, im, n } with the largest component scaled to 127 (all zero if silent).
export function fingerprintFromAudio(samples) {
  const n = Math.floor(samples.length / FP_BLOCK), re = new Float64Array(n), im = new Float64Array(n);
  let max = 0;
  for (let i = 0; i < n; i++) {
    const [a, b] = goertzel(samples, i * FP_BLOCK, FP_BLOCK);
    re[i] = a; im[i] = b;
    max = Math.max(max, Math.abs(a), Math.abs(b));
  }
  if (max > 0) { const k = 127 / max; for (let i = 0; i < n; i++) { re[i] *= k; im[i] *= k; } }
  return { re, im, n };
}

const round = (v) => Math.sign(v) * Math.round(Math.abs(v));
const clamp8 = (v) => Math.max(-128, Math.min(127, v));

// The bytes of meta 0x2000: "PJFP", version 0x00010001, count, then signed byte pairs (real, imaginary).
export function encodeFingerprint(fp) {
  const out = new Uint8Array(12 + 2 * fp.n), dv = new DataView(out.buffer);
  out.set([0x50, 0x4a, 0x46, 0x50]); dv.setUint32(4, 0x00010001, true); dv.setUint32(8, fp.n, true);
  for (let i = 0; i < fp.n; i++) { out[12 + 2 * i] = clamp8(round(fp.re[i])) & 255; out[13 + 2 * i] = clamp8(round(fp.im[i])) & 255; }
  return out;
}

export function decodeFingerprint(b) {
  if (!(b instanceof Uint8Array) || b.length < 12) throw new Error("the chart's fingerprint is too short");
  const dv = new DataView(b.buffer, b.byteOffset, b.length);
  if (dv.getUint32(0, true) !== 0x50464a50 || dv.getUint32(4, true) !== 0x00010001) throw new Error("the chart's fingerprint is not in the expected format");
  const n = dv.getUint32(8, true);
  if (b.length < 12 + 2 * n) throw new Error("the chart's fingerprint is cut short");
  const re = new Float64Array(n), im = new Float64Array(n);
  for (let i = 0; i < n; i++) { re[i] = (b[12 + 2 * i] << 24) >> 24; im[i] = (b[13 + 2 * i] << 24) >> 24; }
  return { re, im, n };
}

// In-place radix-2 FFT. sign -1 forward, +1 inverse (the inverse divides by the length).
export function fft(re, im, sign) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]]; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (sign * 2 * Math.PI) / len, wr = Math.cos(ang), wi = Math.sin(ang), half = len >> 1;
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < half; k++) {
        const a = i + k, b = a + half;
        const tr = re[b] * cr - im[b] * ci, ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr; im[b] = im[a] - ti; re[a] += tr; im[a] += ti;
        const nr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = nr;
      }
    }
  }
  if (sign > 0) for (let i = 0; i < n; i++) { re[i] /= n; im[i] /= n; }
}

const log2ceil = (x) => { let k = 0; while ((1 << k) < x) k++; return k; };
const padded = (fp, n) => { const re = new Float64Array(n), im = new Float64Array(n); re.set(fp.re); im.set(fp.im); return [re, im]; };

// `mine` is the fingerprint of the user's audio, `chart` the one stored in the chart.
// -> { quality 0..1, offset in seconds, lag in blocks (fractional) }. Throws if either is empty.
export function compareFingerprints(mine, chart) {
  if (mine.n < 2 || chart.n < 2) throw new Error("there is too little audio to compare with the chart");
  const size = 1 << log2ceil(Math.max(mine.n, chart.n));
  let energy = 0;
  for (let i = 0; i < mine.n; i++) energy += mine.re[i] ** 2 + mine.im[i] ** 2;
  if (energy === 0) throw new Error("the audio is silent, so it cannot be lined up");
  const [ar, ai] = padded(mine, size), [br, bi] = padded(chart, size);
  fft(ar, ai, -1); fft(br, bi, -1);
  for (let i = 0; i < size; i++) {                       // conj(A) * B
    const r = ar[i] * br[i] + ai[i] * bi[i], m = ar[i] * bi[i] - ai[i] * br[i];
    ar[i] = r; ai[i] = m;
  }
  fft(ar, ai, 1);                                        // c[k] = sum over n of conj(mine[n]) * chart[n + k]
  const mag = (k) => Math.hypot(ar[(k + size) % size], ai[(k + size) % size]);
  let best = 0, top = -1;
  for (let k = 0; k < size; k++) { const m = Math.hypot(ar[k], ai[k]); if (m > top) { top = m; best = k; } }
  const lag = ((best + (size >> 1)) % size) - (size >> 1);   // -size/2 .. size/2 - 1
  const a = mag(lag - 1), b = mag(lag), c = mag(lag + 1);
  const den = 2 * (2 * b - c - a);
  const delta = den === 0 ? 0 : (c - a) / den;
  const peak = den === 0 ? b : b + (delta * (c - a)) / 4;
  return { quality: Math.min(1, Math.max(0, peak / energy)), offset: ((lag + delta) * FP_BLOCK) / FP_RATE, lag: lag + delta };
}
