// The song and instrument writer. NOT YET RUN AGAINST REAL HARDWARE: the sequence comes from reading the original's
// code (docs/WRITE_PATH.md), and the tests run it against a simulated unit only.
//
// Rules this module enforces (it refuses, it does not warn):
//   * the target is a named region of the observed layout (a song slot or the instrument), never boot, the unit's
//     identification, the firmware banks or the information block;
//   * a whole-flash backup (8 MiB) must be given, the region in it must hold what the layout expects, and the unit must
//     still match that backup in every block about to be replaced (read again right before writing);
//   * the writer needs the exact confirmation phrase and a write-capable connection (DfuWriter);
//   * every block is read back after the write and compared; a mismatch is reported, never ignored.
// Order, as in the original's writeBlock_: a placeholder goes to the slot's first block, then the other blocks in order,
// then the real first block last (the commit), then an empty closing block. A write that fails before the commit leaves the
// placeholder ("Interrupted write") in the slot, not a new header over old data; planRestore puts the backup's blocks back.
import { Dfu, DfuError, BLOCK } from "./dfu.js";
import { readRange, sha256Hex } from "./backup.js";
import { GUITAR, findRegion, songSlotsCovered } from "./layout.js";
import { inspect, extentOf } from "./pjfile.js";
import { makePlaceholder } from "./placeholder.js";

export const CONFIRM = "WRITE MY UNIT";
const DNLOAD = 1;

export class WriteRefused extends Error {
  constructor(message) { super(message); this.name = "WriteRefused"; }
}
const refuse = (m) => { throw new WriteRefused(m); };
const sleepReal = (ms) => new Promise((r) => setTimeout(r, ms));
const ascii = (d, o, n) => String.fromCharCode(...d.subarray(o, o + n));

// A Dfu that can also send DNLOAD. The read-only Dfu in dfu.js has no such method; the transport must offer `download`.
export class DfuWriter extends Dfu {
  async download(block, data) {
    if (typeof this.t.download !== "function") throw new DfuError("this connection cannot write");
    if (!Number.isInteger(block) || block < 0 || block > 0xffff) throw new DfuError(`block number ${block} does not fit in 16 bits`);
    if (data.length > BLOCK) throw new DfuError(`refusing to send ${data.length} bytes in one block (limit ${BLOCK})`);
    await this.t.download(block, data);
  }
}

// ---------------------------------------------------------------- planning (touches nothing)
export async function planWrite({ layout = GUITAR, kind, index = 0, bytes, backup }) {
  const region = findRegion(layout, kind, index);
  if (!region) refuse(`This unit has no ${kind} ${index + 1} that I know how to write.`);
  if (!(backup instanceof Uint8Array) || backup.length !== layout.flashSize) {
    refuse(`A complete backup of the whole flash (${layout.flashSize} bytes) is needed first.`);
  }
  if (region.start < layout.protectedBelow) refuse("That region is protected.");

  const info = inspect(bytes);
  if (!info.ok) refuse(`This file cannot be written: ${info.problems[0]}`);
  if (info.kind !== kind) refuse(`This is a ${info.kind} file; it cannot go in ${region.label}.`);
  if (info.declaredSize !== undefined && info.declaredSize !== bytes.length) {
    refuse(`The file is ${bytes.length} bytes but records its own size as ${info.declaredSize}: it looks cut short or changed.`);
  }
  if (info.dataEnd > bytes.length) refuse("The file is cut short.");
  // An instrument has exactly its region. A song may run on past its slot, up to the end of the flash.
  const room = info.kind === "song" ? layout.flashSize - region.start : region.size;
  if (bytes.length > room) {
    refuse(info.kind === "song"
      ? `The song is ${bytes.length} bytes; from ${region.label} only ${room} bytes remain before the end of the flash.`
      : `The instrument is ${bytes.length} bytes; its area holds ${region.size}.`);
  }

  // A song that starts in an earlier slot and runs into this one would be cut in half by writing here.
  if (kind === "song") {
    for (const earlier of layout.regions.filter((r) => r.kind === "song" && r.index < index)) {
      const e = inspect(backup.subarray(earlier.start, layout.flashSize));
      if (e.ok && e.kind === "song" && earlier.start + (extentOf(e) ?? 0) > region.start) {
        refuse(`${earlier.label[0].toUpperCase()}${earlier.label.slice(1)} holds ${e.title ? `"${e.title}"` : "a song"} that runs on into ${region.label}. Writing here would cut it in half. Rewrite ${earlier.label} instead.`);
      }
    }
  }

  const tag = ascii(backup, region.start, 4);
  if (tag !== region.sig) {
    refuse(`${region.label[0].toUpperCase()}${region.label.slice(1)} does not hold a ${region.sig} file in the backup (it starts with ${JSON.stringify(tag)}). I only know how a filled slot looks, so I will not write here.`);
  }
  const current = inspect(backup.subarray(region.start, layout.flashSize));
  // Every song slot this file reaches into loses what it held there.
  const covers = kind === "song" ? songSlotsCovered(layout, index, bytes.length) : [];
  const alsoReplaces = covers.filter((i) => i !== index).map((i) => {
    const r = findRegion(layout, "song", i);
    const c = inspect(backup.subarray(r.start, layout.flashSize));
    return { label: r.label, title: c.ok ? c.title : null, artist: c.ok ? c.artist : null };
  });

  const blocks = Math.ceil(bytes.length / BLOCK);
  const padded = new Uint8Array(blocks * BLOCK).fill(0xff);
  padded.set(bytes);
  const firstBlock = region.start / BLOCK, lastBlock = firstBlock + blocks - 1;
  const tailAddr = region.start + blocks * BLOCK;
  let changedBlocks = 0;
  for (let b = 0; b < blocks; b++) {
    const a = region.start + b * BLOCK;
    for (let i = 0; i < BLOCK; i++) if (padded[b * BLOCK + i] !== backup[a + i]) { changedBlocks++; break; }
  }
  return {
    kind, index, region, label: region.label, addr: region.start, length: bytes.length, blocks, firstBlock, lastBlock,
    closingBlock: lastBlock + 1, placeholder: makePlaceholder(kind), padded, sha256: await sha256Hex(bytes),
    incoming: { title: info.title, artist: info.artist },
    replaces: current.ok ? { title: current.title, artist: current.artist } : null,
    covers, alsoReplaces, changedBlocks, noChange: changedBlocks === 0,
    tail: tailAddr < layout.flashSize ? { addr: tailAddr, block: tailAddr / BLOCK } : null,
    layout,
  };
}

