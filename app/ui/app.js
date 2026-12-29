import { createHost } from "./host.js";
import { listUnits, openUnit } from "../core/host-transport.js";
import { Dfu, changeMode, readBytes, INFO_ADDR, STATE_NAMES } from "../core/dfu.js";
import { parseInfo, describeInfo } from "../core/info.js";
import { backupFlash, sha256Hex } from "../core/backup.js";
import { libraryRoot, saveFile, saveText } from "../core/files.js";
import { planWrite, describePlan, planRestore, executeWrite, DfuWriter, WriteRefused, CONFIRM } from "../core/writer.js";
import { listContents } from "../core/extract.js";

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
  for (const id of ["find", "check", "info", "backup", "plan", "extract"]) $(id).disabled = on;
  if (on) { $("write").disabled = true; $("restore").disabled = true; } else syncWriteButtons();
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
    unit = null;
    $("where").textContent = "No instrument found.";
    say("No instrument found. Connect it with the USB cable and turn it on, close the original Paper Jamz Pro program, then choose Find instrument again.");
    return;
  }
  unit = found[0];
  $("where").textContent = `Found: ${unit.name}.` + (host.native ? "" : " (This is a simulated unit: the page is not running in the app window.)");
  say(`Found ${unit.name}.`);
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
    await changeMode(open, 0);
    say("Done. The unit is back in normal mode.");
  }
}

const stamp = () => new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);

async function backup() {
  if (!(await needUnit())) return;
  const open = () => openUnit(host, unit);
  say("Switching the unit into firmware-update mode to read it…");
  const dfu = await changeMode(open, 2);
  let result;
  try {
    let lastTenth = -1;
    result = await backupFlash(dfu, {
      onProgress: ({ pass, passes, done, total }) => {
        const tenth = Math.floor((done * 10) / total);
        if (tenth !== lastTenth) { lastTenth = tenth; say(`Read ${pass} of ${passes}: ${tenth * 10} percent.`); }
      },
    });
  } finally {
    await dfu.close();
    say("Switching the unit back to normal mode…");
    await changeMode(open, 0);
  }
  if (result.ok) sessionBackup = { data: result.data, sha256: result.sha256, from: "made in this session" };
  const name = `backup-${stamp()}${result.ok ? "" : "-INCOMPLETE"}`;
  await saveFile(host, `Backups/${name}.bin`, result.data);
  await saveText(host, `Backups/${name}.txt`,
    `${result.ok ? "Complete backup" : "INCOMPLETE backup: " + result.reason}\nsize ${result.size} bytes (0x${result.size.toString(16)})\nSHA-256 ${result.sha256}\n`);
  const where = await libraryRoot(host);
  say(result.ok
    ? `Backup complete and verified: ${result.size} bytes, two reads identical. SHA-256 ${result.sha256}.`
    : `The backup is INCOMPLETE: ${result.reason}. What was read (${result.size} bytes) was saved so we can see how much the unit holds.`);
  say(`Saved as ${name}.bin in the Backups folder of ${where}. The unit is back in normal mode.`);
}

// ---------------------------------------------------------------- writing (off unless the program was started with --allow-write)
let sessionBackup = null;   // { data, sha256, from }
let currentPlan = null;     // a plan that has been shown and not yet written
let failedPlan = null;      // a plan whose write failed part-way: its blocks can be restored from the backup
let writeEnabled = false;
try { writeEnabled = (await host.call("host.info")).writeEnabled === true; } catch { /* the host says nothing: no writing */ }
$("write-status").textContent = writeEnabled
  ? "Writing is turned on in this copy of the program. Nothing is sent until you plan a write, type the phrase and press the write button."
  : "Writing is turned off in this copy of the program, so you can plan a write here but not send it. Start the program with --allow-write to turn it on.";

function syncWriteButtons() {
  const typed = $("phrase").value === CONFIRM;
  $("write").disabled = !(writeEnabled && currentPlan && typed);
  $("restore").disabled = !(writeEnabled && failedPlan && typed);
}
$("phrase").addEventListener("input", syncWriteButtons);

async function chosenBackup(inputId = "bkfile") {
  const f = $(inputId).files?.[0];
  if (f) {
    const data = new Uint8Array(await f.arrayBuffer());
    return { data, sha256: await sha256Hex(data), from: `from the file you chose` };
  }
  return sessionBackup;
}

