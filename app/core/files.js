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
