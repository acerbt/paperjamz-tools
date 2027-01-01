# Paper Jamz Pro file formats

Little-endian throughout. Evidence labels: **[verified]** = holds for every shipped file (29 songs, 22 instruments)
and is exercised by the test suite; **[ears]** = confirmed by listening, or by someone who owns the hardware and knows how it behaves;
**[inferred]** = fits the data but not independently confirmed; **[unknown]**.

Every file is `signature, version, section offsets...` followed by sections. Many sections use one table shape:

```
u32 count, then count * (u32 id, u32 absolute_offset)
```

## 1. Audio: 256-byte IMA ADPCM frames **[verified]**

Both `.pjs` and `.pji` store audio as a *sub-header* followed by frames.

Sub-header (20 bytes): `2, sample_rate, nsamples, nbytes, 507`, where `nbytes = len(data) + 4`.

Frame (256 bytes, 507 samples):

| bytes | meaning |
|---|---|
| 0-1 | int16 predictor; it is also the frame's first output sample, stored exactly |
| 2 | step index (0..88) at the start of the frame |
| 3-255 | 253 bytes = 506 nibbles, **low nibble first**, standard IMA ADPCM (89-entry step table) |

* Decoding: `diff = step>>3; if c&1 diff += step>>2; if c&2 diff += step>>1; if c&4 diff += step; if c&8 diff = -diff`.
* Frames are **independent**: the stored index is not the running index, so any frame can be decoded alone.
  Re-encoding a decoded frame with a textbook IMA quantiser and that frame's own index reproduces it exactly.
* The last frame is short. Its length is a pure function of `nsamples`: `full*256 + 3 + ceil((r-1)/2)` bytes where
  `full, r = divmod(nsamples, 507)` (see `adpcm.stream_bytes_for`).
* Streams that are not last in a file are padded to a 4-byte boundary; the last one is not.
* Why this matters: ignoring the frame headers produces a ~18.5 Hz buzz and level "breathing".

Sample rates: **9375 Hz** (guitar songs, guitar-type instruments) and **18750 Hz** (drum/mic songs, drum kits).
Exceptions: `NeverComingBack_guitar` is 18750 Hz; three guitar songs (LoveKaraoke, Mysterio, Scared) hold a single stream.

## 2. Songs (`.pjs`)

Signatures: `PJSG` guitar, `PJSM` microphone, `PJSD` drums. Version `0x00010001`.

```
0x00 sig   0x04 version   0x08 off_meta   0x0C off_streams   0x10 off_events
```

**Metadata section** (`off_meta`): 16-byte GUID, then the table `count,(id,off)*`; each value is `[u32 len][bytes]`
packed **unaligned**; the *section* end is padded to 4 bytes. Ids: `1` title, `2` artist, `0x1000` duration in
seconds (u32), `0x10000` **total file size in bytes** (u32; must be recomputed when building) **[verified]**.
Many files have only title and artist.

**Stream table** (`off_streams`): `count,(id,off)*` then one entry per stream:
`kind, stream_offset, end_time, block, [3 extra words when kind == 2]`. `end_time` is the song length in
event-timebase units (below). `block` is 0x1000 (0xFFF in a few files). Meaning of kind 2's extra words
**[unknown]** (seen in LoveKaraoke_microphone, LowWound_guitar, WhenDownComes_guitar).

**Streams**: guitar songs normally hold two - 0 = backing track without guitar, 1 = the guitar part
**[inferred from audio]**. Drum and mic songs hold one full mix.

**Events** (`off_events`): `count,(id,off)*`; each track is `[u32 n][n * 8-byte records]`; a record is
`(u32 time, 4 status bytes)`. Time unit is **1/18750 s regardless of audio rate**. Records are time-sorted.

