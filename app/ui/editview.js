// The "Chart editor" section. All the music logic is in core/chart.js, core/beats.js and core/chartinput.js; this file is the
// page: the event list, the playhead, typed input, undo, sections, listening, saving. See docs/CHART_EDITOR.md.
import {
  INSTRUMENTS, ChartError, newChart, add, remove, sortItems, byUid, itemsOf, Timing, chartFromEvents, chordsFromText, parseChordSymbol,
  parseKey, makeScale, defaultScaleSteps, extractClip, pasteClip, saveSection, arrange, describeItem, clock, chordName, noteName, NAMES, copyKinds,
} from "../core/chart.js";
import { parseBeats, flagBeats, tempoMapFromBeats, applyTempoMap, estimateBeats } from "../core/beats.js";
import * as be from "../core/beatedit.js";
import { parseTimeText, parseNoteText, parseItemValue, valueText, valueHint } from "../core/chartinput.js";
import { planPreview } from "../core/previewplan.js";
import { readChart, prepareAudio, prepareAudioInfo, describeLevel, makeSongFromChart, songFileName } from "../core/convert.js";
import { parseSong } from "../core/pjsong.js";
import { readAll, saveFile, saveText } from "../core/files.js";
import * as bt from "../core/beatthis.js";
import { decodeWithBrowser } from "./makeview.js";

const PART_OF_SIG = { PJSG: "guitar", PJSM: "mic", PJSD: "drums" };
const ID_INSTRUMENT = { 1: "guitar", 2: "mic", 3: "drums" };
const KIND_FOR = { chord: "guitar", cue: "guitar", note: "mic", mark: "mic" };

// Sounds for Play: clicks, chord tones, cue ticks and melody notes from core/previewplan.js, and the person's music, through Web Audio.
export function createPlayer() {
  let ctx = null, timer = null;
  const stop = () => { clearTimeout(timer); timer = null; if (ctx) { try { ctx.close(); } catch { /* already closed */ } ctx = null; } };
  return {
    get playing() { return !!ctx; },
    stop,
    play({ plan, from, end, audio, audioDelay = 0, chartDelay = 0, onEnd = () => {} }) {
      stop();
      const Ctx = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (!Ctx) throw new Error("this browser cannot play sound");
      ctx = new Ctx();
      const t0 = ctx.currentTime + 0.15;
      const master = ctx.createGain();
      master.gain.value = 0.35;
      master.connect(ctx.destination);
      for (const p of plan) {
        const at = t0 + (p.t - from) + chartDelay;
        if (at < ctx.currentTime) continue;
        for (const f of p.freqs) {
          const o = ctx.createOscillator(), g = ctx.createGain();
          o.type = p.kind === "chord" ? "triangle" : p.kind === "note" ? "sine" : "square";
          o.frequency.value = f;
          const level = p.kind === "chord" ? 0.12 : p.kind === "accent" ? 0.5 : 0.3;
          g.gain.setValueAtTime(0, at);
          g.gain.linearRampToValueAtTime(level, at + 0.005);
          g.gain.setValueAtTime(level, at + Math.max(0.01, p.dur - 0.02));
          g.gain.linearRampToValueAtTime(0, at + p.dur);
          o.connect(g); g.connect(master);
          o.start(at); o.stop(at + p.dur + 0.01);
        }
      }
      if (audio) {
        const buf = ctx.createBuffer(audio.channels.length, audio.channels[0].length, audio.rate);
        audio.channels.forEach((c, i) => buf.copyToChannel(c, i));
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.connect(master);
        const wait = Math.max(0, audioDelay - from), into = Math.max(0, from - audioDelay);
        if (into < buf.duration) src.start(t0 + wait, into);
      }
      timer = setTimeout(() => { stop(); onEnd(); }, (Math.max(0, end - from) + chartDelay) * 1000 + 500);
    },
  };
}

