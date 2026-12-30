import test from "node:test";
import assert from "node:assert/strict";
import { FakeUnit, makeImage } from "../core/fake-unit.js";
import { createFakeHost } from "../core/fake-host.js";
import { crc32 } from "../core/crc32.js";
import { parsePjf, SECTION_SIZE } from "../core/pjf.js";
import { planFirmware, describeFirmwarePlan, runFirmware, runFirmwareRestore, DRUM_PID } from "../core/firmware.js";
import { WriteRefused } from "../core/writer.js";

const nosleep = async () => {};
const le = (...w) => { const b = new Uint8Array(4 * w.length); const v = new DataView(b.buffer); w.forEach((x, i) => v.setUint32(4 * i, x >>> 0, true)); return b; };
const cat = (...p) => { const o = new Uint8Array(p.reduce((n, x) => n + x.length, 0)); let a = 0; for (const x of p) { o.set(x, a); a += x.length; } return o; };
const str = (s) => Uint8Array.from([...s].map((c) => c.charCodeAt(0)));
const val = (b) => cat(le(b.length), b);

// A synthetic firmware bank: a counter pattern with a valid CRC-32 trailer. Not WowWee data.
function bank(seed) {
  const b = Uint8Array.from({ length: SECTION_SIZE }, (_, i) => ((i * 31 + seed * 7) ^ (i >> 8)) & 0xff);
  new DataView(b.buffer).setUint32(SECTION_SIZE - 4, crc32(b, 0, SECTION_SIZE - 4), true);
  return b;
}
function makePjf({ banks = [4, 5], code = "000C", payloads, starts, version = "1.00" } = {}) {
  const pay = payloads ?? banks.map((b) => bank(b));
  const blocks = banks.map((b, i) => {
    const vals = [le(SECTION_SIZE), le(0x2144df1c), le(b), str(code), str(version), str("20110410_045136z"), le(starts?.[i] ?? (b - 2) * 0x10000)];
    const head = 4 + 8 * 7;
    let at = 0;
    const pairs = [], bytes = [];
    vals.forEach((v, k) => { pairs.push(le(k, 0)); bytes.push(val(v)); });
    return { head, pairs, bytes };
  });
  const tableEnd = 0x10 + 8 * banks.length;
  let pos = tableEnd; const offs = [];
  for (const b of blocks) { offs.push(pos); pos += b.head + b.bytes.reduce((n, x) => n + x.length, 0); }
  const headerLen = pos;
  const parts = [str("PJFF"), le(1, banks.length, headerLen)];
  banks.forEach((_, i) => parts.push(le(offs[i], (i << 16) | headerLen)));
  blocks.forEach((b, i) => {
    let vo = offs[i] + b.head;
    const fixed = b.bytes.map((v, k) => { const p = le(k, vo); vo += v.length; return p; });
    parts.push(le(7), ...fixed, ...b.bytes);
  });
  return cat(...parts, ...pay);
}

function drumImage() {
  const img = makeImage();
  let x = 0x1234567;
  for (let a = 0x8000; a < 0x40000; a++) { x ^= x << 13; x >>>= 0; x ^= x >>> 17; x ^= x << 5; x >>>= 0; img[a] = x & 0xff; }
  return img;
}
async function rig(unitOpts = {}, hostOpts = {}) {
  const image = drumImage(), backup = image.slice();
  const unit = new FakeUnit({ state: 0, image, ...unitOpts });
  const host = createFakeHost({ units: [unit], pid: 0x000c, allowFirmware: true, ...hostOpts });
  return { unit, host, backup, id: { vid: 0x1a88, pid: 0x000c } };
}
const downloads = (u) => u.log.filter((l) => l[0] === 0x21 && l[1] === 1).map((l) => [l[2], l[4]]);
const bankOf = (img, n) => img.slice((n - 2) * 0x10000, (n - 1) * 0x10000);

test("the reader finds banks, device code, version and CRCs, and reports damage", () => {
  const f = parsePjf(makePjf());
  assert.ok(f.ok);
  assert.deepEqual(f.sections.map((s) => [s.bank, s.deviceCode, s.version, s.start, s.crcOk]), [[4, "C", "1.00", 0x20000, true], [5, "C", "1.00", 0x30000, true]]);
  assert.match(parsePjf(makePjf().subarray(0, 5000)).problems[0], /cut short|plausible/);
  assert.match(parsePjf(new Uint8Array(100)).problems[0], /Not a Paper Jamz firmware file/);
  const damaged = makePjf(); damaged[damaged.length - 100] ^= 1;
  assert.equal(parsePjf(damaged).sections[1].crcOk, false);
});

