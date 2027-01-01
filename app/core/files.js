// Saving bytes through the host's restricted file calls (see docs/APP.md). Chunked so no message is huge.
const CHUNK = 256 * 1024;

function toB64(u8) {
  let s = "";
  for (let i = 0; i < u8.length; i += 4096) s += String.fromCharCode(...u8.subarray(i, i + 4096));
  return btoa(s);
}

export async function libraryRoot(host) {
  return (await host.call("fs.root", {})).path;
}

// `path` is relative to the library folder, e.g. "Backups/backup-20261229-040000.bin". Never overwrites a file.
export async function saveFile(host, path, bytes) {
  for (let at = 0, first = true; first || at < bytes.length; at += CHUNK, first = false) {
    await host.call("fs.append", { path, b64: toB64(bytes.subarray(at, at + CHUNK)), truncate: at === 0 });
  }
}

export const saveText = (host, path, text) => saveFile(host, path, new TextEncoder().encode(text));

// Reads a whole file from the library through the host's 1 MiB reads.
export async function readAll(host, path) {
  const parts = [];
  for (let at = 0; ; ) {
    const b64 = await host.call("fs.read", { path, offset: at, length: 1024 * 1024 });
    const bin = atob(b64);
    if (!bin.length) break;
    parts.push(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
    at += bin.length;
  }
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out;
}
