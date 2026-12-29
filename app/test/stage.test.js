import test from "node:test";
import assert from "node:assert/strict";
import { Stage } from "../core/stage.js";
import { GUITAR, DRUMS, MIC, layoutForPid } from "../core/layout.js";
import { planWrite } from "../core/writer.js";
import { scanLibrary } from "../core/library.js";
import { createFakeHost } from "../core/fake-host.js";
import { makeFlash, makeSong, makeInstrument } from "./helpers.js";

test("layouts are found by product id; drums and the microphone are not writable yet", () => {
  assert.equal(layoutForPid(0x000b), GUITAR);
  assert.equal(layoutForPid(0x000c), DRUMS);
  assert.equal(layoutForPid(0x000a), MIC);
  assert.equal(layoutForPid(1), null);
  assert.equal(DRUMS.regions.filter((r) => r.kind === "instrument").length, 3, "three drum kits");
  assert.equal(DRUMS.regions[2].start + DRUMS.regions[2].size, 0x170000, "the three kits end where the songs start, as on the guitar");
});

test("staging on a drum kit is refused with a plain reason, and the planner refuses too", async () => {
  const st = new Stage(DRUMS);
  const r = st.put("instrument", 0, { name: "k.pji", bytes: makeInstrument() });
  assert.equal(r.ok, false);
  assert.match(r.message, /not turned on yet/);
  await assert.rejects(planWrite({ layout: DRUMS, kind: "instrument", index: 0, bytes: makeInstrument(), backup: makeFlash() }), /not been confirmed on a real unit/);
});

test("a song file cannot be staged as a sound, and a sound for another instrument is refused", () => {
  const st = new Stage(GUITAR);
  assert.match(st.put("instrument", 0, { name: "a.pjs", bytes: makeSong() }).message, /is a song, so it cannot go in the instrument/);
  assert.match(st.put("song", 0, { name: "a.pji", bytes: makeInstrument() }).message, /is an instrument sound, so it cannot go in song slot 1/);
  assert.equal(st.size, 0);
});

test("the library lists each song once even when it is saved in two folders", async () => {
  const song = makeSong({ title: "Same", artist: "A" });
  const host = createFakeHost({ library: { "Songs/Same.pjs": song, "Extracted/Same - A.pjs": song, "Instruments/I.pji": makeInstrument({ title: "I" }) } });
  const { items } = await scanLibrary(host);
  assert.deepEqual(items.map((i) => i.title), ["I", "Same"]);
});
