import { createHost } from "./host.js";
import { listUnits, openUnit } from "../core/host-transport.js";
import { Dfu, changeMode, leaveDfu, readBytes, INFO_ADDR, STATE_NAMES } from "../core/dfu.js";
import { parseInfo, describeInfo } from "../core/info.js";
import { backupFlash, sha256Hex } from "../core/backup.js";
import { libraryRoot, saveFile, saveText } from "../core/files.js";
import { listContents } from "../core/extract.js";
import { scanLibrary, readLibraryFile, readContents, describeSlot } from "../core/library.js";
import { layoutForPid } from "../core/layout.js";
import { Stage } from "../core/stage.js";
import { runSync, runRestore } from "../core/sync.js";
import { initCatalog } from "./catalogview.js";
import { initMake } from "./makeview.js";
import { createWorkspace } from "./workspace.js";
import { initEditor } from "./editview.js";
import { runFirmware, runFirmwareRestore, planFirmware, describeFirmwarePlan, DRUM_PID } from "../core/firmware.js";

const host = createHost();
const $ = (id) => document.getElementById(id);
const result = $("result");

// The first thing the page says, so a screen reader user knows where things are.
$("where").textContent = "No instrument looked for yet.";
let unit = null; // { vid, pid, name }

function say(text, { clear = false } = {}) {
  if (clear) result.replaceChildren();
  const p = document.createElement("p");
  p.textContent = text;
  result.append(p);
}

function busy(on) {
  for (const id of ["find", "check", "info", "backup", "extract", "read-unit", "rescan", "cancel", "sync", "restore", "fw-go", "fw-restore"]) $(id).disabled = on;
  if (!on) { syncState(); fwState(); }
}

async function run(fn) {
  busy(true);
  result.replaceChildren();
  try { await fn(); }
  catch (e) { say(`Something went wrong: ${e.message}`); }
  finally { busy(false); }
}

async function find() {
  const found = await listUnits(host);
  if (!found.length) {
    unit = null; useUnit();
    $("where").textContent = "No instrument found.";
    say("No instrument found. Connect it with the USB cable and turn it on, close the original Paper Jamz Pro program, then choose Find instrument again.");
    return;
  }
  unit = found[0];
  $("where").textContent = `Found: ${unit.name}.` + (host.native ? "" : " (This is a simulated unit: the page is not running in the app window.)");
  say(`Found ${unit.name}.`);
  useUnit();
  if (layout?.regions.length) await readUnit();
}

async function needUnit() {
  if (!unit) await find();
  return unit;
}

async function check() {
  if (!(await needUnit())) return;
  const t = await openUnit(host, unit);
  try {
    const d = new Dfu(t);
    const state = await d.getState();
    const st = await d.getStatus();
    say(`State ${state}: ${STATE_NAMES[state] ?? "unknown"}. Status ${st.status === 0 ? "OK" : "error " + st.status}.`);
  } finally { await t.close(); }
}

async function info() {
  if (!(await needUnit())) return;
  const open = () => openUnit(host, unit);
  say("Switching the unit into firmware-update mode to read it…");
  const dfu = await changeMode(open, 2);
  try {
    const block = await readBytes(dfu, INFO_ADDR, 0x1000);
    for (const line of describeInfo(parseInfo(block))) say(line);
  } finally {
    await dfu.close();
    say("Switching the unit back to normal mode…");
    await leaveDfu(open);
    say("Done. The unit is back in normal mode.");
  }
}

const stamp = () => new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);

async function backup() {
  if (!(await needUnit())) return;
  const open = () => openUnit(host, unit);
  say("Switching the unit into firmware-update mode to read it…");
  const dfu = await changeMode(open, 2);
  let result, left = false;
  const leave = async () => {
    say("Switching the unit back to normal mode…");
    try { await leaveDfu(open); left = true; }
    catch (e) { say(`The unit did not come back to normal mode: ${e.message}. Unplug it, take the batteries out for 30 seconds, and plug it in again.`); }
  };
  try {
    let lastTenth = -1;
    result = await backupFlash(dfu, {
      onProgress: ({ pass, passes, done, total }) => {
        const tenth = Math.floor((done * 10) / total);
        if (tenth !== lastTenth) { lastTenth = tenth; say(`Read ${pass} of ${passes}: ${tenth * 10} percent.`); }
      },
    });
  } catch (e) {
    await dfu.close().catch(() => {});
    await leave();
    throw e;
  }
  await dfu.close().catch(() => {});
  // Save before leaving DFU mode: a unit that does not answer the switch must not cost us a finished backup.
  if (result.ok) sessionBackup = { data: result.data, sha256: result.sha256, from: "made in this session" };
  const name = `backup-${stamp()}${result.ok ? "" : "-INCOMPLETE"}`;
  await saveFile(host, `Backups/${name}.bin`, result.data);
  await saveText(host, `Backups/${name}.txt`,
    `${result.ok ? "Complete backup" : "INCOMPLETE backup: " + result.reason}\nsize ${result.size} bytes (0x${result.size.toString(16)})\nSHA-256 ${result.sha256}\n`);
  const where = await libraryRoot(host);
  say(result.ok
    ? `Backup complete and verified: ${result.size} bytes, two reads identical. SHA-256 ${result.sha256}.`
    : `The backup is INCOMPLETE: ${result.reason}. What was read (${result.size} bytes) was saved so we can see how much the unit holds.`);
  say(`Saved as ${name}.bin in the Backups folder of ${where}.`);
  await leave();
  if (left) say("The unit is back in normal mode.");
}

