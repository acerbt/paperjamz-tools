# Re-toning a guitar instrument

Make a guitar-type `.pji` (PJIG, for example Jamcaster) sound different by replacing its recordings, while the note table, pitch ratios,
chord and strum mapping, the two metronome clicks, title and identity stay exactly as they were. Needs numpy and scipy. Nothing here writes
to a unit; it makes a new file. Rights: the stock sounds are WowWee's, so keep what you make for your own unit.

What the unit needs, from the files themselves: every sound is 9375 Hz mono, IMA ADPCM in 256-byte frames of 507 samples; the guitar's
instrument slot is 0x120000 bytes and the stock Jamcaster is 1,164,491 of them, so there is about 15 KB spare. The tool does the frame
encoding and refuses a file that would not fit. 9375 Hz means nothing above about 4.6 kHz survives, and the 4-bit coding adds noise (a clean
sound comes back around 28 dB signal to noise; heavy distortion does worse and the report says so).

## 1. Plain input/output (try this first)

```
python -m paperjamz extract jamcaster.pji -o sounds
python -m paperjamz retone-dir jamcaster.pji sounds -o jamcaster_test.pji
```

`extract` writes `jamcaster_stream00.wav` and so on, one file per sound. `retone-dir` rebuilds the instrument from whichever `streamNN.wav`
files are in the folder (any rate and length, mono-mixed and brought to 9375 Hz); sounds without a file, and the two clicks, are kept
byte for byte. `retone-dir` takes numbered names such as `s07_anything.wav` (the number is the sound), and `--gain none|match|DB` as above. With the untouched extract it gives back a file of the same size with an identical note table.
Delete all but a few files to replace only those.

## 2. Through an amp or effects, one render

```
python -m paperjamz retone-reel jamcaster.pji -o work
```

writes `jamcaster_reel.wav` (all 46 guitar sounds end to end at 48 kHz, 4 s of silence after each so reverb and delay can ring out) and
`jamcaster_reel.json` (where each one sits). Run the reel through the tone in your DAW and render the whole thing as one WAV at the same rate
with nothing added or trimmed, then:

```
python -m paperjamz retone-build jamcaster.pji rendered.wav --layout work/jamcaster_reel.json -o jamcaster_tone.pji [--gain match|none|DB] [--title NAME] [--new-guid]
```

Each sound is cut out at its original length (anything ringing past it is cut with a 30 ms fade, and the report warns), brought to 9375 Hz,
encoded and put back. One gain for the whole instrument: by default the overall loudness is matched to the original, then turned down
together if anything would clip. The report lists level, peak and tail per sound, and the lowest 4-bit signal to noise.

Tones that use tempo sync, pitch macros or long tails do not suit this (a sound is a fixed length and a fixed pitch ratio): choose presets
one by one and listen to the render before building.

## Not verified

Played on a real unit: nothing made here has been. `--new-guid` and a changed title are untested on the unit (does it key anything on them?).
Whether the reel's resampling and the tone's effects are what the unit's 9375 Hz output will sound like is a matter of listening.
