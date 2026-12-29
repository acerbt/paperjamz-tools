// Sync: plans every waiting change against a working copy of the backup (so a long song that covers a later slot is
// accounted for), then sends them in one firmware-update session, each read back and compared, then returns the unit to
// normal mode. Nothing is sent if any change cannot be planned.
import { planWrite, executeWrite, planRestore, DfuWriter, WriteRefused } from "./writer.js";
import { changeMode } from "./dfu.js";
import { openUnit } from "./host-transport.js";

export function applyPlan(image, plan) {
  const out = image.slice();
  out.set(plan.padded, plan.addr);
  return out;
}

// -> { ok, done: [label], image (the unit as it is now, if it matched `backup` before), failed?: { label, title, stage, reason,
//      committed, plan, before }, refused?: message }
export async function planAll(stage, backup, layout) {
  let working = backup;
  const plans = [];
  for (const it of stage.list()) {
    const plan = await planWrite({ layout, kind: it.kind, index: it.index, bytes: it.bytes, backup: working });
    plans.push({ item: it, plan, before: working });
    working = applyPlan(working, plan);
  }
  return plans;
}

export async function runSync({ host, unit, stage, backup, layout, onSay = () => {}, sleep }) {
  let plans;
  try { plans = await planAll(stage, backup, layout); }
  catch (e) { if (e instanceof WriteRefused) return { ok: false, refused: e.message, done: [] }; throw e; }
  if (!plans.length) return { ok: true, done: [], none: true };

  const open = () => openUnit(host, unit);
  onSay("Switching the unit into firmware-update mode…");
  const plain = await changeMode(open, 2);
  const dfu = new DfuWriter(plain.t);
  const done = [];
  let failed = null, image = backup;
  try {
    for (const { item, plan, before } of plans) {
      let last = "";
      onSay(`Writing ${plan.label}: "${item.title}"…`);
      let res;
      try {
        res = await executeWrite(dfu, plan, before, {
          sleep,
          onProgress: ({ phase, done: d, total }) => {
            const tenth = Math.floor((d * 10) / total), k = `${phase}${tenth}`;
            if (k !== last && tenth % 2 === 0) { last = k; onSay(`${{ check: "Checking", write: "Writing", verify: "Reading back" }[phase]} ${plan.label}: ${tenth * 10} percent.`); }
          },
        });
      } catch (e) {
        if (!(e instanceof WriteRefused)) throw e;
        res = { ok: false, stage: "check", reason: e.message, blocksSent: 0, committed: false };
      }
      if (!res.ok) { failed = { label: plan.label, title: item.title, stage: res.stage, reason: res.reason, committed: res.committed, plan, before }; break; }
      done.push(plan.label);
      image = applyPlan(image, plan);
      onSay(`${plan.label[0].toUpperCase() + plan.label.slice(1)} written and read back identical.${res.tail?.checked && !res.tail.unchanged ? " (The unit erased in larger pieces than expected next to it: please check the other slots.)" : ""}`);
    }
  } finally {
    await dfu.close();
    onSay("Switching the unit back to normal mode…");
    await changeMode(open, 0);
  }
  if (failed) return { ok: false, done, failed, image };
  return { ok: true, done, image };
}

// Puts back what a failed change overwrote, from the backup it was planned against.
export async function runRestore({ host, unit, failed, onSay = () => {}, sleep }) {
  const open = () => openUnit(host, unit);
  const restore = await planRestore(failed.plan, failed.before);
  onSay("Switching the unit into firmware-update mode…");
  const dfu = new DfuWriter((await changeMode(open, 2)).t);
  try {
    return await executeWrite(dfu, restore, failed.before, { expectUnchanged: false, sleep });
  } finally {
    await dfu.close();
    onSay("Switching the unit back to normal mode…");
    await changeMode(open, 0);
  }
}