// ---------------------------------------------------------------- songs and sounds: line up changes, then Sync
let sessionBackup = null;   // { data, sha256, from }: always the unit as we last knew it
let writeEnabled = false;
try { writeEnabled = (await host.call("host.info")).writeEnabled === true; } catch { /* the host says nothing: no writing */ }

let firmwareEnabled = false;
try { firmwareEnabled = (await host.call("host.info")).firmwareWrite === true; } catch { /* no firmware writing */ }
let fwFailed = null;        // a firmware bank write that failed part-way
let fwFiles = [];           // .pjf files in the Firmware folder: [{ name, size }]

let layout = null;          // the layout of the connected unit
let stage = null;           // what is lined up
let contents = [];          // what each slot holds now
let library = [];           // what the library folders hold
let failed = null;          // the change that failed part-way, so it can be put back
const picks = new Map();    // "kind:index" -> its <select>

const keyOf = (kind, index) => `${kind}:${index}`;
const cap = (s) => s[0].toUpperCase() + s.slice(1);

function currentText(region) {
  const c = contents.find((x) => x.region === region);
  return c ? describeSlot(c) : `${cap(region.label)}: not read yet`;
}

function syncState() {
  const lined = stage ? stage.size : 0;
  $("sync").disabled = !(writeEnabled && unit && lined && layout?.writable);
  $("cancel").disabled = !lined;
  $("restore").hidden = !failed;
}

function renderStaged() {
  const ul = $("staged");
  ul.replaceChildren();
  const items = stage ? stage.list() : [];
  if (!items.length) { const li = document.createElement("li"); li.textContent = "Nothing is lined up."; ul.append(li); }
  for (const it of items) {
    const li = document.createElement("li");
    li.textContent = `${cap(it.region.label)} will hold "${it.title}"${it.artist ? " by " + it.artist : ""}.` +
      (it.covers.length ? ` It runs over song slot${it.covers.length > 1 ? "s" : ""} ${it.covers.map((i) => i + 1).join(" and ")}, which will no longer hold their own songs.` : "");
    ul.append(li);
  }
  syncState();
}

async function choose(kind, index, path) {
  const sel = picks.get(keyOf(kind, index));
  if (!stage) return;
  if (!path) { stage.remove(kind, index); renderStaged(); return; }
  const item = library.find((x) => x.path === path);
  if (!item) return;
  let bytes;
  try { bytes = await readLibraryFile(host, item.path, item.size); }
  catch (e) { say(`Could not read ${item.file}: ${e.message}`); if (sel) sel.value = stage.get(kind, index)?.path ?? ""; return; }
  const r = stage.put(kind, index, { name: item.file, bytes });
  if (r.ok) { stage.get(kind, index).path = path; if (sel) sel.value = path; }
  else if (sel) sel.value = stage.get(kind, index)?.path ?? "";
  say(r.message);
  renderStaged();
}

function option(value, text) { const o = document.createElement("option"); o.value = value; o.textContent = text; return o; }

function fillSelect(sel, kind, region) {
  sel.replaceChildren(option("", "Leave as it is"));
  for (const it of library) {
    if (it.kind !== kind) continue;
    if (it.sig !== region.sig) continue;
    sel.append(option(it.path, `${it.title}${it.artist ? " by " + it.artist : ""}`));
  }
}