async function plan() {
  currentPlan = null; failedPlan = null;
  const f = $("file").files?.[0];
  if (!f) { say("Choose a song or instrument file first."); return; }
  const bk = await chosenBackup();
  if (!bk) { say("A write needs a complete backup first. Use Back up everything on the instrument, or choose a saved backup file."); return; }
  const [kind, index] = $("target").value.split(":");
  const bytes = new Uint8Array(await f.arrayBuffer());
  try {
    const p = await planWrite({ kind, index: Number(index), bytes, backup: bk.data });
    currentPlan = { ...p, backup: bk };
    say(`Backup ${bk.from}: ${bk.data.length} bytes, SHA-256 ${bk.sha256}.`);
    for (const line of describePlan(p)) say(line);
    say(writeEnabled
      ? `Nothing has been sent. To go ahead, type ${CONFIRM} in the box and press Write to the instrument.`
      : "Nothing has been sent, and writing is turned off in this copy of the program.");
  } catch (e) {
    if (!(e instanceof WriteRefused)) throw e;
    say(`Not possible: ${e.message}`);
  }
}

async function doWrite(p, { expectUnchanged }) {
  const open = () => openUnit(host, unit);
  say("Switching the unit into firmware-update mode…");
  const plain = await changeMode(open, 2);
  const dfu = new DfuWriter(plain.t);
  let res, last = "";
  try {
    res = await executeWrite(dfu, p, p.backup.data, {
      confirm: $("phrase").value, expectUnchanged,
      onProgress: ({ phase, done, total }) => {
        const tenth = Math.floor((done * 10) / total), key = `${phase}${tenth}`;
        if (key !== last) { last = key; say(`${{ check: "Checking the unit against the backup", write: "Writing", verify: "Reading back" }[phase]}: ${tenth * 10} percent.`); }
      },
    });
  } finally {
    await dfu.close();
    say("Switching the unit back to normal mode…");
    await changeMode(open, 0);
  }
  return res;
}

async function write() {
  if (!currentPlan || !(await needUnit())) return;
  const p = currentPlan;
  const res = await doWrite(p, { expectUnchanged: true }).catch((e) => { if (e instanceof WriteRefused) { say(`Nothing was written: ${e.message}`); return null; } throw e; });
  $("phrase").value = "";
  if (!res) { syncWriteButtons(); return; }
  currentPlan = null;
  if (res.ok) {
    say(`Written and verified: ${res.blocksSent} blocks read back identical to what was sent.`);
    if (res.tail.checked) say(res.tail.unchanged
      ? "The block just past the file is unchanged, so the unit erased only the blocks it was given (4 KiB at a time)."
      : "The block just past the file changed: the unit erases in larger pieces than 4 KiB. The song itself was written correctly, but this needs a look before more writes.");
    say("Disconnect and reconnect the instrument, then try the song on it.");
  } else {
    failedPlan = p;
    say(`The write FAILED at the ${res.stage} step: ${res.reason}. ${res.blocksSent} of ${res.blocks} blocks had been sent.`);
    say("The slot may now hold the start of the new song over the rest of an old one, which will not play properly. Use Put the old contents back (type the phrase again) to restore it from the backup.");
  }
  syncWriteButtons();
}

async function restore() {
  if (!failedPlan || !(await needUnit())) return;
  const p = { ...(await planRestore(failedPlan, failedPlan.backup.data)), backup: failedPlan.backup };
  const res = await doWrite(p, { expectUnchanged: false }).catch((e) => { if (e instanceof WriteRefused) { say(`Nothing was written: ${e.message}`); return null; } throw e; });
  $("phrase").value = "";
  if (res?.ok) { failedPlan = null; say("The old contents are back and read back identical to the backup."); }
  else if (res) say(`Restoring FAILED at the ${res.stage} step: ${res.reason}. Keep the backup file safe and do not write anything else.`);
  syncWriteButtons();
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
const cap = (s) => s[0].toUpperCase() + s.slice(1);

$("extract").addEventListener("click", () => run(extract));
$("plan").addEventListener("click", () => run(plan));
$("write").addEventListener("click", () => run(write));
$("restore").addEventListener("click", () => run(restore));

$("find").addEventListener("click", () => run(find));
$("check").addEventListener("click", () => run(check));
$("info").addEventListener("click", () => run(info));
$("backup").addEventListener("click", () => run(backup));
