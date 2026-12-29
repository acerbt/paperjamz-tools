import test from "node:test";
import assert from "node:assert/strict";
import { listContents, safeName } from "../core/extract.js";
import { inspect } from "../core/pjfile.js";
import { makeFlash, makeSong, makeInstrument } from "./helpers.js";

test("names come from the titles inside, folded to safe characters", () => {
  assert.equal(safeName("Café: Ünder/Over?", "x"), "Cafe UnderOver");
  assert.equal(safeName("...", "song 1"), "song 1");
  assert.equal(safeName("A   B", "x"), "A B");
});

test("every song and the instrument come out as their own files, byte for byte", () => {
  const image = makeFlash();
  const items = listContents(image);
  assert.deepEqual(items.map((i) => i.label), ["the instrument", "song slot 1", "song slot 2", "song slot 3"]);
  assert.ok(items.every((i) => !i.skipped), JSON.stringify(items.map((i) => i.skipped)));
  assert.equal(items[0].name, "Old Instrument.pji");
  assert.equal(items[2].name, "Old Two - Test Artist.pjs");
  assert.deepEqual(items[2].bytes, makeSong({ title: "Old Two", audioBytes: 9000 }));
  for (const it of items) assert.ok(inspect(it.bytes).ok);
  assert.ok(items[1].note, "a song without a recorded size says how its length was found");
  assert.equal(items[1].bytes.length % 4, 0);
});

test("a song that runs into later slots is one file and the covered slots are not listed as songs", () => {
  const image = makeFlash();
  const long = makeSong({ title: "Marathon", audioBytes: 0x300000 });
  image.set(long, 0x170000);
  const items = listContents(image);
  assert.deepEqual(items[1].bytes, long);
  assert.match(items[2].skipped, /covered by a long song that starts in song slot 1/);
  assert.equal(items[3].skipped, undefined, "slot 3 is beyond it and still holds its own song");
});

test("an empty slot is skipped with a plain reason and equal titles get different names", () => {
  const image = makeFlash({ songs: [makeSong({ title: "Same" }), makeSong({ title: "Same" }), makeSong({ title: "Same" })] });
  image.fill(0xff, 0x5d0000, 0x5d0000 + 0x1000);
  const items = listContents(image);
  assert.deepEqual(items.filter((i) => i.name).map((i) => i.name), ["Old Instrument.pji", "Same - Test Artist.pjs", "Same - Test Artist-2.pjs"]);
  assert.match(items[3].skipped, /no song or instrument file/);
  assert.throws(() => listContents(image.subarray(0, 100)), /complete backup/);
});
