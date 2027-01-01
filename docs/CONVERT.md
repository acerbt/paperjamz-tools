# Making a song from your own music (MP3, FLAC and so on)

What the app does, where each step comes from, and how sure we are of it. Nothing here needs a WowWee file in this
repository: the code was checked against structure and constants only, and the tests build their own charts and audio.

## The steps (core/convert.js, core/fingerprint.js)

1. **Decode** your file with the system's own decoder (the page's Web Audio; MP3, FLAC, WAV, AAC, Ogg if the system plays them).
2. **Mono, 18750 Hz.** Stereo is averaged; the result is resampled to 18750 Hz.
3. **Peak to 1.0**, clipping anything the scaling pushes past it.
4. **Level.** The RMS of every whole 50 ms block is measured and sorted; the value 95% of the way up, in dB, is compared with
   a reference of -28.576 dB. If the music is louder than that it is turned down by the difference. It is never turned up.
5. **Fingerprint** of your audio (below), compared with the fingerprint stored in the chart, giving an **offset**.
6. An offset of 5 s or more is ignored (the chart and the recording are probably not the same edit). Otherwise:
   * positive (your music is EARLIER than the chart expects): silence is put in front of the music;
   * negative (LATER): every event of the chart moves later by that much.
   Both are counted in 1/18750 s and cut down to a whole number, as the original does. The extra offset box is added.
7. **ADPCM**, 256-byte frames, one stream, 18750 Hz (the layout of `docs/FORMAT.md`).
8. **The song file.** Signature `PJSG`, `PJSM` or `PJSD`; the chart's own title, artist, duration and GUID; the chart's event
   track for that instrument, with the track id = the instrument's id (guitar 1, microphone 2, drums 3); the stream's end time
   = its number of samples; the file size filled in. The chart's fingerprint (meta 0x2000) is **not** copied.

## Where this comes from

| What | Source | Sureness |
|---|---|---|
| The converter's stages (read, adjust volume, fingerprint, compress, write) | names inside the Mac plug-in (`CONVERT_READ`, `CONVERT_ADJUSTVOLUME`, `CONVERT_FINGERPRINT`, `CONVERT_COMPRESS`, `CONVERT_WRITE`) | certain |
| Track id = instrument id; signature letter G/M/D; a song holds only its instrument's track | disassembly of `PJSFile::writeFile`, `writeMIDIInfo`, `offsetMIDIEvents` | certain |
| 18750 Hz mono, stereo averaged, peak to 1.0, level rule and its constants | disassembly of `read_wav_to_vector`, `normalize_audio`, `compute_replay_gain`, `replay_gain::compute` | read from code; not run against the original |
| The fingerprint: one 1000 Hz Goertzel number per 64 samples, scaled to a peak of 127, stored as signed bytes | disassembly of `Fingerprint::from_audio`, `goertzel`, `normalize_axes`, `encode` | read from code. **Measured:** real music through our code gives the same spread as the charts' own fingerprints (standard deviation 18.9 against 17.5 and 18.8, peak exactly 127) |
| Offset = circular cross-correlation peak, parabola-refined, lag x 64 / 18750 s; sign as above; limit 5 s | disassembly of `compare`, `correlate`, `calculate_correlation_peak`, `quadratic_interpolation`, and the code after `best_match_index` | read from code; sign checked by tests that shift music by known amounts (found to within 4 ms) |
| The song container: one 18750 Hz stream of 256-byte ADPCM frames, track id = instrument id, chart's tempo events only for drums | a song on a real drum unit that came from the original program (slot 3 of a backup): same layout, same meta ids | measured on a real file |

## What is different from the original, on purpose or not

* The **resampler** is our own windowed-sinc, not libsamplerate's "fastest" sinc. Same job; the samples are not identical.
* The Mac plug-in (2011) writes its ADPCM as one long block. A song on a real drum unit, made by a later version of the program,
  has 256-byte frames like the shipped songs. We follow the real file.
* The plug-in also produces all three instruments' songs in one go; we make the one you pick.
* When a zip holds **several** charts the original picks the best match (match at least 0.4, offset at most 5 s). The zips seen
  so far hold exactly one, and the app refuses a zip with more, rather than guess.
* The original reads title and artist from the music file's tags only when there is **no** chart. With a chart, the chart's words are used.

## Not done, not verified

* **Not tested on hardware.** No song made this way has been written to an instrument by us. The structure matches a real
  song on a real unit; that is not the same as it playing.
* **Not tested against a real recording of a chart's song.** The two charts we have came without their music. Alignment is
  tested with synthetic audio and shifted copies, and against the constants in the original's code, not against a real
  pairing. Try it, and tell us the offset it reports and what you hear.
* **Song length.** At 18750 Hz a song over about 3 minutes 38 seconds is bigger than one slot (2 MiB). The app says so and the
  writer then uses two slots. Half-rate files (9375 Hz, as the shipped guitar songs) are not made.
* **Preview.** Listening to the result against the chart before sending it is not built yet.
* The events are taken from the chart as they are: guitar charts seen so far carry no strum cues (CC 85), which the shipped guitar songs have.
  Whether that matters to the instrument is not known.

## Volume choices (our addition, not the original's)

The original scales the loudest sample to full scale, and that stays the default ("Peak to full volume"). Music with a high
dynamic range can be too much at 0 dB, so the converter also offers:

- **Peak to -1, -3, -6, -9 or -12 dB**: the loudest sample is put exactly there.
- **Loudness -14, -16, -18, -20, -23 or -24 LUFS**: integrated loudness as in ITU-R BS.1770-4 (K-weighting worked out for 18750 Hz,
  400 ms blocks, 75% overlap, -70 LUFS absolute gate, 10 LU relative gate). The audio is already mono by then and is measured as one
  channel, as ffmpeg and libebur128 do; a stereo file measured before mixing down may read a little differently. Music can be turned
  down or up. If reaching the target would put a sample above -1 dB, the gain stops there instead of clipping or limiting, and the
  status line says so. The meter reads -3.01 LUFS for a full-scale 997 Hz tone, the published reference (checked by a test).
- "Original program's level" and "Leave the volume as it is" are unchanged.

The status line reports the gain applied, the loudest point and the loudness before and after. The named targets are conventions
from other uses (streaming, broadcast); the unit's own playback level is not standardised, so treat them as starting points to listen to.
