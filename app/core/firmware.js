// Reflashing a unit's firmware banks from a .pjf. NOT YET RUN AGAINST REAL HARDWARE; the simulator tests are all there is.
// It is a separate module with its own switch (the host must be started with --allow-firmware-write) because a bad write here
// can leave a unit that does not start. What it does and does not do:
//   * drums only (device code "C", USB product id 0x000C); banks 4 and 5 only, at 0x20000 and 0x30000. Boot code, the
//     unit's identification, bank 3 and the information block are never written;
//   * every section must carry a valid CRC-32 trailer and a start address that matches its bank before anything is sent;
//   * a whole 8 MiB backup is required, and the unit must still match it in the banks about to be replaced;
//   * bank 4 is written and read back before bank 5 is touched, so a valid copy always exists while the other is written;
//   * each bank goes out in the original's order (a blank first block, the rest, the real first block last, an empty closing
//     block), then every block is read back and compared;
//   * the information block is not rewritten (it holds the same version strings if the file is the version already on the unit).
import { DfuWriter, executeWrite, planRestore, WriteRefused } from "./writer.js";
import { BLOCK, changeMode, leaveDfu } from "./dfu.js";
import { openUnit } from "./host-transport.js";
import { sha256Hex } from "./backup.js";
import { parsePjf, SECTION_SIZE } from "./pjf.js";

export const DRUM_PID = 0x000c;
export const FIRMWARE_LAYOUT = { name: "drum firmware banks 4 and 5", pid: DRUM_PID, writable: true, flashSize: 0x800000, protectedBelow: 0x20000, regions: [] };
const refuse = (m) => { throw new WriteRefused(m); };

export function applyPlan(image, plan) { const out = image.slice(); out.set(plan.padded, plan.addr); return out; }

// -> [plan] for bank 4 then bank 5, each shaped like the writer's plans. Touches nothing.
export async function planFirmware({ pjfBytes, pid, backup }) {
  if (pid !== DRUM_PID) refuse("Firmware writing is only available for the drums.");
  if (!(backup instanceof Uint8Array) || backup.length !== FIRMWARE_LAYOUT.flashSize) refuse("A complete backup of the whole flash (8 MiB) is needed first.");
  const f = parsePjf(pjfBytes);
  if (!f.ok) refuse(f.problems[0]);
  const bySection = new Map();
  for (const s of f.sections) {
    if (s.deviceCode !== "C") refuse(`This firmware is for a different instrument (device code "${s.deviceCode}"); the drums use "C".`);
    if (s.bank !== 4 && s.bank !== 5) refuse(`This file holds bank ${s.bank}; only banks 4 and 5 can be written.`);
    if (s.start !== (s.bank - 2) * 0x10000) refuse(`Bank ${s.bank} says it starts at 0x${(s.start ?? 0).toString(16)}, not 0x${((s.bank - 2) * 0x10000).toString(16)}.`);
    if (!s.crcOk) refuse(`Bank ${s.bank} in the file fails its own CRC-32 check, so it is damaged.`);
    if (bySection.has(s.bank)) refuse(`Bank ${s.bank} appears twice in the file.`);
    bySection.set(s.bank, s);
  }
  if (!bySection.size) refuse("The file holds no firmware.");
  const plans = [];
  for (const bank of [4, 5]) {
    const s = bySection.get(bank);
    if (!s) continue;
    const addr = (bank - 2) * 0x10000, blocks = SECTION_SIZE / BLOCK;
    const padded = Uint8Array.from(s.payload);
    let changed = 0;
    for (let b = 0; b < blocks; b++) for (let i = 0; i < BLOCK; i++) if (padded[b * BLOCK + i] !== backup[addr + b * BLOCK + i]) { changed++; break; }
    plans.push({
      kind: "firmware", bank, label: `firmware bank ${bank}`, addr, length: SECTION_SIZE, blocks, firstBlock: addr / BLOCK,
      lastBlock: addr / BLOCK + blocks - 1, closingBlock: addr / BLOCK + blocks, placeholder: new Uint8Array(BLOCK).fill(0xff),
      padded, sha256: await sha256Hex(padded), incoming: { title: `${s.version} (${s.built})` }, replaces: null,
      covers: [], alsoReplaces: [], changedBlocks: changed, noChange: changed === 0, tail: null, layout: FIRMWARE_LAYOUT,
      version: s.version, built: s.built,
    });
  }
  return plans;
}

export function describeFirmwarePlan(plans) {
  const lines = [];
  for (const p of plans) {
    lines.push(`Write ${p.label} (0x${p.addr.toString(16)}, ${p.blocks} blocks) from version ${p.version}, built ${p.built}. ` +
      (p.noChange ? "It is already identical to what the unit holds, so the flash content will not change." : `${p.changedBlocks} of ${p.blocks} blocks differ from the unit.`));
  }
  lines.push("Bank 4 is written and read back before bank 5 is touched. The boot code, the unit's identification, bank 3 and the information block are not written.");
  return lines;
}

// -> { ok, done: [label], failed?: {label, stage, reason, committed, plan, before}, refused?, image }
export async function runFirmware({ host, unit, pjfBytes, backup, onSay = () => {}, sleep }) {
  let plans;
  try { plans = await planFirmware({ pjfBytes, pid: unit.pid, backup }); }
  catch (e) { if (e instanceof WriteRefused) return { ok: false, refused: e.message, done: [] }; throw e; }
  const open = () => openUnit(host, unit);
  onSay("Switching the unit into firmware-update mode…");
  const dfu = new DfuWriter((await changeMode(open, 2)).t);
  const done = [];
  let working = backup, failed = null;
  try {
    for (const plan of plans) {
      let last = "";
      onSay(`Writing ${plan.label}…`);
      let res;
      try {
        res = await executeWrite(dfu, plan, working, { sleep, onProgress: ({ phase, done: d, total }) => {
          const tenth = Math.floor((d * 10) / total), k = `${phase}${tenth}`;
          if (k !== last && tenth % 2 === 0) { last = k; onSay(`${{ check: "Checking", write: "Writing", verify: "Reading back" }[phase]} ${plan.label}: ${tenth * 10} percent.`); }
        } });
      } catch (e) {
        if (!(e instanceof WriteRefused)) throw e;
        res = { ok: false, stage: "check", reason: e.message, committed: false };
      }
      if (!res.ok) { failed = { label: plan.label, stage: res.stage, reason: res.reason, committed: res.committed, plan, before: working }; break; }
      done.push(plan.label);
      working = applyPlan(working, plan);
      onSay(`${plan.label[0].toUpperCase() + plan.label.slice(1)} written and read back identical.`);
    }
  } finally {
    await dfu.close();
    onSay("Switching the unit back to normal mode…");
    await leaveDfu(open);
  }
  return failed ? { ok: false, done, failed, image: working } : { ok: true, done, image: working };
}

// Puts back what a failed bank write overwrote, from the backup it was planned against.
export async function runFirmwareRestore({ host, unit, failed, onSay = () => {}, sleep }) {
  const open = () => openUnit(host, unit);
  const restore = await planRestore(failed.plan, failed.before);
  restore.placeholder = failed.plan.placeholder;
  onSay("Switching the unit into firmware-update mode…");
  const dfu = new DfuWriter((await changeMode(open, 2)).t);
  try { return await executeWrite(dfu, restore, failed.before, { expectUnchanged: false, sleep }); }
  finally { await dfu.close(); onSay("Switching the unit back to normal mode…"); await leaveDfu(open); }
}
