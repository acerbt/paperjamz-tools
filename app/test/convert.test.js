import test from "node:test";
import assert from "node:assert/strict";
import { deflateRawSync } from "node:zlib";
import { crc32 } from "../core/crc32.js";
import { buildSong, parseSong, EVENT_RATE } from "../core/pjsong.js";
import { decodeFrames } from "../core/adpcm.js";
import { fingerprintFromAudio, encodeFingerprint, decodeFingerprint, compareFingerprints } from "../core/fingerprint.js";
import { readChart, isBareSong, prepareAudio, findOffset, makeSongFile, applyOffset, songFileName, normalizePeak, levelGain, loudnessDb } from "../core/convert.js";

const le16 = (n) => [n & 255, (n >> 8) & 255], le32 = (n) => [n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >>> 24) & 255];
function zipOne(name, data) {
  const nm = [...new TextEncoder().encode(name)], body = deflateRawSync(Buffer.from(data)), crc = crc32(data);
  const local = [0x50, 0x4b, 3, 4, ...le16(20), ...le16(0), ...le16(8), ...le16(0), ...le16(0), ...le32(crc), ...le32(body.length), ...le32(data.length), ...le16(nm.length), ...le16(0), ...nm, ...body];
  const central = [0x50, 0x4b, 1, 2, ...le16(20), ...le16(20), ...le16(0), ...le16(8), ...le16(0), ...le16(0), ...le32(crc), ...le32(body.length), ...le32(data.length), ...le16(nm.length), ...le16(0), ...le16(0), ...le16(0), ...le16(0), ...le32(0), ...le32(0), ...nm];
  return Uint8Array.from([...local, ...central, 0x50, 0x4b, 5, 6, ...le16(0), ...le16(0), ...le16(1), ...le16(1), ...le32(central.length), ...le32(local.length), ...le16(0)]);
}

// Deterministic "music": noise with a slow amplitude pattern, so a shifted copy matches only at the right shift.
function music(seconds, seed = 7) {
  let s = seed >>> 0;
  const rnd = () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 2 ** 32) * 2 - 1;
  const n = Math.round(seconds * 18750), x = new Float32Array(n);
  let lp = 0;
  for (let i = 0; i < n; i++) { lp += 0.35 * (rnd() - lp); x[i] = lp * (0.3 + 0.7 * Math.abs(Math.sin(i / 2300))) * Math.max(0, Math.sin(i / 9000) + 0.3); }
  return x;
}
const shifted = (x, seconds) => { const d = Math.round(seconds * 18750), out = new Float32Array(x.length); for (let i = 0; i < x.length; i++) { const j = i - d; out[i] = j >= 0 && j < x.length ? x[j] : 0; } return out; };  // d > 0: later

const TEMPO = (t) => [[t, 255, 81, 3, 8], [t, 205, 155, 0, 0]];
function chartZip(reference, { title = "Test Song", artist = "Test Artist", tracks } = {}) {
  const t = tracks ?? [
    [1, [...TEMPO(0), [0, 0x90, 60, 127, 0], [18750, 0x80, 60, 0, 0], [37500, 0x90, 64, 127, 0]]],
    [2, [[0, 0x91, 61, 127, 0], [40000, 0x90, 70, 100, 0]]],
    [3, [...TEMPO(0), ...TEMPO(56250)]],
  ];
  const le = (v) => Uint8Array.from(le32(v)), lat = (s) => Uint8Array.from(Array.from(s, (c) => c.charCodeAt(0)));
  const meta = [[0x10000, le(0)], [0x1000, le(Math.floor(reference.length / 18750))], [1, lat(title)], [2, lat(artist)], [0x2000, encodeFingerprint(fingerprintFromAudio(reference))]];
  const song = { sig: "PJS*", version: 0x10001, guid: Uint8Array.from({ length: 16 }, (_, i) => i + 1), meta, events: t, streams: [] };
  return zipOne("abc.pjs", buildSong(song));
}

