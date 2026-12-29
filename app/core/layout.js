// Where songs and the instrument live in the guitar's flash. OBSERVED on one guitar (blank information block,
// firmware older than 1.02) by reading a full backup; the original program derives these from the unit itself, so other
// units or firmware versions may differ. The writer refuses any target whose current contents do not look like this layout.
export const BLOCK = 0x1000;

export const GUITAR = {
  name: "Paper Jamz Pro guitar (observed layout)",
  pid: 0x000b,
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