| record | meaning |
|---|---|
| `FF 51 03 tt` then a second record `(time, tt tt 00 00)` | tempo, µs per quarter note (`05 95 1E` = 164 BPM) **[verified]** |
| `90 n v` / `80 n 00` on channel 0, several at one time (guitar) | chord; first note = root, interval 4 = major, 3 = minor **[ears]** |
| `B0 55 00` (CC 85) every 2 beats (guitar) | strum cue **[ears]** |
| `91/81` channel 1 notes | **key data**: 7-note scale in drum/mic songs, 5-note pentatonic in guitar songs; changes at key changes **[inferred]** |
| `90/80` channel 0, velocity 0x50 (mic) | vocal melody for melody-match **[inferred]** |
| `B0 7B` / `B1 7B` at the end | all notes off |
| `B1 7B` at 3.25 beats | seen in 5 of 10 guitar and 3 drum songs, purpose unknown **[unknown]** |

All ten guitar songs are regenerated record for record by `compose.events_from_score` (see docs/COMPOSE.md) **[verified]**.

Drum songs carry **no per-hit drum events** - only tempo and key data **[verified]**. The guitar part of a song is
therefore "which chord, and when to strum"; articulation (e.g. palm-muted eighths) is left to the player **[ears]**.

## 3. Instruments (`.pji`)

Signatures: `PJIG` guitar-type (13 files, 60 notes) and `PJID` drum kit (9 files, 23 notes).

```
PJIG: 0x00 sig 0x04 version 0x08 off0 0x0C off1 0x10 off2
PJID: 0x00 sig 0x04 version 0x08 off0 0x0C off1 0x10 off2 0x14 off3
```

* **Section 0** - GUID + metadata table, same shape as songs (`1` title, `0x10000` file size where present).
  In drum kits the title pointer targets a copy of the title inside section 3.
* **Section 1** - `u16 note_lo, u16 note_hi`, then `(hi-lo+1) * columns` entries of 12 bytes:
  `u32 stream_offset, u32 pitch_ratio, u32 flags`. `pitch_ratio` is 16.16 fixed point (`0x10000` = 1.0, `0xE412` =
  2^(-2/12)); the sample is played at `ratio * its rate` **[verified]**. Flags `0x1000`, plus `0x10000` on some entries.
* **Section 2** - 28 bytes: `0x10000`, then two entries (offset, ratio, flags) for the **toggle clicks**: first = ON-style
  (longer, about 0.06 s), second = OFF-style (shorter, about 0.02 s); the guitars play them when the notes/chords or Perfect
  Play buttons toggle **[ears]**. The click *table* order is the same in every file, but the two click *streams* are stored in
  either order: short-then-long in six kits (the three Garage kits, Jamcaster Kit 3, Superchunk Kits 1 and 3), long-then-short in
  the other three **[verified]**. Always go through the table, never the position of the stream. Drum kits do not use the ON-style
  click; the shorter one is the metronome tick.
* Then the audio streams (section 1) - every offset in the tables points at a real stream sub-header.

### Guitar-type (`PJIG`): notes MIDI 40-99 x 12 columns **[ears]**

Three groups of four columns - **note**, **major chord**, **minor chord** - each `strum 1, strum 2, palm mute, palm mute`.
The row is the MIDI note of the single note or chord root. Samples are stored about every 3 semitones; the ratio
fills the gaps (ratios -2, -1, 0 semitones; the top octave uses +1 ... +12). In 48-stream instruments the note-group palm
columns reuse the normal note sample with flag `0x10000` (the player applies the muting); the 64-stream instruments have
a real palm-muted recording there. Chord palm-mute samples are always recorded. **strum 1 is the UP strum and strum 2 the DOWN strum
[ears]**: the user knows the stock sounds, and in garage the sound he knows as the up strum (stream 16, 0-based) is in column 4
(major, strum 1) and the down strum (stream 23) in column 5 (major, strum 2); the same two streams sit in the same columns in
Jamcaster. Minor (columns 8, 9) is assumed to follow the same order **[inferred]**, as is the palm-mute pair (up, down, but
those two columns hold the same sample in all stock instruments). Two columns often share a sample.

**The layout is fixed; the stream numbers are not [verified on all ten stock guitar-type instruments].** What a row and column
mean is the same in every instrument: the same rows share a sample, with the same pitch ratios and flags, in each of the 12
columns. Which stream index a cell points at differs from instrument to instrument (at row 45, major strum 1 is stream 16 in
garage and Jamcaster, 45 in superchunk, 59 in acoustic compressed), so never identify a sound by its stream number; go by row and
column. Garage and Jamcaster happen to share their stream order, which is why the strum check above was done on garage.