test("a firmware plan refuses what it should and touches nothing", async () => {
  const backup = drumImage();
  const ok = { pjfBytes: makePjf(), pid: DRUM_PID, backup };
  const plans = await planFirmware(ok);
  assert.deepEqual(plans.map((p) => [p.bank, p.addr, p.blocks, p.noChange]), [[4, 0x20000, 16, false], [5, 0x30000, 16, false]]);
  assert.match(describeFirmwarePlan(plans).join(" "), /Bank 4 is written and read back before bank 5/);
  const refuses = async (over, re) => assert.rejects(() => planFirmware({ ...ok, ...over }), (e) => e instanceof WriteRefused && re.test(e.message));
  await refuses({ pid: 0x000b }, /only available for the drums/);
  await refuses({ backup: backup.subarray(0, 1000) }, /complete backup/);
  await refuses({ pjfBytes: makePjf({ code: "000B" }) }, /different instrument/);
  await refuses({ pjfBytes: makePjf({ banks: [3, 4, 5] }) }, /bank 3/);
  await refuses({ pjfBytes: makePjf({ starts: [0x10000, 0x30000] }) }, /starts at/);
  const bad = makePjf(); bad[bad.length - 50] ^= 1;
  await refuses({ pjfBytes: bad }, /own CRC-32/);
  await refuses({ pjfBytes: makePjf().subarray(0, 9000) }, /./);
  const same = backup.slice(); same.set(bank(4), 0x20000); same.set(bank(5), 0x30000);
  assert.ok((await planFirmware({ ...ok, backup: same })).every((p) => p.noChange));
});

test("it rewrites banks 4 and 5, bank 4 first, and nothing else", async () => {
  const { unit, host, backup, id } = await rig();
  const res = await runFirmware({ host, unit: id, pjfBytes: makePjf(), backup, sleep: nosleep });
  assert.ok(res.ok, JSON.stringify(res.failed));
  assert.deepEqual(res.done, ["firmware bank 4", "firmware bank 5"]);
  assert.deepEqual(bankOf(unit.image, 4), bank(4));
  assert.deepEqual(bankOf(unit.image, 5), bank(5));
  assert.deepEqual(unit.image.slice(0, 0x20000), backup.slice(0, 0x20000), "boot, identification and bank 3 untouched");
  assert.deepEqual(unit.image.slice(0x40000), backup.slice(0x40000), "information block and everything after it untouched");
  const d = downloads(unit);
  assert.ok(d.every(([b, n]) => b >= 0x20 && b <= 0x40 && (n === 0 || b < 0x40)));
  const lastBank4 = d.map(([b]) => b).lastIndexOf(0x20), firstBank5 = d.findIndex(([b, n]) => b === 0x30 && n > 0);
  assert.ok(lastBank4 < firstBank5, "bank 4 is complete before bank 5 starts");
  assert.deepEqual(d[0], [0x20, 0x1000]); // the placeholder goes to the first block first, the real first block comes last
  assert.deepEqual(unit.image.slice(0x20000, 0x21000), bank(4).slice(0, 0x1000));
});

test("it needs the host switch, the drum unit and the right blocks", async () => {
  const noFlag = await rig({}, { allowFirmware: false });
  const h1 = (await noFlag.host.call("usb.open", noFlag.id)).handle;
  await assert.rejects(() => noFlag.host.call("usb.download", { handle: h1, block: 0x20, b64: "AA==" }), /only enabled for the guitar/);
  const { host, id } = await rig();
  const { handle } = await host.call("usb.open", id);
  for (const block of [0x1f, 0x41, 0x50, 0x170]) await assert.rejects(() => host.call("usb.download", { handle, block, b64: "AA==" }), /outside the part/);
  const ro = await rig({}, { allowWrite: false });
  const h2 = (await ro.host.call("usb.open", ro.id)).handle;
  await assert.rejects(() => ro.host.call("usb.download", { handle: h2, block: 0x20, b64: "AA==" }), /read-only|not enabled|refus/i);
  const info = await host.call("host.info");
  assert.equal(info.firmwareWrite, true);
});

test("a failure part-way is reported, bank 5 stays untouched, and the old bank can be put back", async () => {
  const { unit, host, backup, id } = await rig({ failBlock: 0x35 });
  const res = await runFirmware({ host, unit: id, pjfBytes: makePjf(), backup, sleep: nosleep });
  assert.equal(res.ok, false);
  assert.deepEqual(res.done, ["firmware bank 4"]);
  assert.equal(res.failed.label, "firmware bank 5");
  assert.equal(res.failed.committed, false);
  assert.deepEqual(bankOf(unit.image, 4), bank(4), "bank 4 was completed and verified first");
  unit.failBlock = null;
  const back = await runFirmwareRestore({ host, unit: id, failed: res.failed, sleep: nosleep });
  assert.ok(back.ok, JSON.stringify(back));
  assert.deepEqual(bankOf(unit.image, 5), bankOf(backup, 5), "the old bank 5 is back");
});

test("a block stored wrongly is caught by the read-back", async () => {
  const { unit, host, backup, id } = await rig({ corruptBlock: 0x24 });
  const res = await runFirmware({ host, unit: id, pjfBytes: makePjf(), backup, sleep: nosleep });
  assert.equal(res.ok, false);
  assert.equal(res.failed.label, "firmware bank 4");
  assert.equal(res.failed.stage, "verify");
  assert.deepEqual(res.done, []);
  assert.deepEqual(bankOf(unit.image, 5), bankOf(backup, 5), "bank 5 was never touched");
});

test("a unit that no longer matches the backup is not written", async () => {
  const { unit, host, backup, id } = await rig();
  unit.image[0x2abcd] ^= 0xff;
  const res = await runFirmware({ host, unit: id, pjfBytes: makePjf(), backup, sleep: nosleep });
  assert.equal(res.ok, false);
  assert.match(res.failed.reason, /no longer matches the backup/);
  assert.deepEqual(downloads(unit), []);
});
