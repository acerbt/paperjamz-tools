import test from "node:test";
import assert from "node:assert/strict";
import { Dfu } from "../core/dfu.js";
import { FakeUnit } from "../core/fake-unit.js";
import { createFakeHost } from "../core/fake-host.js";
import { openUnit } from "../core/host-transport.js";
import { sha256Hex } from "../core/backup.js";
import { GUITAR } from "../core/layout.js";
import { inspect, extentOf } from "../core/pjfile.js";
import { planWrite, describePlan, planRestore, executeWrite, DfuWriter, WriteRefused, CONFIRM } from "../core/writer.js";
import { makeSong, makeInstrument, makeFlash } from "./helpers.js";

const nosleep = async () => {};
const GUITAR_ID = { vid: 0x1a88, pid: 0x000b };

async function rig(unitOpts = {}, hostOpts = {}) {
  const image = makeFlash();
  const backup = image.slice();
  const unit = new FakeUnit({ state: 2, image, ...unitOpts });
  const host = createFakeHost({ units: [unit], allowWrite: true, ...hostOpts });
  const t = await openUnit(host, GUITAR_ID);
  return { unit, host, backup, dfu: new DfuWriter(t), t };
}
const slot = (img, i) => { const r = GUITAR.regions[1 + i]; return img.slice(r.start, r.start + r.size); };
const downloads = (u) => u.log.filter((l) => l[0] === 0x21 && l[1] === 1);

// ------------------------------------------------------------------ the file reader
test("inspect reads both section orders and finds the size", () => {
  for (const order of ["streams-first", "events-first"]) {
    const f = makeSong({ title: "Hide", artist: "Me", order });
    const i = inspect(f);
    assert.ok(i.ok, i.problems.join());
    assert.equal(i.title, "Hide"); assert.equal(i.artist, "Me");
    assert.equal(i.streams.length, 1); assert.equal(i.tracks[0].count, 3);
    assert.equal(extentOf(i), f.length);
  }
  const undeclared = makeSong({ declare: false });
  assert.equal(extentOf(inspect(undeclared)), undeclared.length, "without a recorded size the end of the last stream is used");
  assert.equal(extentOf(inspect(makeInstrument())), 20000);
});

test("inspect reports a cut-short or foreign file instead of guessing", () => {
  const f = makeSong();
  assert.match(inspect(f.subarray(0, f.length - 100)).problems.join(), /runs past the end|cut short/);
  assert.match(inspect(new Uint8Array(100).fill(0xff)).problems[0], /Not a song or instrument file/);
  assert.match(inspect(new Uint8Array(5)).problems[0], /shorter/);
});

// ------------------------------------------------------------------ planning
test("a plan refuses what it should", async () => {
  const { backup } = await rig();
  const song = makeSong();
  const refused = async (args, re) => assert.rejects(planWrite({ bytes: song, backup, kind: "song", index: 0, ...args }), (e) => e instanceof WriteRefused && re.test(e.message));
  await refused({ backup: backup.subarray(0, 4096) }, /complete backup/);
  await refused({ backup: null }, /complete backup/);
  await refused({ index: 3 }, /no song 4/);
  await refused({ kind: "instrument" }, /song file; it cannot go in the instrument/);
  await refused({ bytes: makeInstrument() }, /instrument file; it cannot go in song slot 1/);
  await refused({ bytes: song.subarray(0, 100) }, /cannot be written/);
  await refused({ bytes: new Uint8Array(0x240000).fill(1) }, /cannot be written/);
  const bad = new Uint8Array(backup); bad.fill(0xff, 0x3a0000, 0x3a0004);
  await assert.rejects(planWrite({ bytes: song, backup: bad, kind: "song", index: 1 }), /does not hold a PJSG file/);
});

test("a song whose recorded size differs from its length is refused", async () => {
  const { backup } = await rig();
  const song = makeSong();
  const padded = new Uint8Array(song.length + 10); padded.set(song);
  await assert.rejects(planWrite({ bytes: padded, backup, kind: "song", index: 0 }), /records its own size/);
});

test("the plan for a slot's own file changes nothing and describes itself", async () => {
  const { backup } = await rig();
  const own = backup.slice(0x3a0000, 0x3a0000 + extentOf(inspect(backup.subarray(0x3a0000, 0x3a0000 + 0x230000))));
  const p = await planWrite({ bytes: own, backup, kind: "song", index: 1 });
  assert.ok(p.noChange);
  assert.equal(p.blocks, Math.ceil(own.length / 4096));
  assert.equal(p.firstBlock, 0x3a0);
  assert.equal(p.closingBlock, 0x3a0 + p.blocks);
  assert.equal(p.tail.addr, 0x3a0000 + p.blocks * 4096);
  assert.equal(p.replaces.title, "Old Two");
  const text = describePlan(p).join("\n");
  assert.match(text, /replacing "Old Two"/);
  assert.match(text, /change nothing/);
  assert.match(text, new RegExp(await sha256Hex(own)));
});

