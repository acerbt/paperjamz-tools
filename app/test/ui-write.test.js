import test from "node:test";
import assert from "node:assert/strict";
import { FakeUnit } from "../core/fake-unit.js";
import { createFakeHost } from "../core/fake-host.js";
import { makeFlash, makeSong } from "./helpers.js";

function el() {
  const listeners = {};
  return {
    children: [], disabled: false, textContent: "", value: "", files: [],
    addEventListener(t, f) { (listeners[t] ??= []).push(f); },
    fire(t) { return Promise.all((listeners[t] ?? []).map((f) => f())); },
    click() { return this.fire("click"); },
    replaceChildren() { this.children = []; },
    append(c) { this.children.push(c); },
  };
}
const ids = ["find", "check", "info", "backup", "where", "result", "write-status", "file", "target", "bkfile", "plan", "phrase", "write", "restore", "exfile", "extract"];
const els = Object.fromEntries(ids.map((i) => [i, el()]));
globalThis.document = { getElementById: (i) => els[i], createElement: () => ({ textContent: "" }) };
const unit = new FakeUnit({ state: 0, image: makeFlash() });
const before = unit.image.slice();
globalThis.__pjSimulatedHost = createFakeHost({ units: [unit], allowWrite: true });
const lines = () => els.result.children.map((c) => c.textContent).join("\n");
const fileOf = (bytes) => ({ arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length) });
const downloads = () => unit.log.filter((l) => l[0] === 0x21 && l[1] === 1).length;

await import("../ui/app.js");

test("the page says whether writing is on", () => {
  assert.match(els["write-status"].textContent, /Writing is turned on/);
  assert.equal(els.write.disabled === false || els.write.disabled === true, true);
});

test("planning without a backup asks for one and sends nothing", async () => {
  els.file.files = [fileOf(makeSong({ title: "New" }))];
  els.target.value = "song:1";
  await els.plan.click();
  assert.match(lines(), /needs a complete backup first/);
  assert.equal(downloads(), 0);
});

test("backup, plan, type the phrase, write, and the result is verified", async () => {
  await els.backup.click();
  assert.match(lines(), /Backup complete and verified/);

  await els.plan.click();
  const planned = lines();
  assert.match(planned, /Put "New" by .* into song slot 2, replacing "Old Two"/);
  assert.match(planned, /Nothing has been sent\. To go ahead, type WRITE MY UNIT/);
  assert.equal(els.write.disabled, true, "the button waits for the phrase");

  els.phrase.value = "write my unit";
  await els.phrase.fire("input");
  assert.equal(els.write.disabled, true, "a wrong phrase does not enable it");
  els.phrase.value = "WRITE MY UNIT";
  await els.phrase.fire("input");
  assert.equal(els.write.disabled, false);

  await els.write.click();
  const out = lines();
  assert.match(out, /Writing: 100 percent\./);
  assert.match(out, /Reading back: 100 percent\./);
  assert.match(out, /Written and verified: \d+ blocks read back identical/);
  assert.match(out, /unchanged, so the unit erased only the blocks it was given/);
  assert.equal(els.phrase.value, "", "the phrase is cleared after every attempt");
  assert.equal(unit.state, 0, "the unit is back in normal mode");
  assert.ok(downloads() > 0);
  assert.notDeepEqual(unit.image.subarray(0x3a0000, 0x3a0000 + 4096), before.subarray(0x3a0000, 0x3a0000 + 4096));
  assert.deepEqual(unit.image.subarray(0, 0x3a0000), before.subarray(0, 0x3a0000));
});

test("a file for the wrong kind of slot is explained, not written", async () => {
  els.target.value = "instrument:0";
  const n = downloads();
  await els.plan.click();
  assert.match(lines(), /Not possible: This is a song file; it cannot go in the instrument/);
  assert.equal(els.write.disabled, true);
  assert.equal(downloads(), n);
});

test("the songs and instrument in the session's backup are saved as files in the Extracted folder", async () => {
  await els.extract.click();
  const out = lines();
  assert.match(out, /The instrument: saved "Old Instrument" as Old Instrument\.pji/);
  assert.match(out, /Song slot 2: saved "Old Two" by Test Artist as Old Two - Test Artist\.pjs/);
  assert.match(out, /4 files saved in the Extracted folder/);
  const files = globalThis.__pjSimulatedHost.files;
  assert.ok(files.has("Extracted/Old Instrument.pji"));
  await els.extract.click();
  assert.match(lines(), /already in the Extracted folder, so it was left alone/);
});
