// The "Make a song from your music" section: pick a downloaded chart and your own MP3 or FLAC, and the song for one
// instrument is saved in the Songs folder of your library, ready for the usual Sync. All the work is in core/convert.js.
import { readChart, prepareAudioInfo, describeLevel, findOffset, makeSongFile, songFileName, MIN_QUALITY, MAX_OFFSET } from "../core/convert.js";
import { readAll, saveFile } from "../core/files.js";

const NAMES = { guitar: "guitar", mic: "microphone", drums: "drums" };

// The browser's own decoder (MP3, FLAC, WAV, AAC, Ogg, whatever this system plays). -> { channels: Float32Array[], rate }
export async function decodeWithBrowser(file) {
  const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext;
  if (!Ctx) throw new Error("this browser cannot decode audio");
  const ctx = new Ctx();
  try {
    const buf = await ctx.decodeAudioData(await file.arrayBuffer());
    return { channels: Array.from({ length: buf.numberOfChannels }, (_, c) => Float32Array.from(buf.getChannelData(c))), rate: buf.sampleRate };
  } finally { ctx.close?.(); }
}

export function initMake({ $, host, say = () => {}, decode = decodeWithBrowser, onSaved = () => {} }) {
  let charts = new Map();              // file name -> { chart, bytes }

  const status = (t) => { $("mk-status").textContent = t; say(t); };

  async function refresh() {
    let list = [];
    try { list = (await host.call("fs.list", { dir: "Charts" })).filter((f) => /\.zip$/i.test(f.name)); } catch { /* no Charts folder yet */ }
    charts = new Map();
    const sel = $("mk-chart");
    sel.replaceChildren();
    for (const f of list) {
      const o = document.createElement("option");
      o.value = f.name;
      try {
        const bytes = await readAll(host, `Charts/${f.name}`);
        const chart = await readChart(bytes);
        charts.set(f.name, { chart, bytes });
        o.textContent = `${chart.title || f.name} by ${chart.artist || "unknown"} (${chart.parts.map((p) => NAMES[p]).join(", ")})`;
      } catch (e) { o.textContent = `${f.name} (cannot be read: ${e.message})`; o.disabled = true; }
      sel.append(o);
    }
    if (charts.size && !charts.has(sel.value)) sel.value = [...charts.keys()][0];
    $("mk-go").disabled = charts.size === 0;
    if (!charts.size) status("No charts yet. Find a song in the catalog above and press its download button.");
    syncParts();
  }

  // Only offer the instruments the chosen chart has a part for.
  function syncParts() {
    const entry = charts.get($("mk-chart").value);
    const opts = [...($("mk-inst").options ?? [])];
    for (const o of opts) o.disabled = !!entry && !entry.chart.parts.includes(o.value);
    const now = opts.find((o) => o.value === $("mk-inst").value);
    if (!now || now.disabled) { const ok = opts.find((o) => !o.disabled); if (ok) $("mk-inst").value = ok.value; }
  }

  async function make() {
    const entry = charts.get($("mk-chart").value);
    const file = $("mk-audio").files?.[0];
    if (!entry) return status("Choose a chart first.");
    if (!file) return status("Choose your music file first (an MP3 or FLAC you own).");
    const inst = $("mk-inst").value;
    $("mk-go").disabled = true;
    try {
      status(`Reading ${file.name}…`);
      const dec = await decode(file);
      status("Preparing the audio…");
      const { audio, info } = prepareAudioInfo(dec.channels, dec.rate, $("mk-level").value || "peak");
      const levelNote = describeLevel(info);
      let offset = Number($("mk-off").value) || 0;
      if ($("mk-auto").checked) {
        try {
          const f = findOffset(audio, entry.chart);
          const how = f.offset > 0 ? `your music starts ${f.offset.toFixed(2)} s before the chart expects` : `your music starts ${(-f.offset).toFixed(2)} s after the chart expects`;
          if (!f.used) status(`The automatic match found an offset of ${f.offset.toFixed(2)} s, over the ${MAX_OFFSET} s limit, so it was ignored (match ${Math.round(f.quality * 100)}%). Is this the same recording as the chart? Use the offset box to set it by hand.`);
          else {
            status(`Lined up automatically: ${how} (match ${Math.round(f.quality * 100)}%).${f.quality < MIN_QUALITY ? " That match is weak: this may be a different recording or edit than the chart was made for." : ""}`);
            offset += f.offset;
          }
        } catch (e) { status(`Could not line up automatically: ${e.message}. Using only the offset box.`); }
      }
      const r = makeSongFile(entry.chart, audio, inst, offset);
      let taken = [];
      try { taken = (await host.call("fs.list", { dir: "Songs" })).map((f) => f.name); } catch { /* no Songs folder yet */ }
      const name = songFileName(entry.chart, inst, taken);
      await saveFile(host, `Songs/${name}`, r.bytes);
      const m = Math.floor(r.seconds / 60), s = String(Math.round(r.seconds % 60)).padStart(2, "0");
      status(`Saved ${name} (${r.bytes.length} bytes, ${m}:${s}) in the Songs folder. ${levelNote}` +
        (r.padded ? ` ${r.padded.toFixed(2)} s of silence was put in front of the music.` : "") +
        (r.moved ? ` The chart's notes were moved ${r.moved.toFixed(2)} s later.` : "") +
        (r.slots > 1 ? ` It is bigger than one song slot (${r.slots.toFixed(2)} slots), so it will use two.` : "") +
        " Press Look in my library again to use it.");
      onSaved(name);
    } catch (e) { status(`The song was not made: ${e.message}`); }
    finally { $("mk-go").disabled = charts.size === 0; }
  }

  $("mk-chart").addEventListener("change", syncParts);
  $("mk-go").addEventListener("click", make);
  $("mk-go").disabled = true;
  return { refresh, make };
}