// ------------------------------------------------------------------ doing it
test("rewriting a slot with its own bytes succeeds, verifies and leaves the flash identical", async () => {
  const { unit, backup, dfu } = await rig();
  const own = backup.slice(0x3a0000, 0x3a0000 + extentOf(inspect(slot(backup, 1))));
  const p = await planWrite({ bytes: own, backup, kind: "song", index: 1 });
  const seen = new Set();
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep, onProgress: (e) => seen.add(e.phase) });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.equal(r.blocksSent, p.blocks + 1, "every block plus the placeholder send");
  assert.deepEqual(r.tail, { checked: true, unchanged: true });
  assert.deepEqual([...seen].sort(), ["check", "verify", "write"]);
  assert.equal(await sha256Hex(unit.image), await sha256Hex(backup), "nothing changed anywhere");
  const sent = downloads(unit);
  assert.equal(sent.length, p.blocks + 2, "every block, the first one twice, plus the closing one");
  assert.equal(sent.at(-1)[4], 0, "the last transfer has no data");
  assert.deepEqual(sent.slice(0, -1).map((l) => l[2]),
    [0x3a0, ...Array.from({ length: p.blocks - 1 }, (_, i) => 0x3a1 + i), 0x3a0],
    "placeholder in the first block, the rest in order, the real first block last");
  assert.equal(r.committed, true);
  assert.equal(unit.state, 2, "the unit is back in dfuIDLE");
});

test("a different, shorter song replaces the slot's start and leaves everything else alone", async () => {
  const { unit, backup, dfu } = await rig();
  const song = makeSong({ title: "Brand New", artist: "Me", audioBytes: 5000 });
  const p = await planWrite({ bytes: song, backup, kind: "song", index: 0 });
  assert.equal(p.noChange, false);
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(r.tail, { checked: true, unchanged: true });
  const now = unit.image, end = p.addr + p.blocks * 4096;
  assert.deepEqual(now.subarray(p.addr, p.addr + song.length), song);
  assert.ok(now.subarray(p.addr + song.length, end).every((b) => b === 0xff), "padding is 0xFF");
  assert.deepEqual(now.subarray(end, p.addr + 0x230000), backup.subarray(end, p.addr + 0x230000), "old data beyond the file stays");
  assert.deepEqual(now.subarray(0, p.addr), backup.subarray(0, p.addr));
  assert.deepEqual(now.subarray(p.addr + 0x230000), backup.subarray(p.addr + 0x230000));
  assert.equal(inspect(slot(now, 0)).title, "Brand New");
});

test("an instrument goes into the instrument region", async () => {
  const { unit, backup, dfu } = await rig();
  const ins = makeInstrument({ title: "New Instrument", size: 30000 });
  const p = await planWrite({ bytes: ins, backup, kind: "instrument", index: 0 });
  assert.equal(p.firstBlock, 0x50);
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(unit.image.subarray(0x50000, 0x50000 + 30000), ins);
  assert.ok(downloads(unit).every((l) => l[2] >= 0x50 && l[2] <= 0x800));
});

test("nothing is sent without the exact phrase, a writer connection, a matching backup or DFU mode", async () => {
  const { unit, backup, dfu, t } = await rig();
  const p = await planWrite({ bytes: makeSong(), backup, kind: "song", index: 2 });
  await assert.rejects(executeWrite(dfu, p, backup, { confirm: "write my unit", sleep: nosleep }), /confirmation phrase/);
  await assert.rejects(executeWrite(dfu, p, backup, { sleep: nosleep }), /confirmation phrase/);
  await assert.rejects(executeWrite(new Dfu(t), p, backup, { confirm: CONFIRM, sleep: nosleep }), /read-only/);
  await assert.rejects(executeWrite(dfu, p, backup.subarray(0, 100), { confirm: CONFIRM, sleep: nosleep }), /backup/);
  unit.image[0x5d0000 + 0x2000] ^= 0x04;     // the unit changed since the backup
  await assert.rejects(executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep }), /no longer matches the backup \(first difference at 0x5d2000\)/);
  assert.equal(downloads(unit).length, 0, "no DNLOAD went out in any of those cases");

  const app = new FakeUnit({ state: 0, image: makeFlash() });
  const h2 = createFakeHost({ units: [app], allowWrite: true });
  const w2 = new DfuWriter(await openUnit(h2, GUITAR_ID));
  await assert.rejects(executeWrite(w2, p, backup, { confirm: CONFIRM, sleep: nosleep }), /not in firmware-update mode/);
});

