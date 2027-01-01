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
  * **The track id is the instrument id (guitar 1, microphone 2, drums 3) [verified in the original converter's code, see CONVERT.md].**
  * track 1 (guitar): channel 0 note-on/off in groups (A-major triads at 0.0 s, 1.28 s ... 106 groups) and channel 1 note-on/off
    (7-note scale at 0.0 s: 69 71 73 74 76 78 80).
  * track 2 (microphone): channel 0 single notes starting at 17.45 s (where the vocal starts), channel 1 scale (61 62 64 66 68 69 71), and
    CC 76, 93, 83, 82 with values 127/0 on channel 0.
  * track 3 (drums): tempo (`FF 51 03`, two records) and time signature (`FF 58 04`) only. A drum song on a real unit that came
    from the original program has exactly this kind of track and nothing else.
  * No strum cues (CC 85) in any track; the finished guitar songs have them (142 in "Check It Out").

## The `0x2000` blob ("PJFP")

**This is the fingerprint the original converter uses to line your music up with the chart [verified: class `Fingerprint` in the
Mac plug-in; CONVERT.md].** `PJFP`, version 0x00010001, a frame count `n`, then `2n` bytes. **n = 67,721 for a song whose events end at 231.155 s:
292.97 frames a second = 18750 / 64.** Each frame is two signed bytes, uncorrelated with each other (corr 0.008), mean near 0,
standard deviation about 18, zero for the first second, small values early and larger later. Each frame is the real and imaginary part of a 1000 Hz
Goertzel measurement of 64 samples at 18750 Hz, all scaled so the largest component is 127.

## A finished song on a unit, for comparison

From a stock guitar ("Check It Out", "Kung Fu Yu"): `PJSG`; meta `1`, `2`, `0x1000`, `0x10000` only (no `0x2000`); **one**
event track (id 1) holding tempo, chords, key notes and strum cues together; **two audio streams** (kind 1, tail
`[end time at 18750, 4096]`), both **9375 Hz**, the same length as each other, about 1.0 MB each for a 110 s song.

## What the original converter does with it

Now known from its code (CONVERT.md): it takes the track whose id is the instrument's id, drops the `0x2000` fingerprint,
writes the signature letter for the instrument, adds the user's audio as **one** stream at 18750 Hz, and keeps the chart's
title, artist, duration and GUID. The two-stream 9375 Hz layout of the shipped guitar songs is not what it makes: those were
built by WowWee's own tools with the guitar part on a separate stream.

## Some "zips" are not zips

At least one catalog entry (Nothin' On You, B.o.B) is served under its `.zip` name as the template song itself: the file starts with
`PJS*`, not `PK`, and has the same layout as the songs found inside the other zips (three event tracks, a fingerprint blob, no audio).
The app's downloader, the chart reader and `tools/download_charts.py` accept this form; the manifest marks it "ok (a song file, not
zipped)". The C# host's download check was widened to allow it (not compiled here; rebuild the host).
