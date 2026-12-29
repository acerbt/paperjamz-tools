// Takes the songs and the instrument out of a whole-flash backup as ordinary files. Read-only: nothing here touches a unit.
// Files carry their own title (and a song its artist) inside, so the names come from there. These are copies of what is
// on the user's own unit; they belong in the user's library and never in the repository.
import { GUITAR } from "./layout.js";
import { inspect, extentOf } from "./pjfile.js";

// Letters, digits, space, dot, underscore and hyphen only (what the host accepts); accents are folded, other characters dropped.
export function safeName(text, fallback) {
  const folded = String(text ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const s = folded.replace(/[^A-Za-z0-9 ._-]/g, "").replace(/\s+/g, " ").replace(/^[. ]+/, "").trim().slice(0, 80).trim();
  return s || fallback;
}

// -> [{ label, kind, index, name, title, artist, bytes, note }] in flash order; entries that cannot be extracted have
// `skipped` (a plain reason) instead of `bytes`.
export function listContents(backup, layout = GUITAR) {
  if (!(backup instanceof Uint8Array) || backup.length !== layout.flashSize) throw new Error(`Needs a complete backup of ${layout.flashSize} bytes.`);
  const items = [], used = new Set();
  let reachedBy = null; // the earlier song that runs on into the slots after it: { label, end }
  for (const r of layout.regions) {
    const item = { label: r.label, kind: r.kind, index: r.index };
    items.push(item);
    if (r.kind === "song" && reachedBy && r.start < reachedBy.end) {
      item.skipped = `It is covered by a long song that starts in ${reachedBy.label}.`;
      continue;
    }
    const info = inspect(backup.subarray(r.start, layout.flashSize));
    if (!info.ok || info.sig !== r.sig) { item.skipped = "It holds no song or instrument file I can read."; continue; }
    let size = extentOf(info);
    if (size === null) { item.skipped = "The file does not say how long it is."; continue; }
    if (info.declaredSize === undefined) { item.note = "Its length is taken from the end of its last audio stream."; size = (size + 3) & ~3; }
    if (r.kind === "instrument" && size > r.size) { item.skipped = "It is longer than the instrument's area."; continue; }
    if (r.start + size > layout.flashSize) { item.skipped = "It runs past the end of the flash."; continue; }
    if (r.kind === "song" && r.start + size > r.start + r.size) reachedBy = { label: r.label, end: r.start + size };
    const ext = r.kind === "song" ? ".pjs" : ".pji";
    const base = r.kind === "song"
      ? safeName(info.artist ? `${info.title} - ${info.artist}` : info.title, `song ${r.index + 1}`)
      : safeName(info.title, "instrument");
    let name = base + ext;
    for (let n = 2; used.has(name.toLowerCase()); n++) name = `${base}-${n}${ext}`;
    used.add(name.toLowerCase());
    Object.assign(item, { name, title: info.title ?? "", artist: info.artist ?? "", bytes: backup.slice(r.start, r.start + size) });
  }
  return items;
}