test("a fingerprint is scaled to 127, survives its byte format, and is silent for silence", () => {
  const fp = fingerprintFromAudio(music(3));
  let max = 0;
  for (let i = 0; i < fp.n; i++) max = Math.max(max, Math.abs(fp.re[i]), Math.abs(fp.im[i]));
  assert.ok(Math.abs(max - 127) < 1e-6);
  assert.equal(fp.n, Math.floor(3 * 18750 / 64));
  const rt = decodeFingerprint(encodeFingerprint(fp));
  assert.equal(rt.n, fp.n);
  for (let i = 0; i < fp.n; i++) assert.ok(Math.abs(rt.re[i] - fp.re[i]) <= 0.5 && Math.abs(rt.im[i] - fp.im[i]) <= 0.5);
  const quiet = fingerprintFromAudio(new Float32Array(6400));
  assert.ok(quiet.re.every((v) => v === 0) && quiet.im.every((v) => v === 0));
  assert.throws(() => decodeFingerprint(Uint8Array.of(1, 2, 3)), /too short/);
  assert.throws(() => decodeFingerprint(new Uint8Array(20)), /not in the expected format/);
  assert.throws(() => compareFingerprints(quiet, fp), /silent/);
});

test("the offset is found to within a few milliseconds, with the sign the converter uses", () => {
  const ref = music(30), chartFp = decodeFingerprint(encodeFingerprint(fingerprintFromAudio(ref)));
  for (const sec of [0, 0.5, -0.5, 1.234, -2.75, 4.5]) {
    // sec > 0: the user's audio is EARLIER than the chart's reference; sec < 0: LATER
    const r = compareFingerprints(fingerprintFromAudio(shifted(ref, -sec)), chartFp);
    assert.ok(Math.abs(r.offset - sec) < 0.004, `${sec} -> ${r.offset}`);
  }
});

test("readChart reads the template and tells which instruments it has", async () => {
  const c = await readChart(chartZip(music(8)));
  assert.equal(c.title, "Test Song"); assert.equal(c.artist, "Test Artist");
  assert.deepEqual(c.parts, ["guitar", "mic", "drums"]);
  assert.equal(c.song.sig, "PJS*"); assert.ok(c.fingerprint.n > 100);
  const two = await readChart(chartZip(music(8), { tracks: [[1, TEMPO(0)], [3, TEMPO(0)]] }));
  assert.deepEqual(two.parts, ["guitar", "drums"]);
  await assert.rejects(() => readChart(zipOne("notes.txt", Uint8Array.of(1, 2, 3))), /no song file/);
});

test("a song is made for each instrument: its own track, the chart's words, no fingerprint, one 18750 Hz stream", async () => {
  const ref = music(12), chart = await readChart(chartZip(ref));
  const audio = prepareAudio([ref], 18750);
  for (const [inst, letter, id] of [["guitar", "G", 1], ["mic", "M", 2], ["drums", "D", 3]]) {
    const r = makeSongFile(chart, audio, inst, 0);
    const s = parseSong(r.bytes);
    assert.equal(s.sig, "PJS" + letter);
    assert.deepEqual(s.events.map(([t]) => t), [id]);
    assert.deepEqual(s.events[0][1], chart.song.events.find(([t]) => t === id)[1]);
    assert.deepEqual(s.meta.map(([i]) => i), [0x10000, 0x1000, 1, 2]);
    assert.equal(new DataView(s.meta[0][1].buffer, s.meta[0][1].byteOffset).getUint32(0, true), r.bytes.length);
    assert.equal(new TextDecoder().decode(s.meta[2][1]), "Test Song");
    assert.deepEqual(s.guid, chart.song.guid);
    assert.equal(s.streams.length, 1);
    assert.deepEqual([s.streams[0].rate, s.streams[0].nsamples, s.streams[0].entry.tail], [18750, audio.length, [audio.length, 4096]]);
    const pcm = decodeFrames(s.streams[0].data, s.streams[0].nsamples);
    let sig = 0, noise = 0;
    for (let i = 2000; i < 12000; i++) { sig += audio[i] ** 2; noise += (pcm[i] / 32767 - audio[i]) ** 2; }
    assert.ok(10 * Math.log10(sig / noise) > 15, `decoded audio matches (SNR ${10 * Math.log10(sig / noise)} dB)`);
  }
  assert.throws(() => makeSongFile(await0(chart, [1]), audio, "drums"), /no drums part \(it has: guitar\)/);
  assert.throws(() => makeSongFile(chart, audio, "piano"), /unknown instrument/);
});
const await0 = (chart, ids) => ({ ...chart, parts: ["guitar"], song: { ...chart.song, events: chart.song.events.filter(([t]) => ids.includes(t)) } });

