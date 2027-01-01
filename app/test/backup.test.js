import test from "node:test";
import assert from "node:assert/strict";
import { Dfu } from "../core/dfu.js";
import { FakeUnit } from "../core/fake-unit.js";
import { createFakeHost } from "../core/fake-host.js";
import { backupFlash, readRange, sha256Hex, FLASH_GUESS } from "../core/backup.js";
import { saveFile, saveText } from "../core/files.js";

const dfuFor = async (u) => new Dfu(await u.open());

test("a full backup reads twice and matches the unit", async () => {
  const u = new FakeUnit({ state: 2 });
  const r = await backupFlash(await dfuFor(u), { passes: 2 });
  assert.ok(r.ok);
  assert.equal(r.size, FLASH_GUESS);
  assert.equal(r.sha256, await sha256Hex(u.image));
  assert.deepEqual(r.data, u.image);
});

test("a read that fails part-way is reported as incomplete with what was read", async () => {
  const u = new FakeUnit({ state: 2, badBlock: 0x300 });
  const r = await backupFlash(await dfuFor(u));
  assert.equal(r.ok, false);
  assert.match(r.reason, /stopped at 0x300000.*status 5/);
  assert.equal(r.size, 0x300000);
});

test("two reads that disagree are not a backup", async () => {
  const u = new FakeUnit({ state: 2 });
  const r = await backupFlash(await dfuFor(u), {
    onProgress: ({ pass, done, total }) => { if (pass === 1 && done === total) u.image[0x5000] ^= 1; },
  });
  assert.equal(r.ok, false);
  assert.match(r.reason, /disagree, first at 0x5000/);
});

test("readRange reports progress and returns data", async () => {
  const u = new FakeUnit({ state: 2 });
  const seen = [];
  const r = await readRange(await dfuFor(u), 0x1000, 0x4000, (n, t) => seen.push([n, t]));
  assert.ok(r.complete);
  assert.deepEqual(seen, [[1, 3], [2, 3], [3, 3]]);
  assert.deepEqual(r.data, u.image.subarray(0x1000, 0x4000));
});

test("files are saved in chunks, only in the folders the page may add to, and never overwritten", async () => {
  const host = createFakeHost();
  const big = new Uint8Array(600 * 1024).map((_, i) => i & 255);
  await saveFile(host, "Backups/a.bin", big);
  assert.deepEqual(host.files.get("Backups/a.bin"), big);
  await saveText(host, "Backups/a.txt", "hello");
  assert.equal(new TextDecoder().decode(host.files.get("Backups/a.txt")), "hello");
  await assert.rejects(saveFile(host, "Backups/a.bin", big), /never overwritten/);
  await saveFile(host, "Songs/new.pjs", Uint8Array.of(1, 2, 3));                 // songs you make may be added ...
  await assert.rejects(saveFile(host, "Songs/new.pjs", Uint8Array.of(9)), /never overwritten/);   // ... never replaced
  for (const bad of ["../x.bin", "Backups/../x", "Instruments/a.pji", "Firmware/a.pjf", "Backups/sub/a.bin", "Songs/sub/a.pjs", "C:/x"]) {
    await assert.rejects(saveFile(host, bad, new Uint8Array(1)), /not allowed/, bad);
  }
});
