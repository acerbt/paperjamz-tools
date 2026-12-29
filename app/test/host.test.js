import test from "node:test";
import assert from "node:assert/strict";
import { createFakeHost } from "../core/fake-host.js";
import { listUnits, openUnit } from "../core/host-transport.js";
import { Dfu, changeMode, readBytes, INFO_ADDR, DNLOAD } from "../core/dfu.js";
import { parseInfo } from "../core/info.js";
import { FakeUnit } from "../core/fake-unit.js";

const noSleep = async () => {};

test("a unit is found and read end to end through the host contract", async () => {
  const unit = new FakeUnit({ state: 0 });
  const host = createFakeHost({ units: [unit] });
  const found = await listUnits(host);
  assert.equal(found.length, 1);
  const open = () => openUnit(host, found[0]);
  const dfu = await changeMode(open, 2, { sleep: noSleep });
  const info = parseInfo(await readBytes(dfu, INFO_ADDR, 0x1000));
  assert.ok(info.tagOk && info.crcOk);
  await dfu.close();
  await changeMode(open, 0, { sleep: noSleep });
  assert.equal(unit.state, 0);
});

test("the host refuses a download and oversize or unknown calls", async () => {
  const host = createFakeHost();
  const t = await openUnit(host, { vid: 0x1a88, pid: 0x000b });
  await assert.rejects(t.controlOut(DNLOAD, 0), /not allowed/);
  await assert.rejects(t.controlIn(2, 0, 8192), /above 4096/);
  await assert.rejects(host.call("fs.delete", {}), /unknown host call/);
});

test("handles are released", async () => {
  const unit = new FakeUnit({ state: 2 });
  const host = createFakeHost({ units: [unit] });
  const t = await openUnit(host, { vid: 0x1a88, pid: 0x000b });
  assert.equal(unit.openCount, 1);
  await t.close();
  assert.equal(unit.openCount, 0);
  await assert.rejects(t.controlIn(5, 0, 1), /no such handle/);
});
