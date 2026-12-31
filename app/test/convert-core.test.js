import test from "node:test";
import assert from "node:assert/strict";
import { deflateRawSync } from "node:zlib";
import { crc32 } from "../core/crc32.js";
import { listZip, readZipEntry } from "../core/zip.js";
import { resample, toMono, toInt16, shiftSamples, SONG_RATE } from "../core/resample.js";
import { encodeFrames, decodeFrames, streamBytesFor, SPF } from "../core/adpcm.js";
import { makeSong, buildSong, parseSong } from "../core/pjsong.js";

const le16 = (n) => [n & 255, (n >> 8) & 255], le32 = (n) => [n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >>> 24) & 255];
function zipOf(entries) {   // [[name, bytes, "deflate"|"store"]]
  const out = [], central = [];
  for (const [name, data, how] of entries) {
    const nm = [...new TextEncoder().encode(name)], off = out.length, method = how === "deflate" ? 8 : 0;
    const body = how === "deflate" ? deflateRawSync(Buffer.from(data)) : Buffer.from(data), crc = crc32(data);
    out.push(0x50, 0x4b, 3, 4, ...le16(20), ...le16(0), ...le16(method), ...le16(0), ...le16(0), ...le32(crc), ...le32(body.length), ...le32(data.length), ...le16(nm.length), ...le16(0), ...nm, ...body);
    central.push(0x50, 0x4b, 1, 2, ...le16(20), ...le16(20), ...le16(0), ...le16(method), ...le16(0), ...le16(0), ...le32(crc), ...le32(body.length), ...le32(data.length), ...le16(nm.length), ...le16(0), ...le16(0), ...le16(0), ...le16(0), ...le32(0), ...le32(off), ...nm);
  }
  const start = out.length;
  out.push(...central, 0x50, 0x4b, 5, 6, ...le16(0), ...le16(0), ...le16(entries.length), ...le16(entries.length), ...le32(central.length), ...le32(start), ...le16(0));
  return Uint8Array.from(out);
}
const sine = (n, rate, hz, amp = 0.5) => Float32Array.from({ length: n }, (_, i) => amp * Math.sin((2 * Math.PI * hz * i) / rate));
const rms = (a, from = 0, to = a.length) => { let s = 0; for (let i = from; i < to; i++) s += a[i] * a[i]; return Math.sqrt(s / (to - from)); };

test("a zip entry is read back exactly, stored or deflated, and damage is caught", async () => {
  const data = Uint8Array.from({ length: 5000 }, (_, i) => (i * 7) & 31);
  const z = zipOf([["a.bin", data, "deflate"], ["b.bin", data.subarray(0, 100), "store"]]);
  const list = listZip(z);
  assert.deepEqual(await readZipEntry(z, list[0]), data);
  assert.deepEqual(await readZipEntry(z, list[1]), data.subarray(0, 100));
  list[0].crc ^= 1;
  await assert.rejects(() => readZipEntry(z, list[0]), /CRC-32/);
  await assert.rejects(() => readZipEntry(z, { ...list[1], method: 12 }), /method 12/);
});

test("resampling keeps a tone's pitch and level and removes what is above the new Nyquist", () => {
  const sec = 2, n = 44100 * sec;
  const out = resample(sine(n, 44100, 1000), 44100);
  assert.equal(out.length, Math.floor(n / (44100 / SONG_RATE)));
  let crossings = 0;
  for (let i = 2000; i < out.length - 2000; i++) if (out[i - 1] < 0 && out[i] >= 0) crossings++;
  const hz = crossings / ((out.length - 4000) / SONG_RATE);
  assert.ok(Math.abs(hz - 1000) < 5, `pitch ${hz}`);
  assert.ok(Math.abs(rms(out, 2000, out.length - 2000) - 0.5 / Math.SQRT2) < 0.01, "level kept");
  const above = resample(sine(n, 44100, 15000), 44100);     // 15 kHz is above 9375 Hz: must not fold back
  assert.ok(rms(above, 2000, above.length - 2000) < 0.005, "aliasing suppressed");
  assert.deepEqual(resample(Float32Array.of(0.1, 0.2), 18750), Float32Array.of(0.1, 0.2));
});

test("mixing, int16 conversion and shifting behave", () => {
  assert.deepEqual(toMono([Float32Array.of(1, 0), Float32Array.of(0, 1)]), Float32Array.of(0.5, 0.5));
  assert.deepEqual(toInt16(Float32Array.of(0, 1, -1, 2, -2)), Int16Array.of(0, 32767, -32767, 32767, -32768));
  assert.deepEqual(shiftSamples(Int16Array.of(1, 2, 3), 2 / SONG_RATE), Int16Array.of(0, 0, 1, 2, 3));
  assert.deepEqual(shiftSamples(Int16Array.of(1, 2, 3), -1 / SONG_RATE), Int16Array.of(2, 3));
  assert.equal(shiftSamples(Int16Array.of(1, 2, 3), 0).length, 3);
});

test("encoded audio has the length the format expects, decodes close to the input, and a song survives parse and rebuild", () => {
  const pcm = toInt16(sine(SPF * 3 + 100, SONG_RATE, 440, 0.4));
  const enc = encodeFrames(pcm);
  assert.equal(enc.length, streamBytesFor(pcm.length));
  const dec = decodeFrames(enc, pcm.length);
  let worst = 0; for (let i = 60; i < pcm.length; i++) worst = Math.max(worst, Math.abs(dec[i] - pcm[i]));
  assert.ok(worst < 600, /* the step size needs about 60 samples to catch up at the start */ `worst error ${worst}`);
  const song = makeSong("PJSG", "T", "A", Uint8Array.from({ length: 16 }, (_, i) => i), [{ rate: SONG_RATE, nsamples: pcm.length, data: enc }], [[0, 0x90, 60, 100, 0], [9000, 0x80, 60, 0, 0]]);
  const b = buildSong(song);
  assert.deepEqual(buildSong(parseSong(b)), b);
  assert.equal(parseSong(b).streams[0].nsamples, pcm.length);
  assert.throws(() => parseSong(new Uint8Array(40)), /not a Paper Jamz song/);
});
