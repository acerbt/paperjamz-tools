// Where songs and the instrument live in the guitar's flash. OBSERVED on one guitar (blank information block,
// firmware older than 1.02) by reading a full backup; the original program derives these from the unit itself, so other
// units or firmware versions may differ. The writer refuses any target whose current contents do not look like this layout.
export const BLOCK = 0x1000;

export const GUITAR = {
  name: "Paper Jamz Pro guitar (observed layout)",
  pid: 0x000b,
  writable: true,           // layout confirmed by reading two full backups and by writes on one unit
  flashSize: 0x800000,
  // Everything below 0x50000 is boot code, the unit's identification, the three firmware banks and the information
  // block. None of it can be a write target.
  protectedBelow: 0x50000,
  regions: [
    { kind: "instrument", index: 0, label: "the instrument", start: 0x050000, size: 0x120000, sig: "PJIG" },
    { kind: "song", index: 0, label: "song slot 1", start: 0x170000, size: 0x230000, sig: "PJSG" },
    { kind: "song", index: 1, label: "song slot 2", start: 0x3a0000, size: 0x230000, sig: "PJSG" },
    { kind: "song", index: 2, label: "song slot 3", start: 0x5d0000, size: 0x230000, sig: "PJSG" },
  ],
};

const songRegions = (sig) => [0x170000, 0x3a0000, 0x5d0000].map((start, index) => ({ kind: "song", index, label: `song slot ${index + 1}`, start, size: 0x230000, sig }));

// Drums keep three drum kits where the guitar has one instrument. INFERRED from the original's per-product table
// (instrument size 0x60000, start 0x50000, 3 instruments; three kits end at 0x170000, the same song start as the guitar).
// No drum unit has been read yet, so nothing here may be written: the reader and the library can use it, the writer refuses.
export const DRUMS = {
  name: "Paper Jamz Pro drums (inferred layout)",
  pid: 0x000c,
  writable: false,
  flashSize: 0x800000,
  protectedBelow: 0x50000,
  regions: [
    ...[0, 1, 2].map((index) => ({ kind: "instrument", index, label: `drum kit ${index + 1}`, start: 0x50000 + index * 0x60000, size: 0x60000, sig: "PJID" })),
    ...songRegions("PJSD"),
  ],
};

// The microphone has songs and no instrument sounds. Its song area is not known well enough to name regions.
export const MIC = { name: "Paper Jamz Pro microphone (layout not known)", pid: 0x000a, writable: false, flashSize: 0x800000, protectedBelow: 0x50000, regions: [] };

export const layoutForPid = (pid) => [GUITAR, DRUMS, MIC].find((l) => l.pid === pid) ?? null;

// Songs are not limited to their slot: slots are only start addresses 0x230000 apart (about four minutes of audio), and the
// original app has no length check. A longer song simply runs on into the next slot(s) and covers whatever starts there;
// choosing a covered slot plays the long song again from its start. So a song may be written to a slot only if no earlier
// song reaches into that slot (that would cut the earlier song in half), and it destroys every song it covers.
export function songSlotsCovered(layout, index, length) {
  const songs = layout.regions.filter((r) => r.kind === "song");
  const start = songs[index].start;
  return songs.filter((r) => r.start < start + length && r.start >= start).map((r) => r.index);
}

export function findRegion(layout, kind, index) {
  return layout.regions.find((r) => r.kind === kind && r.index === index) ?? null;
}
