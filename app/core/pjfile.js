// Read-only look at the header and tables of .pjs songs and .pji instruments (from paperjamz/pjs.py and pji.py).
// Unlike the Python parser this follows the absolute offsets in the header instead of assuming which section comes
// first, so it also reads the layout the original converter writes (metadata, events, streams).
// Nothing here builds or changes a file. See docs/FORMAT.md for the format.

const u32 = (d, o) => (d[o] | (d[o + 1] << 8) | (d[o + 2] << 16) | (d[o + 3] << 24)) >>> 0;
const text = (d, o, n) => { let s = ""; for (let i = 0; i < n; i++) s += String.fromCharCode(d[o + i]); return s; };
const hex = (d, o, n) => Array.from(d.subarray(o, o + n), (b) => b.toString(16).padStart(2, "0")).join("");

export const META = { TITLE: 1, ARTIST: 2, DURATION: 0x1000, FILE_SIZE: 0x10000 };

// -> { ok, problems[], sig, kind: "song"|"instrument", version, title, artist, guid, declaredSize, duration,
//      streams[], tracks[], dataEnd, size }.   `ok` means no structural problem was found; it does not mean "will play".
export function inspect(d) {
  const r = { ok: false, problems: [], size: d.length, sig: "", kind: null, streams: [], tracks: [], dataEnd: 0 };
  const bad = (m) => { r.problems.push(m); };
  if (d.length < 0x14) { bad("The file is shorter than a Paper Jamz header."); return r; }
  r.sig = text(d, 0, 4);
  if (r.sig === "PJSG") r.kind = "song";
  else if (r.sig === "PJIG") r.kind = "instrument";
  else { bad(`Not a song or instrument file (it starts with ${JSON.stringify(r.sig)}; expected PJSG or PJIG).`); return r; }
  r.version = u32(d, 4);
  const [offMeta, offB, offC] = [u32(d, 8), u32(d, 12), u32(d, 16)];
  r.sections = { meta: offMeta, second: offB, third: offC };
  for (const o of [offMeta, offB, offC]) if (o < 0x14 || o + 4 > d.length) bad(`A section starts at 0x${o.toString(16)}, outside the file.`);
  if (r.problems.length) return r;

  // metadata: 16-byte GUID, count, (id, absolute offset) pairs, each value [length][bytes]
  if (offMeta + 20 > d.length) { bad("The metadata section is cut short."); return r; }
  r.guid = hex(d, offMeta, 16);
  const nMeta = u32(d, offMeta + 16);
  if (nMeta > 64 || offMeta + 20 + 8 * nMeta > d.length) { bad("The metadata table does not fit in the file."); return r; }
  let end = offMeta + 20 + 8 * nMeta;
  for (let i = 0; i < nMeta; i++) {
    const id = u32(d, offMeta + 20 + 8 * i), vo = u32(d, offMeta + 24 + 8 * i);
    if (vo + 4 > d.length) { bad(`Metadata value ${id} points outside the file.`); continue; }
    const ln = u32(d, vo);
    if (vo + 4 + ln > d.length) { bad(`Metadata value ${id} runs past the end of the file.`); continue; }
    end = Math.max(end, vo + 4 + ln);
    if (id === META.TITLE) r.title = text(d, vo + 4, ln);
    else if (id === META.ARTIST) r.artist = text(d, vo + 4, ln);
    else if (id === META.FILE_SIZE && ln === 4) r.declaredSize = u32(d, vo + 4);
    else if (id === META.DURATION && ln === 4) r.duration = u32(d, vo + 4);
  }
  r.dataEnd = end;

  if (r.kind === "song") {
    // streams table at offB: count, (id, offset to the entry)*; an entry starts with kind, offset of the audio stream
    const nS = u32(d, offB);
    if (nS > 16 || offB + 4 + 8 * nS > d.length) bad("The stream table does not fit in the file.");
    else {
      for (let i = 0; i < nS; i++) {
        const id = u32(d, offB + 4 + 8 * i), eo = u32(d, offB + 8 + 8 * i);
        if (eo + 8 > d.length) { bad(`Stream ${id}: table entry outside the file.`); continue; }
        const kind = u32(d, eo), so = u32(d, eo + 4);
        if (so + 20 > d.length) { bad(`Stream ${id}: audio header outside the file.`); continue; }
        const [rate, nsamples, nbytes] = [u32(d, so + 4), u32(d, so + 8), u32(d, so + 12)];
        const sEnd = so + 16 + nbytes;
        if (u32(d, so) !== 2) bad(`Stream ${id}: unexpected audio header.`);
        if (sEnd > d.length) bad(`Stream ${id}: audio runs past the end of the file (the file may be cut short).`);
        r.streams.push({ id, kind, offset: so, rate, nsamples, nbytes, end: sEnd });
        r.dataEnd = Math.max(r.dataEnd, sEnd);
      }
    }
    // events table at offC: count, (id, offset)*; a track is [count][count * 8-byte records]
    const nT = u32(d, offC);
    if (nT > 64 || offC + 4 + 8 * nT > d.length) bad("The event table does not fit in the file.");
    else {
      for (let i = 0; i < nT; i++) {
        const id = u32(d, offC + 4 + 8 * i), to = u32(d, offC + 8 + 8 * i);
        if (to + 4 > d.length) { bad(`Event track ${id} points outside the file.`); continue; }
        const count = u32(d, to), tEnd = to + 4 + 8 * count;
        if (tEnd > d.length) { bad(`Event track ${id} runs past the end of the file.`); continue; }
        r.tracks.push({ id, count, end: tEnd });
        r.dataEnd = Math.max(r.dataEnd, tEnd);
      }
    }
  }
  r.ok = r.problems.length === 0;
  return r;
}

// How many bytes of the file are real. A size recorded in the file wins; otherwise the end of its last stream or track.
// For an instrument without a recorded size this is unknown (null): the caller must use the length of the file itself.
export function extentOf(info) {
  if (info.declaredSize !== undefined) return info.declaredSize;
  return info.kind === "song" ? info.dataEnd : null;
}

// A quick look at just the start of a file (the first few KiB): signature, title, artist and the recorded size, when the
// metadata lies inside what was given. Used to list a library or the slots of a unit without reading whole files.
export function peekHead(d) {
  const r = { ok: false, sig: "", kind: null };
  if (d.length < 0x14) return r;
  r.sig = text(d, 0, 4);
  r.kind = r.sig === "PJSG" || r.sig === "PJSD" ? "song" : r.sig === "PJIG" || r.sig === "PJID" ? "instrument" : null;
  if (!r.kind) return r;
  const offMeta = u32(d, 8);
  if (offMeta < 0x14 || offMeta + 20 > d.length) return r;
  const n = u32(d, offMeta + 16);
  if (n > 64 || offMeta + 20 + 8 * n > d.length) return r;
  for (let i = 0; i < n; i++) {
    const id = u32(d, offMeta + 20 + 8 * i), vo = u32(d, offMeta + 24 + 8 * i);
    if (vo + 4 > d.length) continue;
    const ln = u32(d, vo);
    if (vo + 4 + ln > d.length) continue;
    if (id === META.TITLE) r.title = text(d, vo + 4, ln);
    else if (id === META.ARTIST) r.artist = text(d, vo + 4, ln);
    else if (id === META.FILE_SIZE && ln === 4) r.declaredSize = u32(d, vo + 4);
  }
  r.ok = true;
  return r;
}