test("a block the unit rejects stops the write and the slot can be restored from the backup", async () => {
  const { unit, backup, dfu } = await rig({ failBlock: 0x171 });
  const p = await planWrite({ bytes: makeSong({ title: "Half", audioBytes: 30000 }), backup, kind: "song", index: 0 });
  assert.ok(p.blocks > 3);
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep });
  assert.equal(r.ok, false);
  assert.equal(r.stage, "write");
  assert.equal(r.blocksSent, 1, "the placeholder was accepted, the second block was not");
  assert.equal(r.committed, false);
  const now = inspect(unit.image.subarray(0x170000, 0x170000 + 0x230000));
  assert.equal(now.title, "Interrupted write", "the slot holds the placeholder, not a new header over an old body");
  assert.ok(now.ok);
  assert.match(r.reason, /DFU status is not ok/);
  assert.equal(unit.state, 2, "the unit was brought back to dfuIDLE");
  assert.notDeepEqual(unit.image, backup);

  unit.failBlock = null;
  const restore = await planRestore(p, backup);
  const r2 = await executeWrite(dfu, restore, backup, { confirm: CONFIRM, expectUnchanged: false, sleep: nosleep });
  assert.equal(r2.ok, true, JSON.stringify(r2));
  assert.equal(await sha256Hex(unit.image), await sha256Hex(backup), "the backup brought everything back");
});

test("a block stored wrong is caught by the read-back", async () => {
  const { backup, dfu } = await rig({ corruptBlock: 0x3a1 });
  const p = await planWrite({ bytes: makeSong({ audioBytes: 30000 }), backup, kind: "song", index: 1 });
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep });
  assert.equal(r.ok, false);
  assert.equal(r.stage, "verify");
  assert.match(r.reason, /differs from what was sent, first at 0x3a1007/);
});

test("a busy unit is waited for, and a unit that stays in manifest-sync is aborted back to idle", async () => {
  const { unit, backup, dfu } = await rig({ busyPolls: 3, manifest: "stuck" });
  const p = await planWrite({ bytes: makeSong({ audioBytes: 9000 }), backup, kind: "song", index: 1 });
  const waits = [];
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: async (ms) => { waits.push(ms); } });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(waits.slice(0, 3), [10, 10, 10]);
  assert.equal(unit.state, 2);
});

test("a larger erase unit shows up in the tail check instead of going unnoticed", async () => {
  const { backup, dfu } = await rig({ eraseSize: 0x10000 });
  const p = await planWrite({ bytes: makeSong({ audioBytes: 9000 }), backup, kind: "song", index: 1 });
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep });
  assert.equal(r.ok, true);
  assert.deepEqual(r.tail, { checked: true, unchanged: false });
});

// ------------------------------------------------------------------ the host's own limits
test("the host refuses downloads unless started with write access", async () => {
  const unit = new FakeUnit({ state: 2, image: makeFlash() });
  const h = createFakeHost({ units: [unit] });
  assert.equal((await h.call("host.info")).writeEnabled, false);
  const t = await openUnit(h, GUITAR_ID);
  await assert.rejects(t.download(0x171, new Uint8Array(4096)), /without write access/);
  assert.equal(downloads(unit).length, 0);
});

test("even with write access the host keeps boot, firmware and the information block out of reach", async () => {
  const unit = new FakeUnit({ state: 2, image: makeFlash() });
  const h = createFakeHost({ units: [unit], allowWrite: true });
  assert.equal((await h.call("host.info")).writeEnabled, true);
  const t = await openUnit(h, GUITAR_ID);
  for (const b of [0, 8, 0xc, 0x10, 0x20, 0x30, 0x40, 0x4f]) {
    await assert.rejects(t.download(b, new Uint8Array(4096)), /outside the part of the flash that may be written/, `block ${b}`);
  }
  await assert.rejects(t.download(0x800, new Uint8Array(16)), /outside/, "data past the end of the flash");
  await assert.rejects(t.download(0x171, new Uint8Array(4097)), /more than 4096/);
  const drums = await openUnit(createFakeHost({ units: [new FakeUnit({ state: 2 })], allowWrite: true }), { vid: 0x1a88, pid: 0x000c });
  await assert.rejects(drums.download(0x171, new Uint8Array(16)), /only enabled for the guitar/);
  assert.equal(downloads(unit).length, 0);
  await t.download(0x50, new Uint8Array(16));            // the first writable block
  await t.download(0x800, new Uint8Array(0)).catch(() => {}); // the closing block of a write that ends at the flash end
});

