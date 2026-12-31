# What a catalog chart zip holds

Measured on two zips downloaded by the user from the old WowWee bucket (Dancing Queen, Smoke on the Water). The zips and the
files in them are WowWee's and are **not** in this repository; this page records structure only. Anything marked
**[hypothesis]** is a reading of the data, not something checked on a unit.

## The zip

One file: `<verify-guid>.pjs`, deflate-compressed (111 KB zip for a 148 KB file). 148,068 and 221,896 bytes.

## The template `.pjs`

* Signature **`PJS*`**, version 0x00010001. The `*` is a wildcard: the converter must write `PJSG`, `PJSD` or `PJSM`.
* **No audio streams at all** (stream table empty). The user's own audio is what the original converter added.
* Meta: `1` title, `2` artist, `0x1000` duration in whole seconds (232 for Dancing Queen: the event end time is 231.15 s),
  `0x10000` total file size, and **`0x2000`, a large blob** that finished songs on a unit do not carry (see below).
* Three event tracks, ids 1, 2, 3, in the same 8-byte record format as a finished song:
  * track 1: channel 0 note-on/off in groups (A-major triads at 0.0 s, 1.28 s ... 106 groups) and channel 1 note-on/off
    (7-note scale at 0.0 s: 69 71 73 74 76 78 80) **[hypothesis: guitar chords and key]**.
  * track 2: channel 0 single notes starting at 17.45 s (where the vocal starts), channel 1 scale (61 62 64 66 68 69 71), and
    CC 76, 93, 83, 82 with values 127/0 on channel 0 **[hypothesis: microphone melody, key and vocal-phrase controllers]**.
  * track 3: tempo (`FF 51 03`, two records) and time signature (`FF 58 04`) **[hypothesis: shared by all instruments]**.
  * No strum cues (CC 85) in any track; the finished guitar songs have them (142 in "Check It Out").

## The `0x2000` blob ("PJFP")

`PJFP`, version 0x00010001, a frame count `n`, then `2n` bytes. **n = 67,721 for a song whose events end at 231.155 s:
292.97 frames a second = 18750 / 64.** Each frame is two signed bytes, uncorrelated with each other (corr 0.008), mean near 0,
standard deviation about 18, zero for the first second, small values early and larger later. It looks like a coarse
audio-derived signal of the song **[hypothesis: the reference the original converter compared the user's file with to find
where the music starts]**. The format of the two bytes per frame is not known.

## A finished song on a unit, for comparison

From a stock guitar ("Check It Out", "Kung Fu Yu"): `PJSG`; meta `1`, `2`, `0x1000`, `0x10000` only (no `0x2000`); **one**
event track (id 1) holding tempo, chords, key notes and strum cues together; **two audio streams** (kind 1, tail
`[end time at 18750, 4096]`), both **9375 Hz**, the same length as each other, about 1.0 MB each for a 110 s song.

## So the original converter must have

kept title, artist and the events, merged the tracks it needs into one, dropped the `0x2000` blob, written the signature
for the instrument, added the user's audio as two streams at 9375 Hz, and fixed the duration, end time and file size.
**Which tracks it merges for which instrument, how it makes the 5-note guitar key and the strum cues from this data, and
what the second stream holds are not known.** The two stock songs on the unit have no template to compare with, so the
rule has to come from the converter's own code or from a unit test.
