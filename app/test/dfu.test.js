import test from "node:test";
import assert from "node:assert/strict";
import { crc32 } from "../core/crc32.js";
import { Dfu, changeMode, leaveDfu, readBytes, readBlocks, DfuError, DETACH, CLRSTATUS, ABORT, DNLOAD, GETSTATE, GETSTATUS, UPLOAD, INFO_ADDR } from "../core/dfu.js";
import { parseInfo, describeInfo, crcOk, regions, chunkCrcs, summarizeExtent } from "../core/info.js";
import { FakeUnit } from "../core/fake-unit.js";

const noSleep = async () => {};
const open = (u) => () => u.open();

test("crc32 matches the standard check value", () => {
  assert.equal(crc32(new TextEncoder().encode("123456789")), 0xcbf43926);
  assert.equal(crc32(new Uint8Array(0)), 0);
});

test("request bytes match the original app", async () => {
  const u = new FakeUnit({ state: 2 });
  const d = new Dfu(await u.open());
  assert.equal(await d.getState(), 2);
  await d.getStatus();
  await d.upload(0x40);
  assert.deepEqual(u.log, [[0xa1, GETSTATE, 0, 0, 1], [0xa1, GETSTATUS, 0, 0, 6], [0xa1, UPLOAD, 0x40, 0, 4096]]);
});

test("there is no way to send a download", async () => {
  const d = new Dfu(await new FakeUnit({ state: 2 }).open());
  await assert.rejects(d.out(DNLOAD), /refusing to send DFU request 1/);
  await assert.rejects(d.out(99), DfuError);
});

test("enter dfu and come back", async () => {
  const u = new FakeUnit({ state: 0 });
  const d = await changeMode(open(u), 2, { sleep: noSleep });
  assert.equal(u.state, 2);
  assert.equal(await d.getState(), 2);
  assert.ok(u.log.some((e) => e[0] === 0x21 && e[1] === DETACH));
  await d.close();
  await leaveDfu(open(u), { sleep: noSleep });
  assert.equal(u.state, 0);
  assert.equal(u.openCount, 0, "no connection is left open: WinUSB would refuse the next one");
});

test("a connection that is never closed locks the unit, and the error says so at once", async () => {
  const u = new FakeUnit({ state: 0 });
  await changeMode(open(u), 2, { sleep: noSleep });            // never closed
  let waited = 0;
  await assert.rejects(changeMode(open(u), 0, { sleep: async () => { waited++; } }), /in use by another program/);
  assert.equal(waited, 0, "it does not sit through the five second wait");
});

test("several modes in a row, as the page does them, leave nothing open", async () => {
  const u = new FakeUnit({ state: 0 });
  for (let i = 0; i < 3; i++) {
    const d = await changeMode(open(u), 2, { sleep: noSleep });
    await d.close();
    await leaveDfu(open(u), { sleep: noSleep });
    assert.equal(u.openCount, 0);
  }
});

test("error and transfer states are cleared like the app does", async () => {
  const a = new FakeUnit({ state: 10 });
  await changeMode(open(a), 2, { sleep: noSleep });
  assert.ok(a.log.some((e) => e[1] === CLRSTATUS));
  const b = new FakeUnit({ state: 9 });
  await changeMode(open(b), 2, { sleep: noSleep });
  assert.ok(b.log.some((e) => e[1] === ABORT));
});

test("waits while the unit is missing after the reset", async () => {
  const u = new FakeUnit({ state: 0, missingOpens: 0 });
  let calls = 0;
  const flaky = async () => { calls++; if (calls === 2 || calls === 3) u.missingOpens = 1; return u.open(); };
  await changeMode(flaky, 2, { sleep: noSleep });
  assert.equal(u.state, 2);
});

test("times out with the app's message", async () => {
  const u = new FakeUnit({ state: 0, missingOpens: 1000 });
  await assert.rejects(changeMode(open(u), 2, { sleep: noSleep }), /Timeout waiting for device to get to dfuIDLE/);
});

test("reads whole blocks and arbitrary byte ranges", async () => {
  const u = new FakeUnit({ state: 2 });
  const d = new Dfu(await u.open());
  const blk = await readBytes(d, 0x1000, 0x1000);
  assert.equal(blk[0], 0); assert.equal(blk[255], 255); assert.equal(blk[256], 0);
  const part = await readBytes(d, 0x1ff8, 16);
  assert.equal(part.length, 16);
  assert.deepEqual([...part.slice(0, 8)], [0xf8, 0xf9, 0xfa, 0xfb, 0xfc, 0xfd, 0xfe, 0xff]);
  assert.deepEqual([...part.slice(8)], [0, 0, 0, 0, 0, 0, 0, 0]);
  assert.equal((await readBytes(d, 0, 0)).length, 0);
});

test("a non-zero status stops a read", async () => {
  const u = new FakeUnit({ state: 2, badBlock: 2 });
  const d = new Dfu(await u.open());
  await assert.rejects(readBytes(d, 0x1000, 0x3000), /status is not ok.*block 2.*status 5/);
});

test("progress is reported per block", async () => {
  const d = new Dfu(await new FakeUnit({ state: 2 }).open());
  const seen = [];
  for await (const [b] of readBlocks(d, 0, 3, (b, i, n) => seen.push([b, i, n]))) void b;
  assert.deepEqual(seen, [[0, 1, 3], [1, 2, 3], [2, 3, 3]]);
});

test("info block parses and describes", async () => {
  const d = new Dfu(await new FakeUnit({ state: 2 }).open());
  const info = parseInfo(await readBytes(d, INFO_ADDR, 0x1000));
  assert.ok(info.tagOk && info.crcOk && !info.erased);
  assert.equal(info.u16A, 1); assert.equal(info.u16B, 0);
  assert.ok(info.strings.includes("Paper Jamz Pro Guitar") && info.strings.includes("1.02"));
  assert.ok(describeInfo(info).some((l) => l.includes("PJPU as expected")));
  const blank = parseInfo(new Uint8Array(0x1000).fill(0xff));
  assert.ok(blank.erased && !blank.tagOk && !blank.crcOk);
  const blankText = describeInfo(blank);
  assert.equal(blankText.length, 2);
  assert.match(blankText[0], /information block at 0x40000 is blank/);
  assert.ok(!blankText.join(" ").includes("\u00ff"), "no raw byte characters are shown");
  const odd = new Uint8Array(0x1000); odd.set([1, 2, 3, 4]);
  assert.match(describeInfo(parseInfo(odd))[0], /^tag 01 02 03 04 \(NOT PJPU\)/);
  assert.equal(crcOk(new Uint8Array(4)), false);
});

test("regions, chunk checks and extent", () => {
  const blocks = new Map([[0, new Uint8Array(0x1000).fill(0xff)], [1, new Uint8Array(0x1000)], [2, new Uint8Array(0x1000)], [5, Uint8Array.of(1)]]);
  assert.deepEqual(regions(blocks), [[1, 2], [5, 5]]);
  assert.equal(summarizeExtent(blocks), 5);
  assert.equal(summarizeExtent(new Map()), null);
  const blob = new Uint8Array(0x30000).fill(0xff);
  const bank = new Uint8Array(0x10000).fill(7);
  new DataView(bank.buffer).setUint32(0xfffc, crc32(bank, 0, 0xfffc), true);
  blob.set(bank, 0x10000);
  blob.fill(3, 0x20000, 0x20010);
  assert.deepEqual(chunkCrcs(blob), [{ address: 0x10000, crcOk: true }, { address: 0x20000, crcOk: false }]);
});