test("the page-side Dfu still cannot send DNLOAD", async () => {
  const { t } = await rig();
  await assert.rejects(new Dfu(t).out(1), /refusing to send/);
});

// ------------------------------------------------------------------ songs that run past their slot
test("a long song may run on into the next slots and says which songs it covers", async () => {
  const { unit, backup, dfu } = await rig();
  const long = makeSong({ title: "Twelve Minutes", audioBytes: 0x300000 });   // reaches into slot 2, not slot 3
  const p = await planWrite({ bytes: long, backup, kind: "song", index: 0 });
  assert.deepEqual(p.covers, [0, 1]);
  assert.equal(p.alsoReplaces.length, 1);
  assert.equal(p.alsoReplaces[0].title, "Old Two");
  const text = describePlan(p).join("\n");
  assert.match(text, /run on into song slot 2, so it also overwrites "Old Two"/);
  assert.match(text, /plays this song again from its start/);
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep });
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.deepEqual(unit.image.subarray(0x170000, 0x170000 + long.length), long);
  assert.deepEqual(unit.image.subarray(0x5d0000), backup.subarray(0x5d0000), "slot 3 was not reached");
});

test("a song cannot be written past the end of the flash", async () => {
  const { backup } = await rig();
  const toBig = makeSong({ audioBytes: 0x240000 });                      // from slot 3 that is past 0x800000
  await assert.rejects(planWrite({ bytes: toBig, backup, kind: "song", index: 2 }), /only \d+ bytes remain before the end of the flash/);
  const ok = await planWrite({ bytes: makeSong({ audioBytes: 0x200000 }), backup, kind: "song", index: 2 });
  assert.deepEqual(ok.covers, [2]);
});

test("writing into a slot that an earlier song runs into is refused, so no song is cut in half", async () => {
  const image = makeFlash();
  const long = makeSong({ title: "Marathon", audioBytes: 0x470000 });     // slot 1 start + this reaches past slot 3's start
  image.set(long, 0x170000);                                              // slots 2 and 3 now hold its middle
  const backup = image.slice();
  await assert.rejects(planWrite({ bytes: makeSong(), backup, kind: "song", index: 1 }),
    /Song slot 1 holds "Marathon" that runs on into song slot 2\. Writing here would cut it in half\. Rewrite song slot 1 instead/);
  await assert.rejects(planWrite({ bytes: makeSong(), backup, kind: "song", index: 2 }), /Song slot 1 holds "Marathon" that runs on into song slot 3/);
  const again = await planWrite({ bytes: makeSong(), backup, kind: "song", index: 0 });
  assert.deepEqual(again.covers, [0]);
  assert.equal(again.replaces.title, "Marathon");
  assert.deepEqual(again.alsoReplaces, [], "the new, short song covers only its own slot");
});

// ------------------------------------------------------------------ the placeholder
test("the placeholder is a valid, silent, clearly named song that fits in the first block", async () => {
  const { makePlaceholder, makePlaceholderSong, PLACEHOLDER_TITLE } = await import("../core/placeholder.js");
  const song = makePlaceholderSong();
  const i = inspect(song);
  assert.ok(i.ok, i.problems.join());
  assert.equal(i.title, PLACEHOLDER_TITLE);
  assert.equal(i.declaredSize, song.length, "records its own size correctly");
  assert.equal(i.streams.length, 1);
  assert.equal(i.tracks.length, 1);
  assert.ok(i.streams[0].end <= song.length);
  const block = makePlaceholder("song");
  assert.equal(block.length, 4096);
  assert.deepEqual(block.subarray(0, song.length), song);
  assert.ok(block.subarray(song.length).every((b) => b === 0xff));
  assert.ok(makePlaceholder("instrument").every((b) => b === 0xff), "an instrument slot is left blank until the commit");
});

test("an interrupted write leaves the placeholder in the slot and the rest of the flash alone", async () => {
  const { unit, backup, dfu } = await rig({ failBlock: 0x3a2 });
  const p = await planWrite({ bytes: makeSong({ title: "Never Finished", audioBytes: 30000 }), backup, kind: "song", index: 1 });
  const r = await executeWrite(dfu, p, backup, { confirm: CONFIRM, sleep: nosleep });
  assert.equal(r.ok, false);
  assert.equal(r.committed, false);
  assert.equal(inspect(unit.image.subarray(0x3a0000, 0x3a0000 + 0x230000)).title, "Interrupted write");
  assert.deepEqual(unit.image.subarray(0x5d0000), backup.subarray(0x5d0000));
  assert.deepEqual(unit.image.subarray(0, 0x3a0000), backup.subarray(0, 0x3a0000));
});