// Labels are made immediately before their controls, so a screen reader attaches each to the right one.
function buildPickers() {
  picks.clear();
  const slots = $("slotlist"), voices = $("voices");
  slots.replaceChildren(); voices.replaceChildren();
  if (!layout || !layout.regions.length) {
    const li = document.createElement("li");
    li.textContent = unit ? `This instrument's memory layout is not known well enough to show its slots yet.` : "No instrument found yet.";
    slots.append(li);
    return;
  }
  for (const region of layout.regions) {
    const kind = region.kind;
    const li = document.createElement("li");
    li.dataset.kind = kind; li.dataset.index = String(region.index);
    const text = document.createElement("span");
    text.id = `now-${kind}-${region.index}`;
    text.textContent = currentText(region);
    li.append(text, document.createTextNode(" "));
    const label = document.createElement("label");
    label.htmlFor = `pick-${kind}-${region.index}`;
    label.textContent = kind === "song" ? `Song for ${region.label}` : `Sound for ${region.label}`;
    const sel = document.createElement("select");
    sel.id = label.htmlFor;
    fillSelect(sel, kind, region);
    sel.addEventListener("change", () => run(() => choose(kind, region.index, sel.value)));
    li.append(label, document.createTextNode(" "), sel);
    // Dragging a library item onto a slot does the same as choosing it in the list.
    li.addEventListener("dragover", (e) => e.preventDefault());
    li.addEventListener("drop", (e) => { e.preventDefault(); const path = e.dataTransfer?.getData("text/plain"); if (path) return run(() => choose(kind, region.index, path)); });
    picks.set(keyOf(kind, region.index), sel);
    (kind === "song" ? slots : voices).append(li);
  }
  if (!voices.children.length) {
    const p = document.createElement("p");
    p.textContent = "This instrument has no sounds to choose.";
    voices.append(p);
  }
}

function refreshNow() {
  for (const region of layout?.regions ?? []) {
    const t = document.getElementById(`now-${region.kind}-${region.index}`);
    if (t) t.textContent = currentText(region);
  }
}

function renderLibrary() {
  const ul = $("liblist");
  ul.replaceChildren();
  if (!library.length) {
    const li = document.createElement("li");
    li.textContent = "Nothing found yet. Put .pjs song files in the Songs folder and .pji sound files in the Instruments folder of your Paper Jamz library, then choose Look in my library again.";
    ul.append(li);
    return;
  }
  for (const it of library) {
    const li = document.createElement("li");
    li.textContent = `${it.kind === "song" ? "Song" : "Sound"}: ${it.title}${it.artist ? " by " + it.artist : ""} (${it.file})`;
    li.draggable = true;
    li.addEventListener("dragstart", (e) => e.dataTransfer?.setData("text/plain", it.path));
    ul.append(li);
  }
}

async function rescan() {
  const r = await scanLibrary(host);
  library = r.items;
  const where = await libraryRoot(host);
  $("library-note").textContent = `Library: ${where}. ${library.length} song or sound file${library.length === 1 ? "" : "s"} found.` + (r.skipped.length ? ` ${r.skipped.length} other file${r.skipped.length === 1 ? " was" : "s were"} not Paper Jamz files and left out.` : "");
  renderLibrary();
  buildPickers();
  for (const [k, it] of stage?.items ?? []) { const sel = picks.get(k); if (sel && it.path) sel.value = it.path; }
}

async function readUnit() {
  if (!(await needUnit())) return;
  const open = () => openUnit(host, unit);
  say("Switching the unit into firmware-update mode to look at its slots…");
  const dfu = await changeMode(open, 2);
  try { contents = await readContents(dfu, layout); }
  finally { await dfu.close(); say("Switching the unit back to normal mode…"); await leaveDfu(open); }
  refreshNow();
  for (const c of contents) say(describeSlot(c) + ".");
}

function useUnit() {
  layout = unit ? layoutForPid(unit.pid) : null;
  stage = layout ? new Stage(layout) : null;
  contents = []; failed = null;
  buildPickers(); renderStaged();
  fwFailed = null; refreshFirmware().catch(() => {});
  if (layout && !layout.writable) say(`Writing to ${layout.name.replace(/ \(.*\)/, "")} is not turned on yet, because its layout has not been checked on a real unit. You can still read it and back it up.`);
}

