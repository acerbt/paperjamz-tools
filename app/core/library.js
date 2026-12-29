// The user's own library folder, read through the host's restricted calls (fs.list, fs.read: files in Songs,
// Instruments, Extracted and Backups only). Lists what can be put on a unit and what a unit holds now.
import { peekHead } from "./pjfile.js";
import { PLACEHOLDER_TITLE } from "./placeholder.js";
import { readBytes } from "./dfu.js";
import { BLOCK } from "./layout.js";

const fromB64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
const READ = 1024 * 1024;
const HEAD = 8192;

export async function readLibraryFile(host, path, size) {
  const out = new Uint8Array(size);
  for (let at = 0; at < size; at += READ) {
    const part = fromB64(await host.call("fs.read", { path, offset: at, length: Math.min(READ, size - at) }));
    out.set(part, at);
  }
  return out;
}

// -> [{ path, file, size, kind, sig, title, artist, declaredSize }] for every readable .pjs/.pji in Songs, Instruments and
// Extracted, sorted by title. A file that is not a Paper Jamz file is left out and named in `skipped`.
export async function scanLibrary(host, { dirs = ["Songs", "Instruments", "Extracted"] } = {}) {
  const items = [], skipped = [], seen = new Set();
  for (const dir of dirs) {
    let list;
    try { list = await host.call("fs.list", { dir }); } catch { continue; }
    for (const { name, size } of list) {
      if (!/\.(pjs|pji)$/i.test(name)) continue;
      const path = `${dir}/${name}`;
      let head;
      try { head = fromB64(await host.call("fs.read", { path, offset: 0, length: Math.min(HEAD, size || HEAD) })); }
      catch (e) { skipped.push({ path, reason: e.message }); continue; }
      const p = peekHead(head);
      if (!p.ok) { skipped.push({ path, reason: "not a Paper Jamz song or instrument file" }); continue; }
      // The same bytes saved under two names (the Extracted folder next to Songs) would be listed twice; keep one per
      // title, kind and size.
      const key = `${p.kind}|${p.title}|${p.artist}|${size}`;
      if (seen.has(key)) continue;
      seen.add(key);
      items.push({ path, file: name, size, kind: p.kind, sig: p.sig, title: p.title || name.replace(/\.[^.]+$/, ""), artist: p.artist || "", declaredSize: p.declaredSize });
    }
  }
  items.sort((a, b) => a.title.localeCompare(b.title, undefined, { sensitivity: "base" }));
  return { items, skipped };
}

// What each region of the unit holds now, read from the first block of each (a few blocks, not a backup). The unit must
// be in firmware-update mode and `dfu` a read-capable Dfu.
export async function readContents(dfu, layout) {
  const out = [];
  for (const region of layout.regions) {
    const head = await readBytes(dfu, region.start, BLOCK);
    if (head.every((b) => b === 0xff)) { out.push({ region, state: "empty" }); continue; }
    const p = peekHead(head);
    if (!p.ok || p.sig !== region.sig) { out.push({ region, state: "unknown" }); continue; }
    const interrupted = p.title === PLACEHOLDER_TITLE || p.title === "Interrupted Sync!";
    out.push({ region, state: interrupted ? "interrupted" : "ok", title: p.title ?? "", artist: p.artist ?? "", declaredSize: p.declaredSize });
  }
  return out;
}

export function describeSlot(c) {
  const r = c.region.label[0].toUpperCase() + c.region.label.slice(1);
  if (c.state === "empty") return `${r}: empty`;
  if (c.state === "interrupted") return `${r}: an unfinished write (it will not play)`;
  if (c.state === "unknown") return `${r}: something this program does not recognize`;
  return `${r}: "${c.title || "untitled"}"${c.artist ? " by " + c.artist : ""}`;
}
