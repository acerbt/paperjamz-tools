import test from "node:test";
import assert from "node:assert/strict";
import { createFakeHost } from "../core/fake-host.js";
import * as bt from "../core/beatthis.js";

const audio = (seconds = 10, rate = 44100) => ({ channels: [new Float32Array(rate * seconds).map((_, i) => 0.3 * Math.sin(i / 20)), new Float32Array(rate * seconds)], rate });
const opts = (seen = []) => ({ wait: async () => {}, onUpdate: (j) => seen.push(j.state) });

test("wav bytes: 16-bit mono header, samples clipped and scaled", () => {
  const w = bt.wavBytes(Float32Array.from([0, 1, -1, 2, -2, 0.5]), 22050);
  assert.equal(new TextDecoder().decode(w.subarray(0, 4)) + new TextDecoder().decode(w.subarray(8, 12)), "RIFFWAVE");
  assert.deepEqual(bt.wavInfo(w), { rate: 22050, frames: 6 });
  const v = new DataView(w.buffer);
  assert.deepEqual([1, 2, 3, 4, 5].map((i) => v.getInt16(44 + i * 2, true)), [32767, -32767, 32767, -32768, 16384]);
  assert.equal(w.length, 44 + 12);
});

test("audioToWav mixes to mono at 22050 Hz", () => {
  const w = bt.audioToWav(audio(2).channels, 44100);
  assert.equal(bt.wavInfo(w).rate, 22050);
  assert.ok(Math.abs(bt.wavInfo(w).frames - 44100) < 2);
});

test("status text says what was found and what is installed", async () => {
  const h = createFakeHost({ beat: { gpu: "NVIDIA Test" } });
  const st = await h.call("beat.status", {});
  assert.equal(bt.recommendedVariant(st), "gpu");
  assert.match(bt.describeStatus(st), /not installed.*NVIDIA GPU was found \(NVIDIA Test\)/);
  const none = await createFakeHost({}).call("beat.status", {});
  assert.equal(bt.recommendedVariant(none), "cpu");
  assert.match(bt.describeStatus(none), /No NVIDIA GPU was found, so the CPU build/);
});

test("install polls the job and then reports the build", async () => {
  const h = createFakeHost({ beat: { polls: 3 } });
  const seen = [];
  await bt.install(h, "cpu", opts(seen));
  assert.deepEqual(seen, ["running", "running", "done"]);
  const st = await h.call("beat.status", {});
  assert.match(bt.describeStatus(st), /installed \(CPU build/);
});

test("a failed install is reported with its step and last lines, and nothing is installed", async () => {
  const h = createFakeHost({ beat: { installOutcome: "failed" } });
  await assert.rejects(bt.install(h, "gpu", opts()), /failed at "Installing PyTorch".*cannot use a GPU/);
  assert.equal((await h.call("beat.status", {})).installed, false);
});

test("the host refuses bad builds, a second job, and installs when offline", async () => {
  const h = createFakeHost({ beat: { polls: 5 } });
  await assert.rejects(h.call("beat.install", { variant: "rocm" }), /cpu or gpu/);
  await h.call("beat.install", { variant: "cpu" });
  await assert.rejects(h.call("beat.install", { variant: "cpu" }), /already running/);
  await h.call("beat.cancel", {});
  assert.equal((await h.call("beat.job", {})).state, "cancelled");
  await assert.rejects(createFakeHost({ allowNet: false }).call("beat.install", { variant: "cpu" }), /--offline/);
});

test("analyse writes the audio, gets a beat list back, and the audio is removed", async () => {
  const h = createFakeHost({ beat: { installed: true, variant: "cpu", bpm: 120 } });
  const r = await bt.analyze(h, audio(10), opts());
  assert.ok(r.beats.length >= 18 && r.beats.length <= 20, r.beats.length);
  assert.equal(r.beats[0].n, 1);
  assert.ok(Math.abs(r.beats[1].t - r.beats[0].t - 0.5) < 1e-6);
  assert.equal([...h.files.keys()].filter((k) => k.endsWith(".wav")).length, 0);
  assert.equal([...h.files.keys()].filter((k) => k.endsWith(".beats")).length, 1);
});

test("analyse before installing, or when Beat This fails, says so without inventing beats", async () => {
  await assert.rejects(bt.analyze(createFakeHost({}), audio(3), opts()), /not installed/);
  const h = createFakeHost({ beat: { installed: true, variant: "cpu", analyzeOutcome: "failed" } });
  await assert.rejects(bt.analyze(h, audio(3), opts()), /failed at "Finding the beats".*stopped with code 1/);
  assert.equal([...h.files.keys()].filter((k) => k.endsWith(".wav")).length, 0);
});

test("the host only accepts .wav files in the Analysis folder", async () => {
  const h = createFakeHost({ beat: { installed: true, variant: "cpu" } });
  for (const bad of ["Analysis/../x.wav", "Songs/x.wav", "Analysis/x.mp3", "Analysis/sub/x.wav"]) await assert.rejects(h.call("beat.analyze", { input: bad }), /must be a .wav|not allowed/);
});