async function sync() {
  if (!stage?.size || !(await needUnit())) return;
  if (!sessionBackup) {
    say("Making a backup of the whole instrument first. It takes a few minutes, and happens once per session.");
    await backup();
    if (!sessionBackup) { say("The backup was not complete, so nothing was written."); return; }
  }
  const res = await runSync({ host, unit, stage, backup: sessionBackup.data, layout, onSay: (t) => say(t) });
  if (res.image) sessionBackup = { data: res.image, sha256: await sha256Hex(res.image), from: "as last written in this session" };
  if (res.refused) { say(`Nothing was written: ${res.refused}`); return; }
  if (res.none) { say("Nothing is lined up."); return; }
  if (res.ok) {
    stage.cancel(); for (const s of picks.values()) s.value = "";
    renderStaged();
    say(`Done: ${res.done.length} change${res.done.length === 1 ? "" : "s"} written and read back identical. Disconnect and reconnect the instrument, then try it.`);
    await readUnit();
    return;
  }
  failed = res.failed;
  say(`${cap(failed.label)} could not be written (${failed.stage} step): ${failed.reason}.` + (res.done.length ? ` Written before that: ${res.done.join(", ")}.` : ""));
  say(failed.committed
    ? "The new contents were written but could not be read back correctly. Use Put the old contents back to return to what was there."
    : "That slot now holds an unfinished write and will not play. Use Put the old contents back to return to what was there, or press Sync again to retry.");
  syncState();
}

async function restore() {
  if (!failed || !(await needUnit())) return;
  const res = await runRestore({ host, unit, failed, onSay: (t) => say(t) });
  if (res.ok) {
    failed = null;
    say("The old contents are back and read back identical to the backup.");
    await readUnit();
  } else say(`Putting the old contents back FAILED at the ${res.stage} step: ${res.reason}. Keep your backup file safe and do not write anything else.`);
  syncState();
}

// ---------------------------------------------------------------- firmware (drums, off unless the host allows it)
async function refreshFirmware() {
  fwFiles = [];
  if (firmwareEnabled && unit?.pid === DRUM_PID) {
    try { fwFiles = (await host.call("fs.list", { dir: "Firmware" })).filter((f) => /\.pjf$/i.test(f.name)); } catch { /* no folder yet */ }
  }
  const sel = $("fw-file");
  sel.replaceChildren(option("", fwFiles.length ? "Choose a firmware file" : "No .pjf files in the Firmware folder"));
  for (const f of fwFiles) sel.append(option(f.name, `${f.name} (${f.size} bytes)`));
  fwState();
}

function fwState() {
  $("fw-section").hidden = !(firmwareEnabled && unit?.pid === DRUM_PID);
  $("fw-go").disabled = !($("fw-sure").checked && $("fw-file").value);
  $("fw-restore").hidden = !fwFailed;
}

async function reflash() {
  const name = $("fw-file").value;
  if (!name || !$("fw-sure").checked || !(await needUnit())) return;
  if (unit.pid !== DRUM_PID) { say("Firmware writing is only available for the drums."); return; }
  const size = fwFiles.find((f) => f.name === name)?.size;
  const pjfBytes = await readLibraryFile(host, `Firmware/${name}`, size);
  if (!sessionBackup) {
    say("Making a backup of the whole instrument first. It takes a few minutes, and happens once per session.");
    await backup();
    if (!sessionBackup) { say("The backup was not complete, so nothing was written."); return; }
  }
  try {
    for (const line of describeFirmwarePlan(await planFirmware({ pjfBytes, pid: unit.pid, backup: sessionBackup.data }))) say(line);
  } catch (e) { say(`Nothing was written: ${e.message}`); return; }
  const res = await runFirmware({ host, unit, pjfBytes, backup: sessionBackup.data, onSay: (t) => say(t) });
  if (res.image) sessionBackup = { data: res.image, sha256: await sha256Hex(res.image), from: "as last written in this session" };
  if (res.refused) { say(`Nothing was written: ${res.refused}`); return; }
  if (res.ok) {
    $("fw-sure").checked = false;
    say(`Done: ${res.done.join(" and ")} written and read back identical. Turn the drums off and on again.`);
    return;
  }
  fwFailed = res.failed;
  say(`${cap(fwFailed.label)} could not be written (${fwFailed.stage} step): ${fwFailed.reason}.` + (res.done.length ? ` Written before that: ${res.done.join(", ")}.` : ""));
  say(fwFailed.committed
    ? "The new bank was written but could not be read back correctly. Use Put the old firmware back, or write the same file again."
    : "That bank now holds an unfinished write. Use Put the old firmware back, or write the same file again. Do not turn the unit off meanwhile.");
}

async function reflashRestore() {
  if (!fwFailed || !(await needUnit())) return;
  const res = await runFirmwareRestore({ host, unit, failed: fwFailed, onSay: (t) => say(t) });
  if (res.ok) { fwFailed = null; say("The old firmware bank is back and reads back identical to the backup."); }
  else say(`Putting the old firmware back FAILED at the ${res.stage} step: ${res.reason}. Keep your backup file safe.`);
}