test("offsets: positive puts silence before the audio, negative moves every event later, both in 1/18750 s", () => {
  const audio = Float32Array.of(0.5, 0.25, -0.5), ev = [[0, 1, 2, 3, 4], [100, 5, 6, 7, 8]];
  const a = applyOffset(audio, ev, 0.001);                    // 18.75 ticks -> 18
  assert.equal(a.padded, 18); assert.equal(a.audio.length, 21); assert.equal(a.audio[18], 0.5); assert.equal(a.events, ev);
  const b = applyOffset(audio, ev, -0.002);                   // 37.5 -> 37
  assert.equal(b.moved, 37); assert.deepEqual(b.events, [[37, 1, 2, 3, 4], [137, 5, 6, 7, 8]]); assert.equal(b.audio, audio);
  const c = applyOffset(audio, ev, 0);
  assert.equal(c.padded + c.moved, 0);
});

test("lining up a chart end to end: a late recording moves the events, an early one is padded", async () => {
  const ref = music(30), chart = await readChart(chartZip(ref));
  const late = prepareAudio([shifted(ref, 1.5)], 18750);      // 1.5 s later than the chart
  const f = findOffset(late, chart);
  assert.ok(Math.abs(f.offset + 1.5) < 0.004 && f.used, `offset ${f.offset}`);
  const r = makeSongFile(chart, late, "guitar", f.offset);
  assert.ok(Math.abs(r.moved - 1.5) < 0.004 && r.padded === 0);
  const first = parseSong(r.bytes).events[0][1][0][0];
  assert.equal(first, Math.trunc(-f.offset * EVENT_RATE));
  const early = prepareAudio([shifted(ref, -2)], 18750);
  const g = findOffset(early, chart);
  assert.ok(Math.abs(g.offset - 2) < 0.004);
  const r2 = makeSongFile(chart, early, "drums", g.offset);
  assert.ok(Math.abs(r2.padded - 2) < 0.004 && r2.moved === 0);
  assert.equal(parseSong(r2.bytes).streams[0].nsamples, early.length + Math.trunc(g.offset * EVENT_RATE));
  const far = findOffset(prepareAudio([shifted(ref, 7)], 18750), chart);   // over the 5 s limit: found, but not used
  assert.ok(far.offset < -5 && !far.used);
  const none = { ...chart, fingerprint: null, fingerprintError: "" };
  assert.throws(() => findOffset(late, none), /no fingerprint/);
});

const rmsOf = (a) => Math.sqrt(a.reduce((s, v) => s + v * v, 0) / a.length);
test("audio preparation: mono, 18750 Hz, peak 1.0, and only ever turned down", () => {
  const st = prepareAudio([music(4).map((v) => v * 0.2), music(4, 9).map((v) => v * 0.2)], 18750);
  assert.equal(st.length, 4 * 18750);
  assert.ok(Math.abs(Math.max(...st.map(Math.abs)) - Math.min(1, Math.max(...st.map(Math.abs)))) < 1e-6);
  const loud = new Float32Array(18750 * 3).map((_, i) => (i % 40 < 20 ? 1 : -1));          // a full-scale square wave
  assert.equal(rmsOf(prepareAudio([loud], 18750)), 1);                                       // default: normalised only, stays loud
  assert.equal(rmsOf(prepareAudio([loud.map((v) => v * 0.1)], 18750, "none")).toFixed(3), "0.100");   // left as it is
  const out = prepareAudio([loud], 18750, "original");
  const rms = (a) => Math.sqrt(a.reduce((s, v) => s + v * v, 0) / a.length);
  assert.ok(rms(out) < 0.1, "a very loud recording is brought down");
  assert.ok(Math.abs(loudnessDb(out) - -28.58) < 0.05);
  const sparse = new Float32Array(18750 * 3); for (let i = 0; i < sparse.length; i += 5000) sparse[i] = 0.3;
  const o2 = prepareAudio([sparse], 18750, "original");
  assert.equal(Math.max(...o2), 1);                                                        // normalised up to 1.0 ...
  assert.equal(levelGain(o2), 1);                                                           // ... and a quiet one is never turned up
  assert.deepEqual(normalizePeak(Float32Array.of(0, 0)), Float32Array.of(0, 0));
  assert.throws(() => loudnessDb(new Float32Array(100)), /not enough audio/);
});

test("song file names are plain and never collide", () => {
  const c = { title: "Don't Stop: Me Now!", artist: "Queen / Friends" };
  assert.equal(songFileName(c, "guitar"), "Dont Stop Me Now - Queen Friends guitar.pjs");
  assert.equal(songFileName(c, "guitar", ["dont stop me now - queen friends guitar.pjs"]), "Dont Stop Me Now - Queen Friends guitar 2.pjs");
  assert.match(songFileName({ title: "", artist: "" }, "mic"), /^Song - Unknown mic\.pjs$/);
});

// ------------------------------------------------------------------ the page section
import { installDom, UI_IDS } from "./dom.js";
import { initMake } from "../ui/makeview.js";
import { createFakeHost } from "../core/fake-host.js";