export function initEditor({ $, host, say = () => {}, decode = decodeWithBrowser, player = createPlayer(), onSaved = () => {}, wait, dialog = (id, focus) => $(focus)?.focus?.() }) {
  let chart = null, selUid = null, head = 0, clip = null, audio = null, undo = [], redo = [], sources = new Map();
  let bl = null, blSel = 0, blHist = [];                                  // the beats under review
  const status = (t) => { $("ed-status").textContent = t; say(t); };
  const pick = (id) => $(id).value || $(id).children?.[0]?.value || "";         // the chosen option, or the first (a page shows the first by default)
  const num = (id, d = 0) => { const v = Number($(id).value); return Number.isFinite(v) ? v : d; };
  const timing = () => new Timing(chart);
  const fail = (e) => status(e instanceof ChartError || e instanceof Error ? e.message : String(e));
  const need = () => { if (!chart) throw new ChartError("Open a chart or start a new one first."); return chart; };
  const pos = (t) => `${clock(t)}, ${timing().position(t).text}`;

  // Every change goes through here: one undo step, the list rebuilt, the result said.
  function change(fn) {
    need();
    const before = JSON.stringify(chart);
    try {
      const msg = fn();
      undo.push(before);
      if (undo.length > 100) undo.shift();
      redo = [];
      sortItems(chart);
      render();
      if (msg) status(msg);
      return true;
    } catch (e) { chart = JSON.parse(before); render(); fail(e); return false; }
  }

  function restore(text, verb) {
    chart = JSON.parse(text);
    if (!byUid(chart, selUid)) selUid = null;
    render();
    status(verb);
  }

  function render() {
    const list = $("ed-list");
    list.replaceChildren();
    $("ed-sec-list").replaceChildren();
    if (!chart) { $("ed-pos").textContent = "No chart open."; return; }
    const tm = timing();
    for (const it of chart.items) {
      const o = document.createElement("option");
      o.value = String(it.uid);
      o.textContent = describeItem(chart, it, tm);
      list.append(o);
    }
    if (selUid !== null) list.value = String(selUid);
    for (const [name, c] of Object.entries(chart.sections)) {
      const o = document.createElement("option");
      o.value = name;
      o.textContent = `${name} (${c.barsLong} bar${c.barsLong === 1 ? "" : "s"}, ${c.items.length} item${c.items.length === 1 ? "" : "s"})`;
      $("ed-sec-list").append(o);
    }
    $("ed-title").value = chart.title; $("ed-artist").value = chart.artist; $("ed-end").value = String(chart.end);
    showSelection();
    showPos();
  }

  function showSelection() {
    const it = chart && byUid(chart, selUid);
    $("ed-sel-time").value = it ? clock(it.t) : "";
    $("ed-sel-value").value = it ? valueText(it) : "";
    $("ed-sel-label").textContent = it ? `New value. ${valueHint(it)}` : "New value (select an event first)";
  }

  function showPos() {
    if (!chart) return;
    const tm = timing(), ch = itemsOf(chart, "chord").filter((c) => c.t <= head + 1e-9).at(-1);
    $("ed-pos").textContent = `Playhead ${clock(head)}, ${tm.position(head).text}, ${tm.bpmAt(head).toFixed(1)} BPM` + (ch ? `, chord ${chordName(ch)}` : "");
  }

  function moveHead(t, announce = true) {
    need();
    head = Math.max(0, Math.min(chart.end, t));
    showPos();
    if (announce) say(`${pos(head)}`);
  }

  const unitQ = () => {
    const v = $("ed-unit").value;
    if (v === "bar") { const b = timing().barAtQ(timing().quarters(head)); return (b.num * 4) / b.den; }
    return Number(v);
  };
  const gridStep = (dir) => { const tm = timing(); moveHead(tm.seconds(tm.stepQ(tm.quarters(head), unitQ(), dir))); };
  const beatStep = (dir) => { const tm = timing(); moveHead(tm.seconds(tm.stepQ(tm.quarters(head), tm.beatQ(head), dir))); };
  const barStep = (dir) => {
    const tm = timing(), p = tm.position(head);
    const bar = dir > 0 ? p.bar + 1 : (p.beat === 1 && p.frac < 0.004 ? p.bar - 1 : p.bar);
    moveHead(tm.timeAt(Math.max(1, bar), 1));
  };
  const snapped = (t) => { if (!$("ed-snap").checked) return t; const tm = timing(); return tm.seconds(tm.snapQ(tm.quarters(t), unitQ())); };
  const at = (t) => Math.round(t * 18750) / 18750;

  // ---------------------------------------------------------------- opening and starting
  async function listSources() {
    sources = new Map();
    const sel = $("ed-src");
    sel.replaceChildren();
    for (const dir of ["Charts", "Songs"]) {
      let files = [];
      try { files = await host.call("fs.list", { dir }); } catch { /* folder not there yet */ }
      for (const f of files) {
        if (!/\.(zip|pjs|json)$/i.test(f.name)) continue;
        const o = document.createElement("option");
        o.value = `${dir}/${f.name}`;
        o.textContent = `${dir === "Songs" ? "Song: " : /\.json$/i.test(f.name) ? "Saved chart: " : "Chart: "}${f.name}`;
        sources.set(o.value, f);
        sel.append(o);
      }
    }
    $("ed-open").disabled = sources.size === 0;
  }

  async function open() {
    const path = pick("ed-src");
    if (!path) return status("Nothing to open yet. Download a chart in the catalog, or start a new one.");
    try {
      const bytes = await readAll(host, path);
      let c;
      if (/\.json$/i.test(path)) c = JSON.parse(new TextDecoder().decode(bytes));
      else {
        const part = $("ed-part").value;
        let song, title, artist;
        if (/^Songs\//.test(path)) {
          song = parseSong(bytes);
          const t = (id) => { const m = song.meta.find(([i]) => i === id); return m ? new TextDecoder("latin1").decode(m[1]) : ""; };
          title = t(1); artist = t(2);
        } else {
          const ch = await readChart(bytes);
          song = ch.song; title = ch.title; artist = ch.artist;
        }
        const tracks = song.events.map(([id]) => ID_INSTRUMENT[id]).filter(Boolean);
        const use = tracks.includes(part) ? part : (PART_OF_SIG[song.sig] && tracks.includes(PART_OF_SIG[song.sig]) ? PART_OF_SIG[song.sig] : tracks[0]);
        if (!use) throw new Error("this file has no part for any instrument");
        const recs = song.events.find(([id]) => INSTRUMENTS[use] === id)[1];
        c = chartFromEvents(recs, use, { title, artist, guid: song.guid });
        $("ed-part").value = use;
        if (use !== part) say(`This file has no ${part} part, so the ${use} part was opened.`);
      }
      chart = c; undo = []; redo = []; selUid = c.items[0]?.uid ?? null; head = 0;
      render();
      status(`Opened ${path}: ${chart.instrument} part, ${chart.items.length} events, ${clock(chart.end)} long.`);
    } catch (e) { fail(e); }
  }

  function startNew() {
    try {
      const part = $("ed-part").value;
      chart = newChart({ title: $("ed-title").value, artist: $("ed-artist").value, instrument: part, end: num("ed-end", 60) || 60 });
      undo = []; redo = []; selUid = chart.items[0].uid; head = 0;
      render();
      status(`Started a new ${part} chart at 120 BPM in 4/4. Set the tempo, or map it from your music, then add ${part === "guitar" ? "chords" : part === "mic" ? "notes" : "a scale"}.`);
    } catch (e) { fail(e); }
  }

  // ---------------------------------------------------------------- inserting and editing
  function insertAt(item, what) {
    const t = at(snapped(head));
    return change(() => {
      if (KIND_FOR[item.kind] && KIND_FOR[item.kind] !== chart.instrument) throw new ChartError(`${what}s belong to ${KIND_FOR[item.kind]} songs; this chart is for the ${chart.instrument}.`);
      chart.items = chart.items.filter((i) => !(i.kind === item.kind && Math.abs(i.t - t) < 1 / 18750 && (item.kind !== "note" || i.pitch === item.pitch) && (item.kind !== "mark" || i.cc === item.cc)));
      const it = add(chart, { ...item, t });
      selUid = it.uid;
      return `Inserted ${describeItem(chart, it)}.`;
    });
  }
  function insertChord() {
    try { need(); const p = parseChordSymbol($("ed-chord").value); if (insertAt({ kind: "chord", root: p.root, quality: p.quality, shift: 0 }, "Chord")) { const tm = timing(); moveHead(tm.seconds(tm.quarters(at(snapped(head))) + unitQ()), false); } }
    catch (e) { fail(e); }
  }
  function insertNote() {
    try {
      need();
      const pitch = parseNoteText($("ed-pitch").value), tm = timing(), t = at(snapped(head));
      const len = tm.seconds(tm.quarters(t) + unitQ()) - t, prev = itemsOf(chart, "note").at(-1);
      if (insertAt({ kind: "note", pitch, len, vel: prev?.vel ?? 100, ch: prev?.ch ?? 0 }, "Note")) moveHead(t + len, false);
    } catch (e) { fail(e); }
  }

  function apply() {
    try {
      const it = byUid(need(), selUid);
      if (!it) throw new ChartError("Select an event in the list first.");
      const patch = it.kind === "cue" ? {} : parseItemValue(it, $("ed-sel-value").value);
      const first0 = (it.kind === "tempo" || it.kind === "sig") && it.t === 0 && itemsOf(chart, it.kind)[0] === it;
      const t = first0 ? 0 : at(parseTimeText($("ed-sel-time").value, timing()));
      change(() => { Object.assign(it, patch, { t }); head = t; return `Changed to ${describeItem(chart, it)}.`; });
    } catch (e) { fail(e); }
  }

  function removeSelected() {
    try {
      const it = byUid(need(), selUid);
      if (!it) throw new ChartError("Select an event in the list first.");
      if ((it.kind === "tempo" || it.kind === "sig") && itemsOf(chart, it.kind).length === 1) throw new ChartError(`A chart needs at least one ${it.kind === "tempo" ? "tempo" : "time signature"}.`);
      const i = chart.items.indexOf(it), desc = describeItem(chart, it);
      change(() => { remove(chart, it.uid); selUid = (chart.items[i] ?? chart.items[i - 1])?.uid ?? null; return `Deleted ${desc}.`; });
    } catch (e) { fail(e); }
  }

  function nudge(dir) {
    try {
      const it = byUid(need(), selUid);
      if (!it) throw new ChartError("Select an event in the list first.");
      if ((it.kind === "tempo" || it.kind === "sig") && it.t === 0) throw new ChartError("The first tempo and time signature stay at the start.");
      const tm = timing(), t = at(tm.seconds(tm.stepQ(tm.quarters(it.t), unitQ(), dir)));
      change(() => { it.t = Math.max(0, t); head = it.t; return `Moved to ${pos(it.t)}.`; });
    } catch (e) { fail(e); }
  }

  function setTempo() {
    try {
      const bpm = num("ed-bpm"), t = head === 0 ? 0 : at(head);
      const fake = parseItemValue({ kind: "tempo" }, String(bpm));
      change(() => {
        const ex = itemsOf(chart, "tempo").find((x) => Math.abs(x.t - t) < 1 / 18750);
        if (ex) Object.assign(ex, fake); else selUid = add(chart, { kind: "tempo", t, ...fake }).uid;
        return `Tempo ${bpm} BPM from ${pos(t)}. Other events keep their times in seconds.`;
      });
    } catch (e) { fail(e); }
  }
  function setSig() {
    try {
      const v = parseItemValue({ kind: "sig" }, $("ed-sig").value), t = head === 0 ? 0 : at(head);
      change(() => {
        const ex = itemsOf(chart, "sig").find((x) => Math.abs(x.t - t) < 1 / 18750);
        if (ex) Object.assign(ex, v); else selUid = add(chart, { kind: "sig", t, ...v }).uid;
        return `Time signature ${v.num}/${v.den} from ${pos(t)}; a new bar starts there.`;
      });
    } catch (e) { fail(e); }
  }
  function setScale() {
    try {
      const v = parseItemValue({ kind: "scale" }, $("ed-key").value || defaultText()), t = head === 0 ? 0 : at(head);
      change(() => {
        const ex = itemsOf(chart, "scale").find((x) => Math.abs(x.t - t) < 1 / 18750);
        if (ex) Object.assign(ex, v); else selUid = add(chart, { kind: "scale", t, ...v }).uid;
        return `Scale ${describeItem(chart, byUid(chart, selUid) ?? ex)} set.`;
      });
    } catch (e) { fail(e); }
  }
  const defaultText = () => `C ${chart?.instrument === "guitar" ? "Major pentatonic" : "Major"}`;

  // ---------------------------------------------------------------- tempo from beats: load, review, apply
  function showBeats() {
    const list = $("ed-bl");
    list.replaceChildren();
    if (!bl) { $("ed-bl-report").textContent = "No beats loaded."; return; }
    const bars = [];
    let bar = 0, beat = 0;
    bl.forEach((b, i) => {
      if (b.down) { bar++; beat = 1; } else beat++;
      const o = document.createElement("option");
      o.value = String(i);
      o.textContent = `${clock(b.t)}: ${bar ? `bar ${bar} beat ${beat}` : "lead-in"}${b.down ? " (starts a bar)" : ""}`;
      list.append(o);
    });
    blSel = Math.max(0, Math.min(bl.length - 1, blSel));
    list.value = String(blSel);
    $("ed-bl-report").textContent = be.report(bl).text;
  }
  function loadBeats(list, what) {
    bl = list; blSel = 0; blHist = [];
    showBeats();
    status(`${what} ${be.report(bl).text} Review them, then press Apply.`);
  }
  const editBeats = (fn) => {
    try {
      if (!bl) throw new ChartError("Load a beat list or make an estimate first.");
      const before = bl, r = fn(bl);
      const next = r.beats ?? r;
      blHist.push(before); bl = next;
      showBeats();
      status(r.text ?? be.report(bl).text);
    } catch (e) { fail(e); }
  };
  const perOpts = () => ({ perBar: num("ed-perbar", 4), firstDownbeat: num("ed-first", 1) });
  async function useBeatList() {
    try {
      need();
      const file = $("ed-beats").files?.[0];
      if (!file) throw new ChartError("Choose a beat list file first (made by Beat This!, or one beat time per line).");
      const beats = parseBeats(await file.text());
      loadBeats(flagBeats(beats, perOpts()), `${beats.length} beats loaded.`);
    } catch (e) { fail(e); }
  }
  async function estimate() {
    try {
      need();
      if (!audio) throw new ChartError("Choose your music file first (in Listen).");
      status("Listening for the beat…");
      const x = prepareAudio(audio.channels, audio.rate, "none");
      const est = estimateBeats(x, 18750, { bpmRange: [num("ed-bmin", 70), num("ed-bmax", 180)] });
      loadBeats(flagBeats(est.beats, perOpts()), `Rough estimate (${Math.round(est.confidence * 100)}% sure). This is a guess; a Beat This! list is better.`);
    } catch (e) { fail(e); }
  }
  function applyBeats() {
    try {
      need();
      if (!bl) throw new ChartError("Load a beat list or make an estimate first.");
      const map = tempoMapFromBeats(bl, { mode: $("ed-bl-mode").value || "fit", tolerance: num("ed-tol", 40) / 1000 });
      change(() => { applyTempoMap(chart, map); if (chart.end < bl.at(-1).t) chart.end = Math.ceil(bl.at(-1).t + 2); return `Tempo mapped: ${map.notes.join("; ")}. Bar 1 starts at ${clock(map.origin)}. Play it with the clicks on to check.`; });
    } catch (e) { fail(e); }
  }
  const blIndex = () => Number($("ed-bl").value || blSel) || 0;
  const blHead = () => { blSel = blIndex(); if (bl?.[blSel]) { head = bl[blSel].t; showPos(); } };
  function snapBeats() {
    editBeats((b) => {
      if (!audio) throw new ChartError("Choose your music file first (in Listen).");
      const r = be.snapToOnsets(b, prepareAudio(audio.channels, audio.rate, "none"));
      return { beats: r.beats, text: `${r.moved} of ${b.length} beats moved to a nearby sound. ${be.report(r.beats).text}` };
    });
  }

  // ---------------------------------------------------------------- Beat This (installed and run by the host)
  let btBusy = false;
  const btShow = (job) => {
    $("ed-bt-log").value = (job.log ?? []).slice(-40).join("\n");
    if (job.state === "running" && job.step) $("ed-bt-status").textContent = `${job.kind === "install" ? "Installing" : "Analysing"}: ${job.step}.`;
  };
  async function btRefresh() {
    try {
      const st = await host.call("beat.status", {});
      $("ed-bt-status").textContent = bt.describeStatus(st);
      if (!btBusy) $("ed-bt-variant").value = st.installed ? st.variant : bt.recommendedVariant(st);
      $("ed-bt-run").disabled = !st.installed;
      return st;
    } catch (e) { $("ed-bt-status").textContent = `Could not ask the host about Beat This: ${e.message}`; return null; }
  }
  async function btInstall() {
    if (btBusy) return status("A Beat This job is already running.");
    btBusy = true;
    try {
      const variant = $("ed-bt-variant").value || "cpu";
      status(`Installing the ${variant === "gpu" ? "GPU" : "CPU"} build of Beat This. This is a large download and can take several minutes; the window stays usable.`);
      await bt.install(host, variant, { onUpdate: btShow, wait });
      btBusy = false;
      await btRefresh();
      status("Beat This is installed. Choose your music in the Listen panel, then find the beats.");
    } catch (e) { btBusy = false; await btRefresh(); fail(e); } finally { btBusy = false; }
  }
  async function btRun() {
    if (btBusy) return status("A Beat This job is already running.");
    try {
      if (!audio) throw new ChartError("Choose your music file first (press L for Listen).");
      btBusy = true;
      status("Preparing your music for Beat This…");
      const r = await bt.analyze(host, audio, { onUpdate: btShow, wait });
      btBusy = false;
      await btRefresh();
      loadBeats(flagBeats(r.beats, perOpts()), `Beat This found ${r.beats.length} beats. Press R to review them.`);
    } catch (e) { btBusy = false; await btRefresh(); fail(e); } finally { btBusy = false; }
  }
  async function btCancel() {
    try { await host.call("beat.cancel", {}); status("Asked the running job to stop."); } catch (e) { fail(e); }
  }

  // ---------------------------------------------------------------- chords from text
  function putText() {
    try {
      need();
      if (chart.instrument !== "guitar") throw new ChartError("Chord text is for guitar songs.");
      const r = chordsFromText(chart, $("ed-text").value, num("ed-startbar", 1));
      change(() => {
        const t0 = r.chords[0].t;
        chart.items = chart.items.filter((i) => !(i.kind === "chord" && i.t >= t0 - 1e-9 && i.t < r.endTime - 1e-9));
        for (const c of r.chords) add(chart, c);
        if (r.key) {
          chart.items = chart.items.filter((i) => !(i.kind === "scale" && Math.abs(i.t - (t0 === 0 ? 0 : t0)) < 1e-9));
          add(chart, makeScale(r.key.tonic, defaultScaleSteps(chart.instrument, r.key.mode), t0));
        }
        if (chart.end < r.endTime) chart.end = Math.ceil(r.endTime);
        head = t0;
        return `${r.chords.length} chords put in from bar ${num("ed-startbar", 1)} to bar ${r.endBar - 1}. ${r.notes.join("; ")}`;
      });
    } catch (e) { fail(e); }
  }

  // ---------------------------------------------------------------- copy, paste, sections
  const range = () => [Math.max(1, Math.round(num("ed-sec-from", 1))), Math.max(1, Math.round(num("ed-sec-to", 1)))];
  function saveSec() {
    try {
      need();
      const [a, b] = range(), name = $("ed-sec-name").value.trim();
      change(() => { const c = saveSection(chart, name, a, b); return `Saved ${name}: bars ${a} to ${b}, ${c.items.length} items. Drop it in anywhere with Drop the section in.`; });
    } catch (e) { fail(e); }
  }
  function copyBars() {
    try { need(); const [a, b] = range(); clip = extractClip(chart, a, b); status(`Copied bars ${a} to ${b}: ${clip.items.length} items.${clip.items.length ? "" : " There was nothing in them."}`); }
    catch (e) { fail(e); }
  }
  function pasteAt(c, label) {
    if (!c) return status("Copy some bars first.");
    change(() => { const made = pasteClip(chart, c, at(snapped(head)), { replace: $("ed-replace").checked }); head = at(snapped(head)); return `${label} put in at ${pos(head)}: ${made.length} items.`; });
  }
  function dropSection() {
    try { need(); const n = pick("ed-sec-list"); if (!n) throw new ChartError("There is no saved section yet."); pasteAt(chart.sections[n], n); } catch (e) { fail(e); }
  }
  function deleteSection() {
    try { need(); const n = pick("ed-sec-list"); if (!n) throw new ChartError("There is no saved section to delete."); change(() => { delete chart.sections[n]; return `Deleted the section ${n}.`; }); } catch (e) { fail(e); }
  }
  function layOut() {
    try {
      need();
      const names = $("ed-arr").value.split(",").map((s) => s.trim()).filter(Boolean);
      if (!names.length) throw new ChartError("Write the section names in order, separated by commas.");
      change(() => { const r = arrange(chart, names, at(snapped(head)), { replace: $("ed-replace").checked }); return `Laid out ${names.join(", ")}: ${r.placed} items, ending at ${pos(r.end)}.`; });
    } catch (e) { fail(e); }
  }

  // ---------------------------------------------------------------- listening
  async function chooseAudio() {
    const f = $("ed-audio").files?.[0];
    audio = null;
    if (!f) return;
    try { status(`Reading ${f.name}…`); audio = await decode(f); audio.name = f.name; status(`${f.name} is ready: ${Math.round(audio.channels[0].length / audio.rate)} seconds.`); }
    catch (e) { fail(e); }
  }
  function play() {
    try {
      need();
      const off = num("ed-off", 0), plan = planPreview(chart, head, chart.end, { beats: $("ed-p-beats").checked, chords: $("ed-p-chords").checked, cues: $("ed-p-cues").checked, notes: $("ed-p-notes").checked });
      player.play({ plan, from: head, end: chart.end, audio: $("ed-p-audio").checked ? audio : null, audioDelay: off > 0 ? off : 0, chartDelay: off < 0 ? -off : 0, onEnd: () => say("Finished.") });
      say(`Playing from ${pos(head)}.`);
    } catch (e) { fail(e); }
  }
  const stop = () => { if (player.playing) { player.stop(); say("Stopped."); } };

  // ---------------------------------------------------------------- saving
  const freeName = (base, ext, taken) => { let n = `${base}${ext}`, k = 2; while (taken.some((t) => t.toLowerCase() === n.toLowerCase())) n = `${base} ${k++}${ext}`; return n; };
  const clean = (s) => String(s).replace(/[^A-Za-z0-9 ._-]+/g, "").replace(/\s+/g, " ").trim();
  async function names(dir) { try { return (await host.call("fs.list", { dir })).map((f) => f.name); } catch { return []; } }

  async function save() {
    try {
      need();
      const name = freeName(clean(`${chart.title || "Chart"} ${chart.instrument}`).slice(0, 80) || "Chart", ".pjchart.json", await names("Charts"));
      await saveText(host, `Charts/${name}`, JSON.stringify(chart));
      status(`Saved ${name} in the Charts folder. Open it again from the Open list after pressing Look again (or restarting).`);
      await listSources();
    } catch (e) { fail(e); }
  }

  async function build() {
    try {
      need();
      const f = $("ed-audio").files?.[0];
      if (!audio || !f) throw new ChartError("Choose your music file first (in Listen). A song needs audio.");
      status("Building the song…");
      const { audio: x, info } = prepareAudioInfo(audio.channels, audio.rate, $("ed-level").value || "peak");
      const levelNote = describeLevel(info);
      const r = makeSongFromChart(chart, x, num("ed-off", 0));
      const name = songFileName({ title: chart.title || "Song", artist: chart.artist || "Unknown" }, chart.instrument, await names("Songs"));
      await saveFile(host, `Songs/${name}`, r.bytes);
      const m = Math.floor(r.seconds / 60), s = String(Math.round(r.seconds % 60)).padStart(2, "0");
      status(`Saved ${name} (${r.bytes.length} bytes, ${m}:${s}) in the Songs folder. ${levelNote}` + (r.slots > 1 ? ` It is bigger than one song slot (${r.slots.toFixed(2)} slots), so it will use two.` : "") + " Press Look in my library again to use it. Not tested on an instrument.");
      onSaved(name);
    } catch (e) { fail(e); }
  }

  // ---------------------------------------------------------------- keys (the list keeps its own Up and Down)
  function onKey(e) {
    if (!chart) return;
    const k = e.key, ctrl = e.ctrlKey || e.metaKey, alt = e.altKey, shift = e.shiftKey;
    const done = (fn) => { e.preventDefault?.(); fn(); };
    const list = $("ed-list");
    const idx = () => chart.items.findIndex((i) => i.uid === selUid);
    const select = (i) => { const it = chart.items[Math.max(0, Math.min(chart.items.length - 1, i))]; if (it) { selUid = it.uid; list.value = String(it.uid); head = it.t; showSelection(); showPos(); say(describeItem(chart, it)); } };
    if (ctrl && !alt && k.toLowerCase() === "z") return done(() => { const p = undo.pop(); if (p === undefined) return status("Nothing to undo."); redo.push(JSON.stringify(chart)); restore(p, "Undone."); });
    if (ctrl && !alt && k.toLowerCase() === "y") return done(() => { const p = redo.pop(); if (p === undefined) return status("Nothing to redo."); undo.push(JSON.stringify(chart)); restore(p, "Redone."); });
    if (ctrl && !alt && k.toLowerCase() === "c") {
      const it = byUid(chart, selUid);
      if (!it || !copyKinds(chart).includes(it.kind)) return;
      return done(() => {
        const tm = timing(), c = { ...it, dq: 0 };
        delete c.uid; delete c.t;
        if (it.kind === "note") { c.lenQ = tm.quarters(it.t + it.len) - tm.quarters(it.t); delete c.len; }
        clip = { lenQ: 0.001, barsLong: 1, items: [c] };
        say(`Copied ${describeItem(chart, it)}.`);
      });
    }
    if (ctrl && !alt && k.toLowerCase() === "v") return done(() => pasteAt(clip, "Copied item"));
    if (ctrl && k === "Home") return done(() => moveHead(0));
    if (ctrl && k === "End") return done(() => moveHead(chart.end));
    if (ctrl && k === "PageUp") return done(() => beatStep(-1));
    if (ctrl && k === "PageDown") return done(() => beatStep(1));
    if (alt && shift && k === "ArrowLeft") return done(() => gridStep(-1));
    if (alt && shift && k === "ArrowRight") return done(() => gridStep(1));
    if (!ctrl && !alt && k === "PageUp") return done(() => barStep(-1));
    if (!ctrl && !alt && k === "PageDown") return done(() => barStep(1));
    if (!ctrl && !alt && k === "ArrowLeft") return done(() => select(idx() - 1));
    if (!ctrl && !alt && k === "ArrowRight") return done(() => select(idx() + 1));
    if (!ctrl && !alt && k === " ") return done(() => (player.playing ? stop() : play()));
    if (!ctrl && !alt && k === "Delete") return done(removeSelected);
    if (!ctrl && !alt && k === "Enter") return done(() => dialog("ed-d-event", "ed-sel-value"));
    if (!ctrl && !alt && k.toLowerCase() === "p") return done(() => nudge(shift ? -1 : 1));
  }

  // ---------------------------------------------------------------- wiring
  const on = (id, ev, fn) => $(id).addEventListener(ev, fn);
  on("ed-open", "click", open); on("ed-new", "click", startNew);
  on("ed-title", "change", () => chart && change(() => { chart.title = $("ed-title").value; return "Title changed."; }));
  on("ed-artist", "change", () => chart && change(() => { chart.artist = $("ed-artist").value; return "Artist changed."; }));
  on("ed-end", "change", () => chart && change(() => { const v = num("ed-end", chart.end); if (!(v >= 1)) throw new ChartError("The song is at least a second long."); chart.end = v; return `The song is ${clock(v)} long.`; }));
  on("ed-list", "change", () => { const it = chart && byUid(chart, Number($("ed-list").value)); if (it) { selUid = it.uid; head = it.t; showSelection(); showPos(); } });
  on("ed-list", "keydown", onKey);
  on("ed-go", "click", () => { try { moveHead(parseTimeText($("ed-goto").value, timing())); } catch (e) { fail(e); } });
  on("ed-goto", "keydown", (e) => { if (e.key === "Enter") { e.preventDefault?.(); $("ed-go").click(); } });
  for (const [id, fn] of [["ed-prev-bar", () => barStep(-1)], ["ed-next-bar", () => barStep(1)], ["ed-prev-beat", () => beatStep(-1)], ["ed-next-beat", () => beatStep(1)], ["ed-prev-grid", () => gridStep(-1)], ["ed-next-grid", () => gridStep(1)]]) on(id, "click", () => { try { need(); fn(); } catch (e) { fail(e); } });
  on("ed-add-chord", "click", insertChord);
  on("ed-chord", "keydown", (e) => { if (e.key === "Enter") { e.preventDefault?.(); insertChord(); } });
  on("ed-add-cue", "click", () => { try { need(); insertAt({ kind: "cue" }, "Strum cue"); } catch (e) { fail(e); } });
  on("ed-add-note", "click", insertNote);
  on("ed-pitch", "keydown", (e) => { if (e.key === "Enter") { e.preventDefault?.(); insertNote(); } });
  on("ed-add-mark", "click", () => { try { need(); const v = parseItemValue({ kind: "mark" }, `${$("ed-cc").value} ${$("ed-ccv").value}`); insertAt({ kind: "mark", ...v }, "Marker"); } catch (e) { fail(e); } });
  on("ed-apply", "click", apply); on("ed-delete", "click", removeSelected);
  on("ed-earlier", "click", () => nudge(-1)); on("ed-later", "click", () => nudge(1));
  on("ed-undo", "click", () => onKey({ key: "z", ctrlKey: true })); on("ed-redo", "click", () => onKey({ key: "y", ctrlKey: true }));
  on("ed-set-bpm", "click", setTempo); on("ed-set-sig", "click", setSig); on("ed-set-scale", "click", setScale);
  on("ed-use-beats", "click", useBeatList); on("ed-estimate", "click", estimate);
  on("ed-bl", "change", blHead);
  on("ed-bl-halve", "click", () => editBeats((b) => be.halve(b)));
  on("ed-bl-double", "click", () => editBeats((b) => be.double(b)));
  on("ed-bl-repair", "click", () => editBeats((b) => { const r = be.repair(b); return { beats: r.beats, text: `${r.filled} skipped beat${r.filled === 1 ? "" : "s"} filled, ${r.dropped} doubled beat${r.dropped === 1 ? "" : "s"} dropped. ${be.report(r.beats).text}` }; }));
  on("ed-bl-snap", "click", snapBeats);
  on("ed-bl-meter", "change", () => { const m = Number($("ed-bl-meter").value) || null; if (m) editBeats((b) => be.setMeter(b, m)); });
  on("ed-bl-first", "click", () => editBeats((b) => be.setFirstDownbeat(b, blIndex(), Number($("ed-bl-meter").value) || null)));
  on("ed-bl-toggle", "click", () => editBeats((b) => be.toggleDown(b, blIndex())));
  on("ed-bl-delete", "click", () => editBeats((b) => be.removeBeat(b, blIndex())));
  on("ed-bl-add", "click", () => editBeats((b) => be.addBeat(b, at(head))));
  on("ed-bl-earlier", "click", () => editBeats((b) => be.moveBeat(b, blIndex(), -0.01)));
  on("ed-bl-later", "click", () => editBeats((b) => be.moveBeat(b, blIndex(), 0.01)));
  on("ed-bl-undo", "click", () => { const p = blHist.pop(); if (!p) return status("Nothing to undo in the beats."); bl = p; showBeats(); status(`Undone. ${be.report(bl).text}`); });
  on("ed-bl-apply", "click", applyBeats);
  on("ed-bl-discard", "click", () => { bl = null; blHist = []; showBeats(); status("The beats were discarded."); });
  on("ed-bl-play", "click", () => { try { if (!bl) throw new ChartError("Load a beat list or make an estimate first."); const from = bl[blIndex()]?.t ?? 0; player.play({ plan: be.clickPlan(bl, from), from, end: bl.at(-1).t + 1, audio: $("ed-p-audio").checked ? audio : null, onEnd: () => say("Finished.") }); say(`Playing the beats from ${clock(from)}.`); } catch (e) { fail(e); } });
  on("ed-bt-install", "click", btInstall); on("ed-bt-run", "click", btRun); on("ed-bt-cancel", "click", btCancel);
  on("ed-put-text", "click", putText);
  on("ed-sec-save", "click", saveSec); on("ed-copy", "click", copyBars); on("ed-paste", "click", () => { try { need(); pasteAt(clip, "Copied bars"); } catch (e) { fail(e); } });
  on("ed-sec-drop", "click", dropSection); on("ed-sec-delete", "click", deleteSection); on("ed-arrange", "click", layOut);
  on("ed-audio", "change", chooseAudio);
  on("ed-play", "click", play); on("ed-stop", "click", stop);
  on("ed-save", "click", save); on("ed-build", "click", build);
  $("ed-open").disabled = true;
  return { refresh: listSources, refreshBeatThis: btRefresh, togglePlay: () => (player.playing ? stop() : play()), get chart() { return chart; }, onKey };
}
