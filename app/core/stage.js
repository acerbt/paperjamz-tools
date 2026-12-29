// What the user has lined up to put on the unit, like the original's pending sync list: nothing is sent until Sync.
// Staging checks only what can be known from the file and the layout; the full plan (against a backup of the unit) is
// made at Sync time, before anything is sent.
import { inspect } from "./pjfile.js";
import { findRegion, songSlotsCovered } from "./layout.js";

const key = (kind, index) => `${kind}:${index}`;
const kb = (n) => n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`;

export class Stage {
  constructor(layout) { this.layout = layout; this.items = new Map(); }

  get size() { return this.items.size; }

  // -> { ok, message }. `file` is { name, bytes }. Refuses with a plain reason; the staged list is unchanged then.
  put(kind, index, file) {
    const L = this.layout;
    if (L.writable === false) return { ok: false, message: `Writing to this instrument is not turned on yet (${L.name}).` };
    const region = findRegion(L, kind, index);
    if (!region) return { ok: false, message: `This instrument has no ${kind} ${index + 1}.` };
    const info = inspect(file.bytes);
    if (!info.ok) return { ok: false, message: `${file.name} cannot be used: ${info.problems[0]}` };
    if (info.kind !== kind) return { ok: false, message: `${file.name} is ${info.kind === "song" ? "a song" : "an instrument sound"}, so it cannot go in ${region.label}.` };
    if (info.sig !== region.sig) return { ok: false, message: `${file.name} is for a different kind of instrument (${info.sig}); this one takes ${region.sig}.` };
    if (kind === "instrument" && file.bytes.length > region.size) {
      return { ok: false, message: `${file.name} is ${kb(file.bytes.length)}; ${region.label} holds at most ${kb(region.size)}.` };
    }
    if (kind === "song" && region.start + file.bytes.length > L.flashSize) {
      return { ok: false, message: `${file.name} is ${kb(file.bytes.length)}, too long to start in ${region.label}: it would run past the end of the memory.` };
    }
    let covers = [];
    if (kind === "song") {
      covers = songSlotsCovered(L, index, file.bytes.length).filter((i) => i !== index);
      for (const j of covers) {
        if (this.items.has(key("song", j))) {
          return { ok: false, message: `${file.name} is long enough to run over song slot ${j + 1}, which already has a change waiting. Clear one of them first.` };
        }
      }
      for (const [k, it] of this.items) {
        if (it.kind === "song" && it.index !== index && it.covers.includes(index)) {
          return { ok: false, message: `The song waiting for slot ${it.index + 1} is long enough to run over slot ${index + 1}, so slot ${index + 1} cannot also change.` };
        }
      }
    }
    this.items.set(key(kind, index), { kind, index, region, name: file.name, bytes: file.bytes, title: info.title ?? file.name, artist: info.artist ?? "", covers });
    const also = covers.length ? ` It is long enough to run over song slot${covers.length > 1 ? "s" : ""} ${covers.map((i) => i + 1).join(" and ")}, which will then no longer hold their own songs.` : "";
    return { ok: true, message: `${region.label[0].toUpperCase() + region.label.slice(1)} will hold "${info.title ?? file.name}" (${kb(file.bytes.length)}).${also}` };
  }

  remove(kind, index) { return this.items.delete(key(kind, index)); }
  cancel() { this.items.clear(); }
  has(kind, index) { return this.items.has(key(kind, index)); }
  get(kind, index) { return this.items.get(key(kind, index)) ?? null; }

  // In the order they will be written: the instrument first, then songs by slot.
  list() {
    return [...this.items.values()].sort((a, b) => (a.kind === b.kind ? a.index - b.index : a.kind === "instrument" ? -1 : 1));
  }
}
