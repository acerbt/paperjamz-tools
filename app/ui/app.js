import { createHost } from "./host.js";
import { listUnits, openUnit } from "../core/host-transport.js";
import { Dfu, changeMode, readBytes, INFO_ADDR, STATE_NAMES } from "../core/dfu.js";
import { parseInfo, describeInfo } from "../core/info.js";
import { backupFlash } from "../core/backup.js";
import { libraryRoot, saveFile, saveText } from "../core/files.js";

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
  for (const id of ["find", "check", "info", "backup"]) $(id).disabled = on;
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

$("find").addEventListener("click", () => run(find));
$("check").addEventListener("click", () => run(check));
$("info").addEventListener("click", () => run(info));
$("backup").addEventListener("click", () => run(backup));