async function chosenBackup(inputId) {
  const f = $(inputId).files?.[0];
  if (f) {
    const data = new Uint8Array(await f.arrayBuffer());
    return { data, sha256: await sha256Hex(data), from: `from the file you chose` };
  }
  return sessionBackup;
}

async function extract() {
  const bk = await chosenBackup("exfile");
  if (!bk) { say("There is no backup to read. Back up the instrument first, or choose a saved backup file."); return; }
  let items;
  try { items = listContents(bk.data); } catch (e) { say(`Not possible: ${e.message}`); return; }
  say(`Backup ${bk.from}: ${bk.data.length} bytes, SHA-256 ${bk.sha256}.`);
  let saved = 0;
  for (const it of items) {
    if (it.skipped) { say(`${cap(it.label)}: nothing saved. ${it.skipped}`); continue; }
    const what = it.kind === "song" ? `"${it.title}"${it.artist ? " by " + it.artist : ""}` : `"${it.title}"`;
    try {
      await saveFile(host, `Extracted/${it.name}`, it.bytes);
      saved++;
      say(`${cap(it.label)}: saved ${what} as ${it.name} (${it.bytes.length} bytes).${it.note ? " " + it.note : ""}`);
    } catch (e) {
      if (/exists/.test(e.message)) say(`${cap(it.label)}: ${it.name} is already in the Extracted folder, so it was left alone.`);
      else throw e;
    }
  }
  say(`${saved} file${saved === 1 ? "" : "s"} saved in the Extracted folder of ${await libraryRoot(host)}. These are copies of what is on your unit: keep them in your own library.`);
}
$("extract").addEventListener("click", () => run(extract));
$("read-unit").addEventListener("click", () => run(readUnit));
$("rescan").addEventListener("click", () => run(rescan));
$("cancel").addEventListener("click", () => { stage?.cancel(); for (const s of picks.values()) s.value = ""; renderStaged(); say("Changes cancelled. Nothing was sent."); });
$("sync").addEventListener("click", () => run(sync));
$("restore").addEventListener("click", () => run(restore));
$("fw-go").addEventListener("click", () => run(reflash));
$("fw-restore").addEventListener("click", () => run(reflashRestore));
$("fw-sure").addEventListener("change", fwState);
$("fw-file").addEventListener("change", fwState);

$("find").addEventListener("click", () => run(find));
$("check").addEventListener("click", () => run(check));
$("info").addEventListener("click", () => run(info));
$("backup").addEventListener("click", () => run(backup));

const make = host ? initMake({ $, host, say: (t) => say(t), onSaved: () => rescan().catch(() => {}) }) : null;
if (!make) $("mk-section").hidden = true;
initCatalog({ $, host, say: (t) => say(t), onChart: () => { make?.refresh(); editor?.refresh(); } });
make?.refresh();
const editorUi = { dialog: null };      // filled in once the workspace exists (below)
const editor = host ? initEditor({ $, host, say: (t) => say(t), onSaved: () => rescan().catch(() => {}), dialog: (id, focus) => editorUi.dialog?.(id, focus) }) : null;
if (!host) $("ed-section").hidden = true;
editor?.refresh();
if (editor) {
  // The chart editor is its own keyboard workspace (ui/workspace.js): the events list is the arrange view, and every other part of
  // the editor is a dialog opened by one key from it.
  const D = (key, id, onOpen) => ({ key, el: $(id), onOpen });
  const ws = createWorkspace({
    root: $("ed-app"), first: $("ed-list"), launcher: $("ed-launch"), help: $("ed-d-help"),
    dialogs: [D("o", "ed-d-open"), D("g", "ed-d-go"), D("i", "ed-d-insert"), D("t", "ed-d-tempo"), D("s", "ed-d-sections"), D("c", "ed-d-chords"),
      D("m", "ed-d-music"), D("b", "ed-d-beat", () => editor.refreshBeatThis()), D("r", "ed-d-review"), D("l", "ed-d-listen"), D("f", "ed-d-file")],
    start: () => (editor.chart ? $("ed-list") : $("ed-src")),
    extra: (e) => { if (e.key === "F9" && !e.ctrlKey && !e.altKey) { editor.togglePlay(); return true; } return false; },
    onOpen: () => { editor.refresh(); editor.refreshBeatThis(); },
  });
  editorUi.dialog = (id, focus) => ws.openDialog($(id), focus && $(focus));
  $("ed-launch").addEventListener("click", ws.open);
  $("ed-close").addEventListener("click", ws.close);
}
renderStaged();
await rescan().catch((e) => { $("library-note").textContent = `Could not read the library: ${e.message}`; });
