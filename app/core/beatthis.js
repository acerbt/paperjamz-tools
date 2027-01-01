// Beat This! through the host: describe what is installed, install it (CPU or GPU), run it on the person's music and read the
// beat list it writes. The host does the downloading and running (host/PaperJamz.Host/BeatThis.cs); this file is the page's side:
// it writes the audio the host will analyse, polls the job, and turns failures into plain sentences. A failed install or analysis
// is reported as it is; nothing here falls back to another method on its own.
import { toMono, resample } from "./resample.js";
import { saveFile, readAll } from "./files.js";
import { parseBeats } from "./beats.js";

export const BEAT_RATE = 22050;   // the rate Beat This works at; sending it directly saves it a resampling step

export class BeatThisError extends Error { constructor(m) { super(m); this.name = "BeatThisError"; } }

// 16-bit mono WAV bytes from floats in -1..1.
export function wavBytes(samples, rate = BEAT_RATE) {
  const n = samples.length, out = new Uint8Array(44 + n * 2), v = new DataView(out.buffer);
  const tag = (o, s) => { for (let i = 0; i < 4; i++) out[o + i] = s.charCodeAt(i); };
  tag(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); tag(8, "WAVE"); tag(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  tag(36, "data"); v.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) v.setInt16(44 + i * 2, Math.max(-32768, Math.min(32767, Math.round(samples[i] * 32767))), true);
  return out;
}

export function wavInfo(b) {
  const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
  return { rate: v.getUint32(24, true), frames: v.getUint32(40, true) / 2 };
}

export const audioToWav = (channels, rate) => wavBytes(resample(toMono(channels), rate, BEAT_RATE), BEAT_RATE);

// What the Beat This panel says about the host's answer to beat.status.
export function describeStatus(st) {
  const gpu = st.gpu?.found ? `An NVIDIA GPU was found (${st.gpu.name}).` : "No NVIDIA GPU was found, so the CPU build is the one to use.";
  if (!st.installed) return `Beat This is not installed. ${gpu}`;
  const what = st.variant === "gpu" ? "GPU build" : "CPU build";
  return `Beat This is installed (${what}${st.torch ? `, ${st.torch}` : ""}). ${st.weights ? "Its model is already downloaded." : "Its model (about 80 MB) downloads the first time it runs."}`;
}

export const recommendedVariant = (st) => (st.gpu?.found ? "gpu" : "cpu");

// Waits for the running job to end, telling onUpdate about each new look. `wait(ms)` is a parameter so tests need no real time.
export async function pollJob(host, { onUpdate = () => {}, wait = (ms) => new Promise((r) => setTimeout(r, ms)), every = 1000, limit = 3 * 3600 * 1000 } = {}) {
  for (let spent = 0; spent <= limit; spent += every) {
    const job = await host.call("beat.job", {});
    onUpdate(job);
    if (job.state !== "running") return job;
    await wait(every);
  }
  throw new BeatThisError("The job is still running after three hours; it was left running in the background.");
}

const lastLines = (job, n = 2) => (job.log ?? []).slice(-n).join(" ");

export async function install(host, variant, opts = {}) {
  await host.call("beat.install", { variant });
  const job = await pollJob(host, opts);
  if (job.state === "cancelled") throw new BeatThisError("The install was cancelled. What was already downloaded is kept and is reused next time.");
  if (job.state !== "done") throw new BeatThisError(`The install failed at "${job.step}". ${lastLines(job)}`);
  return job;
}

// Writes the music (mono, 22050 Hz) into the library, has the host analyse it, and reads the beat list back.
// Returns { beats (parseBeats' result), job }.
export async function analyze(host, audio, opts = {}) {
  const name = `beat-${Date.now()}`;
  const wav = audioToWav(audio.channels, audio.rate);
  await saveFile(host, `Analysis/${name}.wav`, wav);
  await host.call("beat.analyze", { input: `Analysis/${name}.wav` });
  const job = await pollJob(host, opts);
  if (job.state === "cancelled") throw new BeatThisError("The analysis was cancelled.");
  if (job.state !== "done" || !job.output) throw new BeatThisError(`Beat This failed at "${job.step}". ${lastLines(job)}`);
  const text = new TextDecoder().decode(await readAll(host, job.output));
  return { beats: parseBeats(text), job };
}
