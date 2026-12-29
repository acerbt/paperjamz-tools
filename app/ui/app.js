import { createHost } from "./host.js";
import { listUnits, openUnit } from "../core/host-transport.js";
import { Dfu, changeMode, readBytes, INFO_ADDR, STATE_NAMES } from "../core/dfu.js";
import { parseInfo, describeInfo } from "../core/info.js";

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
  for (const id of ["find", "check", "info"]) $(id).disabled = on;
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

$("find").addEventListener("click", () => run(find));
$("check").addEventListener("click", () => run(check));
$("info").addEventListener("click", () => run(info));
