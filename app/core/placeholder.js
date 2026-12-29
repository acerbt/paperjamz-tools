// The block that goes into a slot's first position while a write is in progress. The original does the same: it sends an
// "Interrupted Sync!" placeholder first and the real first block last, so an interrupted write leaves a slot that is plainly
// marked, not a new header on top of a half-written body. Its placeholder is WowWee's data and is not copied here: this is
// our own minimal song (one silent audio frame, no events, title "Interrupted write"), built to the same layout the shipped
// songs use. Whether the guitar plays it without trouble is not tested: it only matters after a failed write.
import { BLOCK } from "./dfu.js";

const le = (...w) => { const b = new Uint8Array(4 * w.length); const v = new DataView(b.buffer); w.forEach((x, i) => v.setUint32(4 * i, x >>> 0, true)); return b; };
const cat = (...parts) => { const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0)); let at = 0; for (const p of parts) { out.set(p, at); at += p.length; } return out; };
const ascii = (s) => Uint8Array.from(s, (c) => c.charCodeAt(0));
const val = (b) => cat(le(b.length), b);

export const PLACEHOLDER_TITLE = "Interrupted write";

export function makePlaceholderSong() {
  const title = val(ascii(PLACEHOLDER_TITLE)), artist = val(ascii("Unknown")), size = val(le(0));
  const metaLen = 16 + 4 + 8 * 3 + size.length + title.length + artist.length;
  const metaPad = (-metaLen) & 3;
  const offMeta = 0x14, offStreams = offMeta + metaLen + metaPad;
  const offEvents = offStreams + 4 + 8 + 16;           // count, one pair, one 4-word entry
  const offTrack = offEvents + 4 + 8;                  // count, one pair
  const audioAt = offTrack + 4;                        // the empty event track is just its count
  const frame = new Uint8Array(256);                   // IMA-ADPCM frame of silence: predictor 0, index 0, zero nibbles
  const audio = cat(le(2, 9375, 507, frame.length + 4, 507), frame);
  const total = audioAt + audio.length;
  const vSize = offMeta + 16 + 4 + 24, vTitle = vSize + size.length, vArtist = vTitle + title.length;
  const meta = cat(new Uint8Array(16), le(3), le(0x10000, vSize), le(1, vTitle), le(2, vArtist),
    val(le(total)), title, artist, new Uint8Array(metaPad));
  const streams = cat(le(1), le(1, offStreams + 12), le(1, audioAt, 1014, 0x1000));
  const events = cat(le(1), le(1, offTrack), le(0));
  return cat(ascii("PJSG"), le(0x00010001, offMeta, offStreams, offEvents), meta, streams, events, audio);
}

// The whole first block for a write of this kind. For an instrument there is no known-good placeholder, so the block is
// left blank (0xFF): the slot then holds no valid instrument until the real first block arrives. Untested on a unit.
export function makePlaceholder(kind) {
  const block = new Uint8Array(BLOCK).fill(0xff);
  if (kind === "song") block.set(makePlaceholderSong());
  return block;
}