function page(host, decode) {
  const els = installDom(UI_IDS);
  els["mk-inst"].options = [{ value: "guitar" }, { value: "mic" }, { value: "drums" }];
  els["mk-inst"].value = "guitar";
  els["mk-auto"].checked = true; els["mk-off"].value = "0";
  const said = [];
  const mk = initMake({ $: (i) => els[i], host, say: (t) => said.push(t), decode });
  return { els, said, mk };
}

test("the page makes a song from a downloaded chart and your music, and saves it in Songs", async () => {
  const ref = music(20);
  const host = createFakeHost({ library: { "Charts/x_20110101_000000z.zip": chartZip(ref, { tracks: [[1, TEMPO(0)], [3, TEMPO(0)]] }) } });
  const { els, said, mk } = page(host, async () => ({ channels: [shifted(ref, 0.8)], rate: 18750 }));
  await mk.refresh();
  assert.equal(els["mk-chart"].children.length, 1);
  assert.match(els["mk-chart"].children[0].textContent, /Test Song by Test Artist \(guitar, drums\)/);
  assert.equal(els["mk-inst"].options.find((o) => o.value === "mic").disabled, true);
  els["mk-audio"].files = [{ name: "mine.flac" }];
  els["mk-inst"].value = "drums";
  await els["mk-go"].click();
  assert.ok(said.some((t) => /Lined up automatically: your music starts 0\.8\d s after the chart expects/.test(t)), said.join(" | "));
  const saved = [...host.files.keys()].find((k) => k.startsWith("Songs/"));
  assert.equal(saved, "Songs/Test Song - Test Artist drums.pjs");
  const s = parseSong(host.files.get(saved));
  assert.equal(s.sig, "PJSD"); assert.deepEqual(s.events.map(([t]) => t), [3]);
  assert.ok(said.some((t) => /Saved Test Song - Test Artist drums\.pjs/.test(t) && /moved 0\.8\d s later/.test(t)));
  await els["mk-go"].click();                                         // the same again: a new name, nothing overwritten
  assert.ok(host.files.has("Songs/Test Song - Test Artist drums 2.pjs"));
});

test("the page says what is missing and what went wrong", async () => {
  const host = createFakeHost({ library: { "Charts/bad.zip": Uint8Array.of(0x50, 0x4b, 5, 6, ...new Array(18).fill(0)) } });
  const { els, said, mk } = page(host, async () => { throw new Error("cannot decode this"); });
  await mk.refresh();
  assert.match(els["mk-chart"].children[0].textContent, /cannot be read/);
  assert.equal(els["mk-go"].disabled, true);
  const empty = page(createFakeHost(), async () => ({ channels: [new Float32Array(10)], rate: 18750 }));
  await empty.mk.refresh();
  assert.match(empty.els["mk-status"].textContent, /No charts yet/);
  const ok = page(createFakeHost({ library: { "Charts/a.zip": chartZip(music(10)) } }), async () => { throw new Error("cannot decode this"); });
  await ok.mk.refresh();
  await ok.els["mk-go"].click();
  assert.match(ok.els["mk-status"].textContent, /Choose your music file first/);
  ok.els["mk-audio"].files = [{ name: "x.mp3" }];
  await ok.els["mk-go"].click();
  assert.match(ok.els["mk-status"].textContent, /The song was not made: cannot decode this/);
});

test("a chart that is the bare template song (no zip around it) opens too", async () => {
  const song = { sig: "PJS*", version: 0x10001, guid: new Uint8Array(16).fill(7),
    meta: [[0x10000, new Uint8Array(4)], [0x1000, new Uint8Array(4)], [1, new TextEncoder().encode("T")], [2, new TextEncoder().encode("A")]],
    events: [[1, [[0, 0x90, 60, 127, 0]]], [3, [[0, 0xff, 0x51, 3, 8]]]], streams: [] };
  const bytes = buildSong(song);
  assert.ok(isBareSong(bytes));
  const c = await readChart(bytes);
  assert.equal(c.title, "T");
  assert.deepEqual(c.parts, ["guitar", "drums"]);
  assert.equal(c.file, "(not zipped)");
});

// ---- loudness and the volume choices ----------------------------------------------------------------------------
import { lufs, parseLevel, prepareAudioInfo, describeLevel, samplePeakDb, LUFS_PEAK_CEILING_DB } from "../core/convert.js";
import { readFileSync } from "node:fs";
const sine = (hz, secs, amp, rate = 18750) => Float32Array.from({ length: Math.round(secs * rate) }, (_, i) => amp * Math.sin((2 * Math.PI * hz * i) / rate));