// What the plan would do, in plain sentences for the page and for logs. Never includes the file's bytes.
export function describePlan(p) {
  const lines = [];
  const name = (t) => (t && (t.title || t.artist)) ? `"${t.title ?? "untitled"}"${t.artist ? " by " + t.artist : ""}` : "unknown content";
  lines.push(`Put ${name(p.incoming)} (${p.length} bytes) into ${p.label}, replacing ${p.replaces ? name(p.replaces) : "whatever is there"}.`);
  for (const o of p.alsoReplaces ?? []) {
    lines.push(`The song is long enough to run on into ${o.label}, so it also overwrites ${o.title ? `"${o.title}"` : "what is there"}. Choosing ${o.label} afterwards plays this song again from its start.`);
  }
  lines.push(`That is ${p.blocks} blocks of 4096 bytes starting at 0x${p.addr.toString(16)} (blocks ${p.firstBlock} to ${p.lastBlock}), the last one padded with 0xFF. Block ${p.firstBlock} first gets a placeholder, the real first block goes last so an interrupted write cannot leave a half-new song, then an empty closing block ${p.closingBlock} ends it.`);
  lines.push(p.noChange
    ? "Every block is identical to what the backup holds, so this write should change nothing (a safe first test)."
    : `${p.changedBlocks} of those blocks differ from what the backup holds.`);
  lines.push(p.tail
    ? `Afterwards the block at 0x${p.tail.addr.toString(16)}, just past the file, is read and compared with the backup to learn how much the unit erases.`
    : "The file runs to the end of the flash, so there is no block after it to compare.");
  lines.push(`File SHA-256 ${p.sha256}.`);
  return lines;
}

// Rewrites exactly the blocks `plan` touched with what the backup held. Needs its own confirmation like any write.
export async function planRestore(plan, backup) {
  const padded = backup.slice(plan.addr, plan.addr + plan.blocks * BLOCK);
  return { ...plan, restore: true, padded, length: padded.length, sha256: await sha256Hex(padded),
    changedBlocks: plan.blocks, noChange: false, incoming: plan.replaces, replaces: plan.incoming };
}

// ---------------------------------------------------------------- doing it
// Brings a unit to dfuIDLE (2) after a transfer, the way changeMode_ does: CLRSTATUS from error, ABORT from the
// download/upload/manifest states. It never leaves DFU mode.
export async function toIdle(dfu, { sleep = sleepReal, tries = 40 } = {}) {
  for (let i = 0; i < tries; i++) {
    const s = await dfu.getState();
    if (s === 2) return;
    if (s === 0) throw new DfuError("the unit left firmware-update mode");
    if (s === 10) await dfu.clrStatus();
    else if ([3, 5, 6, 7, 9].includes(s)) await dfu.abort();
    else await sleep(50); // 1, 4, 8: wait
  }
  throw new DfuError("the unit would not return to the idle state");
}

