// IMA ADPCM frame codec used by Paper Jamz Pro audio (port of paperjamz/adpcm.py).
// A stream is 256-byte frames: int16 LE predictor (also the frame's first sample), uint8 step index, 253 data bytes
// (506 nibbles, low nibble first). Each frame carries 507 samples and is self-contained.
export const STEP = [7,8,9,10,11,12,13,14,16,17,19,21,23,25,28,31,34,37,41,45,50,55,60,66,73,80,88,97,107,118,130,143,157,173,190,209,230,253,279,307,337,371,408,449,494,544,598,658,724,796,876,963,1060,1166,1282,1411,1552,1707,1878,2066,2272,2499,2749,3024,3327,3660,4026,4428,4871,5358,5894,6484,7132,7845,8630,9493,10442,11487,12635,13899,15289,16818,18500,20350,22385,24623,27086,29794,32767];
export const IDX = [-1,-1,-1,-1,2,4,6,8,-1,-1,-1,-1,2,4,6,8];
export const FRAME = 256, HDR = 3, SPF = 507;
const clamp16 = (v) => (v < -32768 ? -32768 : v > 32767 ? 32767 : v);

export function decodeFrames(data, nsamples) {
  const pcm = [];
  for (let off = 0; off < data.length; off += FRAME) {
    const fr = data.subarray(off, off + FRAME);
    if (fr.length < HDR) break;
    let pred = (fr[0] | (fr[1] << 8)) << 16 >> 16;
    let si = Math.min(fr[2], 88);
    pcm.push(pred);
    for (let i = HDR; i < fr.length; i++) {
      for (const code of [fr[i] & 15, fr[i] >> 4]) {
        const step = STEP[si];
        let diff = step >> 3;
        if (code & 1) diff += step >> 2;
        if (code & 2) diff += step >> 1;
        if (code & 4) diff += step;
        if (code & 8) diff = -diff;
        pred = clamp16(pred + diff);
        pcm.push(pred);
        si = Math.max(0, Math.min(88, si + IDX[code]));
      }
    }
  }
  return Int16Array.from(pcm.slice(0, nsamples));
}

export function streamBytesFor(nsamples) {
  const full = Math.floor(nsamples / SPF), r = nsamples % SPF;
  let n = full * FRAME;
  if (r) n += HDR + Math.floor(r / 2);
  return n;
}

// pcm: Int16Array (or array of ints). The first sample of every frame is stored raw.
export function encodeFrames(pcm, si0 = 0) {
  const out = [];
  let si = si0;
  for (let fs = 0; fs < pcm.length; fs += SPF) {
    const end = Math.min(fs + SPF, pcm.length);
    let pred = pcm[fs];
    out.push(pred & 255, (pred >> 8) & 255, si);
    const codes = [];
    for (let k = fs + 1; k < end; k++) {
      const step = STEP[si];
      let diff = pcm[k] - pred, code = 0;
      if (diff < 0) { code = 8; diff = -diff; }
      let vp = step >> 3;
      if (diff >= step) { code |= 4; diff -= step; vp += step; }
      let st = step >> 1;
      if (diff >= st) { code |= 2; diff -= st; vp += st; }
      st >>= 1;
      if (diff >= st) { code |= 1; vp += st; }
      pred = clamp16(code & 8 ? pred - vp : pred + vp);
      si = Math.max(0, Math.min(88, si + IDX[code]));
      codes.push(code);
    }
    if (codes.length & 1) codes.push(0);
    for (let i = 0; i < codes.length; i += 2) out.push(codes[i] | (codes[i + 1] << 4));
  }
  return Uint8Array.from(out);
}