test("loudness meter matches the published reference: a full-scale 997 Hz tone on one channel is -3.01 LUFS", () => {
  assert.ok(Math.abs(lufs(sine(997, 6, 1)) - -3.01) < 0.05);
  assert.ok(Math.abs(lufs(sine(997, 6, 0.1)) - -23.01) < 0.05);           // 20 dB less is 20 LU less
  assert.ok(Math.abs(lufs(sine(997, 6, 1, 44100), 44100) - -3.01) < 0.05); // the filters follow the sample rate
  assert.equal(lufs(new Float32Array(1000)), null);                         // under 400 ms: no measurement
  assert.equal(lufs(new Float32Array(18750 * 2)), -Infinity);               // silence
});

test("loudness gating ignores silence between the music", () => {
  const tone = sine(997, 4, 0.2), gap = new Float32Array(18750 * 20);
  const mixed = new Float32Array(tone.length * 2 + gap.length); mixed.set(tone, 0); mixed.set(tone, tone.length + gap.length);
  assert.ok(Math.abs(lufs(mixed) - lufs(tone)) < 0.5);                       // ungated it would read about 5 LU lower
});

test("volume choices are parsed strictly", () => {
  assert.deepEqual(parseLevel("peak:-3"), { kind: "peak", value: -3 });
  assert.deepEqual(parseLevel("lufs:-16"), { kind: "lufs", value: -16 });
  assert.deepEqual(parseLevel("peak"), { kind: "peak", value: 0 });
  for (const bad of ["lufs:3", "peak:3", "peak:-80", "lufs:-80", "loud", "peak:abc"]) assert.throws(() => parseLevel(bad), undefined, bad);
});

test("peak choices put the loudest sample exactly where asked", () => {
  const src = [sine(440, 3, 0.2)];
  for (const [lv, db] of [["peak", 0], ["peak:-1", -1], ["peak:-6", -6], ["peak:-12", -12]]) {
    const { audio, info } = prepareAudioInfo(src.map((c) => c.slice()), 18750, lv);
    assert.ok(Math.abs(samplePeakDb(audio) - db) < 0.01, lv);
    assert.ok(Math.abs(info.peakAfter - db) < 0.01);
  }
  assert.equal(Math.max(...prepareAudio([sine(440, 1, 0.2)], 18750, "peak")), 1);   // the old behaviour is untouched
});

test("a loudness target lands on the target, and never clips", () => {
  const { audio, info } = prepareAudioInfo([sine(997, 6, 0.05)], 18750, "lufs:-16");
  assert.ok(Math.abs(info.lufsAfter - -16) < 0.05 && Math.abs(lufs(audio) - -16) < 0.05);
  assert.ok(!info.limited && info.gainDb > 0);
  const quiet = prepareAudioInfo([sine(997, 6, 0.5)], 18750, "lufs:-50"); assert.ok(quiet.info.gainDb < 0);   // turned down too
  // music with one huge spike: to reach the target the spike would pass -1 dB, so the gain stops there
  const spiky = sine(997, 6, 0.02); spiky[30000] = 0.9;
  const r = prepareAudioInfo([spiky], 18750, "lufs:-14");
  assert.ok(r.info.limited && r.info.peakAfter <= LUFS_PEAK_CEILING_DB + 0.01 && r.info.lufsAfter < -14);
  assert.match(describeLevel(r.info), /could not be reached/);
  assert.throws(() => prepareAudioInfo([new Float32Array(18750 * 3)], 18750, "lufs:-16"), /silent/);
  assert.throws(() => prepareAudioInfo([new Float32Array(1000).fill(0.1)], 18750, "lufs:-16"), /too short/);
  assert.ok(prepareAudioInfo([new Float32Array(1000).fill(0.1)], 18750, "peak:-6").audio.length);              // peak works on short audio
});

test("every volume choice in the pages is understood", () => {
  const html = readFileSync(new URL("../ui/index.html", import.meta.url), "utf8");
  const sels = [...html.matchAll(/<select id="(mk|ed)-level">(.*?)<\/select>/g)];
  assert.equal(sels.length, 2);
  for (const [, , body] of sels) {
    const values = [...body.matchAll(/value="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(values.length >= 12 && values[0] === "peak");
    for (const v of values) assert.doesNotThrow(() => parseLevel(v), v);
    assert.ok(values.some((v) => v.startsWith("lufs:")) && values.includes("none") && values.includes("original"));
  }
});
