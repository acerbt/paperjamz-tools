import test from "node:test";
import assert from "node:assert/strict";
import { FakeUnit } from "../core/fake-unit.js";
import { createFakeHost } from "../core/fake-host.js";
import { installDom, UI_IDS, textOf, optionTexts } from "./dom.js";
import { makeFlash, makeSong, makeInstrument } from "./helpers.js";

const els = installDom(UI_IDS);
const unit = new FakeUnit({ state: 0, image: makeFlash() });
const before = unit.image.slice();
const library = {
  "Songs/New Song.pjs": makeSong({ title: "New Song", artist: "Someone", audioBytes: 30000 }),
  "Songs/Long Song.pjs": makeSong({ title: "Long Song", artist: "Someone", audioBytes: 0x240000 }),
  "Instruments/Rectifier.pji": makeInstrument({ title: "Rectifier", size: 90000 }),
  "Instruments/Too Big.pji": makeInstrument({ title: "Too Big", size: 0x130000 }),
  "Songs/Broken.pjs": new Uint8Array([1, 2, 3]),
};
globalThis.__pjSimulatedHost = createFakeHost({ units: [unit], library });
const lines = () => els.result.children.map((c) => c.textContent).join("\n");
const downloads = () => unit.log.filter((l) => l[0] === 0x21 && l[1] === 1).length;
const pickOf = (li) => li.children.find((c) => c.tag === "select");
const slot = (i) => els.slotlist.children[i];
const sound = () => els.voices.children[0];

await import("../ui/app.js");

test("the library is listed, with files that are not Paper Jamz files left out", () => {
  assert.match(els["library-note"].textContent, /4 song or sound files found/);
  assert.match(els["library-note"].textContent, /1 other file was not Paper Jamz files/);
  assert.match(textOf(els.liblist), /Song: New Song by Someone/);
});

test("finding the unit shows what each slot holds, from reading only their first blocks", async () => {
  await els.find.click();
  assert.equal(els.slotlist.children.length, 3);
  assert.match(textOf(slot(1)), /Song slot 2: "Old Two" by Test Artist/);
  assert.match(textOf(sound()), /The instrument: "Old Instrument"/);
  assert.equal(unit.state, 0, "back in normal mode");
  assert.equal(downloads(), 0);
});

test("labels come right before their controls", () => {
  for (const li of [slot(0), slot(1), slot(2), sound()]) {
    const kids = li.children.filter((c) => c.tag === "label" || c.tag === "select");
    assert.equal(kids[0].tag, "label");
    assert.equal(kids[1].tag, "select");
    assert.equal(kids[0].htmlFor, kids[1].id);
    const at = li.children.indexOf(kids[0]);
    assert.ok(li.children.indexOf(kids[1]) - at <= 2, "only a space between the label and its control");
  }
});

test("each picker offers only what fits it", () => {
  assert.deepEqual(optionTexts(pickOf(slot(0))), ["Leave as it is", "Long Song by Someone", "New Song by Someone"]);
  assert.deepEqual(optionTexts(pickOf(sound())), ["Leave as it is", "Rectifier -", "Too Big -"].map((t) => t.replace(" -", " by -")).map((t) => t));
});

test("choosing a song lines it up and sends nothing", async () => {
  const sel = pickOf(slot(1));
  sel.value = "Songs/New Song.pjs";
  await sel.fire("change");
  assert.match(textOf(els.staged), /Song slot 2 will hold "New Song" by Someone\./);
  assert.equal(els.sync.disabled, false);
  assert.equal(downloads(), 0);
});

test("a sound that is too big for its place is explained and not lined up", async () => {
  const sel = pickOf(sound());
  sel.value = "Instruments/Too Big.pji";
  await sel.fire("change");
  assert.match(lines(), /Too Big\.pji is \d+\.\d MB; the instrument holds at most 1\.1 MB/);
  assert.equal(sel.value, "");
});

test("a long song cannot go in while the slot it would cover already has a change waiting", async () => {
  const s0 = pickOf(slot(0));
  els.result.children = [];
  s0.value = "Songs/Long Song.pjs";
  await s0.fire("change");
  assert.match(lines(), /long enough to run over song slot 2, which already has a change waiting/);
  assert.equal(s0.value, "", "the picker goes back to what was lined up");
  assert.doesNotMatch(textOf(els.staged), /Long Song/);
});

test("a long song says which slots it will cover", async () => {
  await els.cancel.click();
  const s0 = pickOf(slot(0));
  els.result.children = [];
  s0.value = "Songs/Long Song.pjs";
  await s0.fire("change");
  assert.match(lines(), /long enough to run over song slot 2/);
  assert.match(textOf(els.staged), /It runs over song slot 2/);
  const s1 = pickOf(slot(1));
  s1.value = "Songs/New Song.pjs";
  els.result.children = [];
  await s1.fire("change");
  assert.match(lines(), /waiting for slot 1 is long enough to run over slot 2, so slot 2 cannot also change/);
});

test("cancel forgets everything and sends nothing", async () => {
  await els.cancel.click();
  assert.match(textOf(els.staged), /Nothing is lined up/);
  assert.equal(els.sync.disabled, true);
  assert.equal(pickOf(slot(1)).value, "");
  assert.equal(downloads(), 0);
});

test("a dropped library item does the same as choosing it", async () => {
  slot(2).dragData = "Songs/New Song.pjs";
  await slot(2).fire("drop");
  assert.match(textOf(els.staged), /Song slot 3 will hold "New Song"/);
  await els.cancel.click();
});

test("Sync makes a backup first, writes the changes, verifies them and shows the new contents", async () => {
  const s1 = pickOf(slot(1)), snd = pickOf(sound());
  s1.value = "Songs/New Song.pjs"; await s1.fire("change");
  snd.value = "Instruments/Rectifier.pji"; await snd.fire("change");
  els.result.children = [];
  await els.sync.click();
  const out = lines();
  assert.match(out, /Making a backup of the whole instrument first/);
  assert.match(out, /Backup complete and verified/);
  assert.match(out, /The instrument written and read back identical\./);
  assert.match(out, /Song slot 2 written and read back identical\./);
  assert.match(out, /Done: 2 changes written/);
  assert.equal(unit.state, 0);
  assert.match(textOf(slot(1)), /"New Song" by Someone/);
  assert.match(textOf(sound()), /"Rectifier"/);
  assert.match(textOf(els.staged), /Nothing is lined up/);
  assert.deepEqual(unit.image.subarray(0x170000, 0x3a0000), before.subarray(0x170000, 0x3a0000), "slot 1 untouched");
  assert.deepEqual(unit.image.subarray(0x5d0000), before.subarray(0x5d0000), "slot 3 untouched");
  assert.deepEqual(unit.image.subarray(0, 0x50000), before.subarray(0, 0x50000), "everything below the instrument untouched");
});

test("a second Sync in the same session reuses the backup it keeps up to date", async () => {
  const s2 = pickOf(slot(2));
  s2.value = "Songs/New Song.pjs"; await s2.fire("change");
  els.result.children = [];
  await els.sync.click();
  assert.doesNotMatch(lines(), /Making a backup/);
  assert.match(lines(), /Song slot 3 written and read back identical\./);
  assert.match(textOf(slot(2)), /"New Song"/);
});

test("the extract button saves what the session's backup holds as named files", async () => {
  await els.extract.click();
  assert.match(lines(), /saved "Rectifier" as Rectifier\.pji/);
  assert.ok(globalThis.__pjSimulatedHost.files.has("Extracted/Rectifier.pji"));
});