### Drum kit (`PJID`): GM percussion notes 35-57 x 2 columns **[verified]**

The two columns are identical in all nine kits. The note numbers follow General MIDI percussion, but the kits do not have
a sample for every GM name. Notes that share one sample (the same in all nine kits **[verified]**) and what it is:

**Same rule as the guitar instruments [verified on all nine stock kits]:** the layout is fixed and the stream order is not. In every
kit the same notes share a sample (with the same pitch ratios and flags), and every kit has 18 streams, but which stream index a
note points at differs from kit to kit (the kick, notes 35 and 36, is stream 12 in garage kit 1, 10 in garage kit 2, 4 in
garage kit 3, 15 in Jamcaster kit 3, and so on). Identify a drum sound by its note number, never by its stream number.

| Notes | What plays |
|---|---|
| 35, 36 | kick |
| 37, 38, 39, 40 | the snare drum, including GM "Side Stick" (37) and "Hand Clap" (39) **[ears]** |
| 41, 43 | one floor tom, at the same pitch |
| 54, 56 | one bright, noisy sample, probably the tambourine rather than the GM cowbell **[inferred from the spectrum]** |
| 55, 57 | the kit's second crash; GM "Splash" (55) is that crash **[ears]** |

Crash 1 (49) and the Chinese cymbal (52) are their own samples and the GM names are right **[ears]**. 42, 44 and 46 are three
hi-hat samples, 51 the ride, 53 the bell. The tools name notes for what plays, e.g. "Snare (GM Side Stick key)".

**Rhythm block (section 3)** **[verified structure; meaning confirmed by an owner, ears]**: header
`[1, meta_copy_off, pattern_ticks (7680), metronome_off, npat (4), pattern_off * npat]`, a GUID+title copy, the
**metronome track**, then `npat` patterns. A pattern is `[main_off, nsub, (ticks, sub_off) * nsub]` followed by
`[n][n*8]` event lists: a main groove plus two **fills** (the two fill buttons on the drum set [ears]). Resolution is **960 ticks per quarter note** [inferred
from the snare/kick/hat placement; backbeats land on beats 2 and 4]: a groove is 7680 ticks = **2 bars of 4/4**, each
fill 3840 ticks = 1 bar; fills start between beat 1 and beat 4 and usually end with a hit exactly on the next downbeat (67 of 72 fills) [verified]. Events are channel-10 GM notes (`99`/`89`) played through the kit's own note table. The
grooves are **predefined drum loops that follow the song's tempo [ears]**.

The **metronome track** (identical in all nine kits): ticks use notes 2 (accent, velocity 0x7F) and 3 (velocity 0x40), a
tick every 960 ticks (every beat), accent on the first beat of each bar, plus a CC16 pulse with each tick and one
extra tick at 7200 (the half-beat after the last beat) that marks the last beat of the 2-bar loop, so the player knows
where the loop restarts [ears]. The tick sound is the **shorter of the kit's two clicks**, the equivalent of the guitars' OFF click [ears].
The drum **record** feature is a temporary 2-bar loop (same length as a groove) with metronome and overdub while
recording is on [ears]; nothing about it is stored in the files.

## 4. Building files

`pjs.build`, `pji.build_pjig`, `pji.build_pjid` take the parsed models back to bytes and reproduce all 51 shipped files
exactly. `pjs.make_song` assembles a new song from PCM + events. **Nothing built here has been run on hardware**, and
the app's own validator (`PaperJamzPro.exe` around `0x4363B0` for `.pji`) has not been compared.

## 5. Open questions

* meaning of stream-table `kind 2` extras and of block `0xFFF`
* how the original encoder chooses each frame's starting step index (any value decodes validly)
* exact meaning of the mic events (CC 76 / 82 / 83 / 93 pairs, and which channel-0 notes are the melody)
* whether the groove keeps playing underneath the first part of a fill
* the palm-mute pair's order (up / down is assumed; the samples are identical); the device-side palm-mute envelope
* the USB transfer protocol and the device firmware (see `DESKTOP_APP.md`)