// GETSTATUS after a block: status must be 0; a busy state (4) is waited out using the reported poll time.
async function settle(dfu, sleep, maxMs = 10000) {
  for (let waited = 0; ;) {
    const st = await dfu.getStatus();
    if (st.status !== 0) throw new DfuError(`DFU status is not ok! (status ${st.status}, state ${st.state})`);
    if (st.state !== 4) return st;
    const wait = Math.min(Math.max(Math.min(st.pollLE, st.pollBE) || 10, 1), 1000);
    waited += wait;
    if (waited > maxMs) throw new DfuError("the unit stayed busy");
    await sleep(wait);
  }
}

function firstMismatch(a, b) {
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return i;
  return -1;
}

// `dfu` must be a DfuWriter already in dfuIDLE. `backup` is the whole flash from before the write.
// Throws WriteRefused before sending anything if a rule fails. After the first block is sent, problems come back as
// { ok: false, stage, reason, blocksSent } so the caller can offer to restore.
export async function executeWrite(dfu, plan, backup, { confirm, expectUnchanged = true, onProgress = () => {}, sleep = sleepReal } = {}) {
  if (confirm !== CONFIRM) refuse(`The confirmation phrase was not typed exactly (${CONFIRM}).`);
  if (!(dfu instanceof DfuWriter)) refuse("This connection is read-only.");
  if (plan.layout.protectedBelow > plan.addr) refuse("That region is protected.");
  if (!(backup instanceof Uint8Array) || backup.length !== plan.layout.flashSize) refuse("A complete backup is needed first.");
  if (plan.closingBlock > 0xffff || plan.padded.length !== plan.blocks * BLOCK) refuse("The plan is not consistent.");

  const state = await dfu.getState();
  if (state === 0) refuse("The unit is not in firmware-update mode.");
  await toIdle(dfu, { sleep });

  const span = (a, n) => [a, a + n];
  if (expectUnchanged) {
    // The unit must still hold what the backup says, in every block that is about to be replaced (and the one after).
    const [from, to] = span(plan.addr, plan.blocks * BLOCK + (plan.tail ? BLOCK : 0));
    const now = await readRange(dfu, from, to, (done, total) => onProgress({ phase: "check", done, total }));
    await toIdle(dfu, { sleep });
    if (!now.complete) refuse(`Could not re-read the unit before writing: ${now.error}`);
    const at = firstMismatch(now.data, backup.subarray(from, to));
    if (at >= 0) refuse(`The unit no longer matches the backup (first difference at 0x${(from + at).toString(16)}). Make a new backup first.`);
  }

  // The original's order: placeholder in the first block, the rest in order, the real first block last.
  const sends = [[plan.firstBlock, plan.placeholder ?? plan.padded.subarray(0, BLOCK)]];
  for (let i = 1; i < plan.blocks; i++) sends.push([plan.firstBlock + i, plan.padded.subarray(i * BLOCK, (i + 1) * BLOCK)]);
  sends.push([plan.firstBlock, plan.padded.subarray(0, BLOCK)]);

  let sent = 0;
  try {
    for (const [block, data] of sends) {
      await dfu.download(block, data);
      await settle(dfu, sleep);
      sent++;
      onProgress({ phase: "write", done: sent, total: sends.length });
    }
    await dfu.download(plan.closingBlock, new Uint8Array(0)); // zero length: the download is over
    await settle(dfu, sleep);
    await toIdle(dfu, { sleep });
  } catch (e) {
    try { await toIdle(dfu, { sleep }); } catch { /* report the first problem */ }
    // Before the last send the slot holds the placeholder; after it, the real data (only the closing step failed).
    return { ok: false, stage: "write", reason: e.message, blocksSent: sent, blocks: sends.length, committed: sent >= sends.length };
  }

  // Read everything back and compare, then look at the block past the file.
  const back = await readRange(dfu, plan.addr, plan.addr + plan.blocks * BLOCK, (done, total) => onProgress({ phase: "verify", done, total }));
  if (!back.complete) {
    try { await toIdle(dfu, { sleep }); } catch { /* ignore */ }
    return { ok: false, stage: "verify", reason: `could not read the data back: ${back.error}`, blocksSent: sent, blocks: sends.length, committed: true };
  }
  const bad = firstMismatch(back.data, plan.padded);
  let tail = { checked: false };
  if (plan.tail) {
    const t = await readRange(dfu, plan.tail.addr, plan.tail.addr + BLOCK);
    if (t.complete) tail = { checked: true, unchanged: firstMismatch(t.data, backup.subarray(plan.tail.addr, plan.tail.addr + BLOCK)) < 0 };
  }
  await toIdle(dfu, { sleep });
  if (bad >= 0) {
    return { ok: false, stage: "verify", reason: `what the unit holds differs from what was sent, first at 0x${(plan.addr + bad).toString(16)}`, blocksSent: sent, blocks: sends.length, committed: true, tail };
  }
  return { ok: true, blocksSent: sent, blocks: sends.length, committed: true, verified: true, tail };
}
