// Fetching a song's chart zip from its catalog entry. Only the host can reach the network (net.download), and it is limited to
// the hosts and path shape the old catalog used. Every attempt and every failure is reported, nothing is retried silently.
import { listZip } from "./zip.js";
import { isBareSong } from "./convert.js";
import { readLibraryFile } from "./library.js";

// The bucket's name has dots, so "https://<bucket>.s3.amazonaws.com" always fails the certificate check (Amazon's wildcard covers one
// label). The path form works: https://s3.amazonaws.com/<bucket>/... ; a bucket in another region answers with a redirect to
// its regional address, which is followed once (only to an s3 address, only for the same file).
const BUCKET = "wowwee.pjp.assets";
const S3_HOST = /^s3([.-][a-z0-9-]+)?\.amazonaws\.com$/i;
const OLD = ["cdn.paperjamzpro.com", "www.paperjamzpro.com", "paperjamzpro.com"];

// "http://cdn.paperjamzpro.com/songs/NAME.zip" -> { name, urls: [bucket address, old host address over https] }, or null.
export function chartAddresses(link) {
  let u;
  try { u = new URL(link); } catch { return null; }
  const m = /^\/(?:wowwee\.pjp\.assets\/)?songs\/([A-Za-z0-9_.-]+\.zip)$/.exec(u.pathname);
  const bucketHost = u.hostname === "wowwee.pjp.assets.s3.amazonaws.com" || (S3_HOST.test(u.hostname) && u.pathname.startsWith("/wowwee.pjp.assets/"));
  if (!m || (!bucketHost && !OLD.includes(u.hostname)) || u.search || u.hash) return null;
  return { name: m[1], urls: [`https://s3.amazonaws.com/${BUCKET}/songs/${m[1]}`, `https://${OLD[0]}/songs/${m[1]}`] };
}

// What an outcome means for the person. The bucket answers 403 both for a file that is gone and for one it will not hand out.
export function explainAttempt(a) {
  if (a.ok) return `saved (${a.size} bytes)`;
  if (a.status === 403) return "refused (403: the file is missing or not shared any more)";
  if (a.status === 404) return "not found (404)";
  if (a.status >= 300 && a.status < 400) return a.error;
  if (a.status === 0) return a.error;
  return `HTTP ${a.status}${a.error ? ": " + a.error : ""}`;
}

export async function chartPresent(host, name) {
  try { return (await host.call("fs.list", { dir: "Charts" })).find((f) => f.name === name) ?? null; } catch { return null; }
}

// -> { ok, name, saved?, size?, sha256?, files?: [{name,size,dir}], attempts: [{ url, ok, status, error }], skipped?: string }
export async function downloadChart(host, song) {
  const a = chartAddresses(song.link);
  if (!a) return { ok: false, name: null, attempts: [], skipped: song.link ? "this entry's address is not one the program may fetch" : "this entry has no chart address" };
  const have = await chartPresent(host, a.name);
  if (have) return { ok: true, name: a.name, saved: `Charts/${a.name}`, size: have.size, attempts: [], already: true, ...(await peek(host, a.name, have.size)) };
  const attempts = [];
  for (const url of a.urls) {
    let r;
    try { r = await host.call("net.download", { url, dest: `Charts/${a.name}` }); }
    catch (e) { attempts.push({ url, ok: false, status: 0, error: e.message }); if (/offline/.test(e.message)) break; continue; }
    attempts.push({ url, ...r });
    // A bucket in another region answers 301/307 with its own address; follow that once, to an s3 address for this same file.
    if (!r.ok && (r.status === 301 || r.status === 307) && r.location) {
      let next = null;
      try { const l = new URL(r.location); if (l.protocol === "https:" && S3_HOST.test(l.hostname) && l.pathname === new URL(url).pathname && !l.search) next = l.href; } catch { /* ignore */ }
      if (next) {
        let r2;
        try { r2 = await host.call("net.download", { url: next, dest: `Charts/${a.name}` }); }
        catch (e) { r2 = { ok: false, status: 0, error: e.message }; }
        attempts.push({ url: next, ...r2 });
        if (r2.ok) return { ok: true, name: a.name, saved: r2.saved, size: r2.size, sha256: r2.sha256, attempts, ...(await peek(host, a.name, r2.size)) };
      }
    }
    if (r.ok) return { ok: true, name: a.name, saved: r.saved, size: r.size, sha256: r.sha256, attempts, ...(await peek(host, a.name, r.size)) };
  }
  return { ok: false, name: a.name, attempts };
}

async function peek(host, name, size) {
  try {
    const bytes = await readLibraryFile(host, `Charts/${name}`, size);
    if (isBareSong(bytes)) return { files: [{ name: "(a song file, not zipped)", dir: false, size: bytes.length }], bare: true };
    return { files: listZip(bytes) };
  }
  catch (e) { return { listError: e.message }; }
}
