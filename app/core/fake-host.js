// A host with no hardware: same calls and same limits as the native host, backed by simulated units.
// Used by tests and when the page runs outside the native window.
import { FakeUnit, UsbError } from "./fake-unit.js";

const toB64 = (u8) => { let s = ""; for (let i = 0; i < u8.length; i += 4096) s += String.fromCharCode(...u8.subarray(i, i + 4096)); return btoa(s); };
const IN_OK = new Set([2, 3, 5]);   // UPLOAD, GETSTATUS, GETSTATE
const OUT_OK = new Set([0, 4, 6]);  // DETACH, CLRSTATUS, ABORT. Never 1 (DNLOAD): the native host refuses it too.

const SAFE_PATH = /^(Backups|Extracted|Charts|Songs|Analysis)\/[A-Za-z0-9 ._-]+$/;
const READ_DIRS = new Set(["Songs", "Instruments", "Extracted", "Backups", "Firmware", "Charts"]);
const READ_PATH = /^(Songs|Instruments|Extracted|Backups|Firmware|Charts|Analysis)\/[A-Za-z0-9 ._-]+$/;

class Refused extends Error { constructor(m) { super(m); this.name = "RefusedError"; } }

// Same write policy as the native host (Router.cs): on unless the program was started with --read-only; only the
// guitar; only blocks 0x50..0x7FF (everything below 0x50000 is boot code, identification, firmware and information).
export function createFakeHost({ units = [new FakeUnit({ state: 0 })], allowWrite = true, library = {}, allowFirmware = false, pid = 0x000b, allowNet = true, network = {}, beat = {} } = {}) {
  const open = new Map();
  const pids = new Map();
  const files = new Map(Object.entries(library)); // path ("Songs/x.pjs") -> bytes
  let next = 1;
  // Beat This, simulated: the same calls and limits as host/PaperJamz.Host/BeatThis.cs. A job stays "running" for `polls` looks, then
  // ends as `installOutcome` / `analyzeOutcome` ("done" or "failed"); the beat list it writes is a steady `bpm` four to a bar.
  const bt = { installed: beat.installed ?? false, variant: beat.variant ?? "", weights: false, gpu: beat.gpu ?? "", polls: beat.polls ?? 1, bpm: beat.bpm ?? 120, installOutcome: beat.installOutcome ?? "done", analyzeOutcome: beat.analyzeOutcome ?? "done", job: { state: "idle", kind: "", step: "", output: "", log: [] }, left: 0, final: null };
  const btLook = () => {
    if (bt.job.state === "running" && bt.left-- <= 0) { bt.job = { ...bt.job, ...bt.final }; if (bt.final.onEnd) bt.final.onEnd(); }
    return JSON.parse(JSON.stringify(bt.job));
  };
  const btStart = (kind, step, final) => {
    if (bt.job.state === "running") throw new Refused("a Beat This job is already running");
    bt.job = { state: "running", kind, step, output: "", log: [`== ${step}`] };
    bt.left = bt.polls - 1; bt.final = final;
  };
  const get = (h) => { const t = open.get(h); if (!t) throw new UsbError("no such handle"); return t; };
  const methods = {
    "host.info": async () => ({ platform: "simulated", version: "0", writeEnabled: allowWrite, firmwareWrite: allowFirmware, networkEnabled: allowNet }),
    "usb.list": async () => units.map(() => ({ vid: 0x1a88, pid, name: `Paper Jamz Pro ${pid === 0x000c ? "drums" : "guitar"} (simulated)` })),
    "usb.open": async ({ vid, pid }) => {
      if (vid !== 0x1a88) throw new UsbError("device not present");
      const t = await units[0].open();
      const handle = next++;
      open.set(handle, t);
      pids.set(handle, pid);
      return { handle };
    },
    "usb.controlIn": async ({ handle, request, value, length }) => {
      if (!IN_OK.has(request)) throw new Refused(`request ${request} is not allowed`);
      if (length > 4096) throw new Refused("length above 4096");
      return toB64(await get(handle).controlIn(request, value, length));
    },
    "usb.controlOut": async ({ handle, request, value }) => {
      if (!OUT_OK.has(request)) throw new Refused(`request ${request} is not allowed`);
      await get(handle).controlOut(request, value);
      return null;
    },
    "usb.download": async ({ handle, block, b64 }) => {
      if (!allowWrite) throw new Refused("this copy of the program was started read-only");
      const data = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      if (data.length > 4096) throw new Refused("more than 4096 bytes in one block");
      const hpid = pids.get(handle);
      if (hpid === 0x000c && allowFirmware) {
        // Drum firmware banks 4 and 5 only (0x20000 to 0x3FFFF); the empty closing block may be the one just past a bank.
        if (!Number.isInteger(block) || block < 0x20 || block > 0x40 || (data.length > 0 && block >= 0x40)) {
          throw new Refused(`block ${block} is outside the part of the flash that may be written`);
        }
      } else {
        if (hpid !== 0x000b) throw new Refused("writing is only enabled for the guitar");
        if (!Number.isInteger(block) || block < 0x50 || block > 0x800 || (data.length > 0 && block >= 0x800)) {
          throw new Refused(`block ${block} is outside the part of the flash that may be written`);
        }
      }
      await get(handle).download(block, data);
      return null;
    },
    "fs.root": async () => ({ path: "(simulated library folder)" }),
    "fs.append": async ({ path, b64, truncate }) => {
      if (!SAFE_PATH.test(path) || path.includes("..")) throw new Refused(`path ${path} is not allowed`);
      if (truncate && files.has(path)) throw new Refused("file exists; existing files are never overwritten");
      const chunk = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      const old = truncate ? new Uint8Array(0) : files.get(path) ?? new Uint8Array(0);
      const merged = new Uint8Array(old.length + chunk.length);
      merged.set(old); merged.set(chunk, old.length);
      files.set(path, merged);
      return null;
    },
    "fs.list": async ({ dir }) => {
      if (!READ_DIRS.has(dir)) throw new Refused(`folder ${dir} is not allowed`);
      return [...files].filter(([p]) => p.startsWith(dir + "/")).map(([p, d]) => ({ name: p.slice(dir.length + 1), size: d.length }));
    },
    "fs.read": async ({ path, offset = 0, length }) => {
      if (!READ_PATH.test(path) || path.includes("..")) throw new Refused(`path ${path} is not allowed`);
      const d = files.get(path);
      if (!d) throw new Refused("no such file");
      if (!(length > 0) || length > 1024 * 1024) throw new Refused("length must be 1 to 1048576");
      return toB64(d.subarray(offset, offset + length));
    },
    // The same limits as Net.cs. `network` maps an address to { status, body (Uint8Array), location } or { error }; anything not
    // listed behaves like an unreachable host. Redirects are reported, never followed.
    "net.download": async ({ url, dest }) => {
      if (!allowNet) throw new Refused("this copy of the program was started with --offline");
      let u;
      try { u = new URL(url); } catch { throw new Refused("that address is not one the program may fetch"); }
      const cdn = u.hostname === "cdn.paperjamzpro.com" && /^\/songs\/[A-Za-z0-9_.-]+\.zip$/.test(u.pathname);
      const s3 = /^s3([.-][a-z0-9-]+)?\.amazonaws\.com$/i.test(u.hostname) && /^\/wowwee\.pjp\.assets\/songs\/[A-Za-z0-9_.-]+\.zip$/.test(u.pathname);
      if (u.protocol !== "https:" || u.port || u.search || u.hash || !(cdn || s3)) throw new Refused("that address is not one the program may fetch");
      const name = u.pathname.slice(u.pathname.lastIndexOf("/") + 1);
      if (dest !== `Charts/${name}`) throw new Refused("the file must be saved in the Charts folder under the name in the address");
      const r = network[url];
      if (!r || r.error) return { ok: false, status: 0, error: `could not connect: ${r?.error ?? "no such host"}` };
      if (r.status < 200 || r.status >= 300) return { ok: false, status: r.status, error: r.status >= 300 && r.status < 400 ? `redirected${r.location ? " to " + new URL(r.location).hostname : ""} (not followed here)` : r.reason ?? "", location: r.location ?? "" };
      const d = r.body ?? new Uint8Array(0);
      if (d.length > 50 * 1024 * 1024) return { ok: false, status: r.status, error: "the answer is over the 52428800 byte limit" };
      if (d.length < 22 || d[0] !== 0x50 || d[1] !== 0x4b) return { ok: false, status: r.status, error: `the answer (${d.length} bytes) is not a zip file, so it was not saved` };
      if (files.has(dest)) throw new Refused("file exists; existing files are never overwritten");
      files.set(dest, d);
      const sha = [...new Uint8Array(await crypto.subtle.digest("SHA-256", d))].map((b) => b.toString(16).padStart(2, "0")).join("");
      return { ok: true, status: r.status, size: d.length, sha256: sha, saved: dest };
    },
    "beat.status": async () => ({ installed: bt.installed, variant: bt.variant, torch: bt.installed ? "torch 2.x cuda " + (bt.variant === "gpu") : "", weights: bt.weights, gpu: { found: !!bt.gpu, name: bt.gpu }, uv: true, folder: "(simulated)", job: btLook() }),
    "beat.install": async ({ variant }) => {
      if (!allowNet) throw new Refused("this copy of the program was started with --offline");
      if (variant !== "cpu" && variant !== "gpu") throw new Refused("the build must be cpu or gpu");
      btStart("install", "Installing PyTorch", bt.installOutcome === "done"
        ? { state: "done", log: ["Installed"], onEnd: () => { bt.installed = true; bt.variant = variant; } }
        : { state: "failed", log: ["FAILED: PyTorch was installed but cannot use a GPU on this computer"] });
      return { started: true };
    },
    "beat.analyze": async ({ input }) => {
      if (!/^Analysis\/[A-Za-z0-9 ._-]+\.wav$/.test(input) || input.includes("..")) throw new Refused("the input must be a .wav file in the Analysis folder");
      if (!bt.installed) throw new Refused("Beat This is not installed yet");
      if (!allowNet && !bt.weights) throw new Refused("the first analysis downloads Beat This's model, and this copy of the program was started with --offline");
      const wav = files.get(input);
      if (!wav) throw new Refused("that audio file is not there");
      const out = input.slice(0, -4) + ".beats";
      if (files.has(out)) throw new Refused("a beat list with that name already exists");
      const dv = new DataView(wav.buffer, wav.byteOffset, wav.byteLength);
      const seconds = dv.getUint32(40, true) / 2 / dv.getUint32(24, true);
      btStart("analyze", "Finding the beats", bt.analyzeOutcome === "done"
        ? { state: "done", output: out, log: ["Wrote " + out], onEnd: () => {
            const lines = [];
            for (let i = 0, t = 0.4; t < seconds; i++, t += 60 / bt.bpm) lines.push(`${t.toFixed(3)}\t${(i % 4) + 1}`);
            files.set(out, new TextEncoder().encode(lines.join("\n") + "\n")); files.delete(input); bt.weights = true;
          } }
        : { state: "failed", log: ["FAILED: beat_this.exe stopped with code 1."], onEnd: () => files.delete(input) });
      return { started: true };
    },
    "beat.job": async () => btLook(),
    "beat.cancel": async () => { if (bt.job.state === "running") bt.job = { ...bt.job, state: "cancelled" }; return null; },
    "usb.close": async ({ handle }) => { const t = open.get(handle); open.delete(handle); pids.delete(handle); if (t) await t.close(); return null; },
  };
  return {
    units, files,
    async call(method, params = {}) {
      const fn = methods[method];
      if (!fn) throw new Refused(`unknown host call ${method}`);
      return fn(params);
    },
  };
}
