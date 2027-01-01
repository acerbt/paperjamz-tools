# paperjamz-tools

Reverse-engineered tools and documentation for the file formats used by the **WowWee Paper Jamz Pro**
musical instruments and their desktop software: songs (`.pjs`) and instruments (`.pji`).

* Decode every audio stream in a song or instrument to WAV or FLAC (a FLAC encoder is built in)
* Parse and **rebuild** `.pjs` / `.pji` files byte-for-byte (all 51 files in the official installer round-trip exactly)
* Read the chord, key and melody data inside songs, and the note tables inside instruments
* Render a guitar song's chords through any guitar-type instrument, or play a drum kit's built-in grooves
* Export any instrument as an SFZ (key-switched guitar articulations, GM drum kits with hi-hat choke) with decoded WAVs
* A keyboard-first, screen-reader-friendly wxPython manager (`paperjamz gui`)

Not affiliated with or endorsed by WowWee. "Paper Jamz" and "WowWee" are trademarks of their owners and are used here only
to say what these files are for. **This repository contains no WowWee audio, songs or instruments, and no part of their
software.** It documents the file formats so the files can be read, preserved and used with other tools.

Where the files come from: the official Windows desktop software (version 1.8, the last release) installs them into
`Documents/Paper Jamz`. This repository hosts none of it. Part of the old server infrastructure was still answering in
December 2026 (the app's update feed and at least some of what it points to), and `python -m paperjamz fetch-app`
can download the 1.8 app from that feed to **your** computer, check its size and print its SHA-256 (see `docs/DUMP.md`).
Which downloads still exist can change or disappear at any time, and a `403` from the old bucket means "not there or not
allowed", so only a `200` counts. If you already have an installer, use it: every command accepts it directly.
Nothing is downloaded unless you run `fetch-app`.

## Where to point it

Every command accepts a **folder** (searched recursively), a single `.pjs` / `.pji`, or the **official installer or an
archive**; the data files are pulled out into a temporary folder that is deleted when the program ends:

```
python -m paperjamz export-all "C:\Users\YOU\Downloads\paperjamzpro18_3.exe" -o export
python -m paperjamz export-all "C:\Program Files\...\Paper Jamz" -o export
```

Reading an installer, `.7z`, `.dmg` or `.pkg` needs [7-Zip](https://www.7-zip.org/) (a `.zip` needs nothing). The tools look for `7z`, `7zz`,
`7za`, `7zr` on your PATH and in the usual install places; set `PAPERJAMZ_7Z` to point at one. In the GUI use
File > Open installer or archive.

## Platforms

* **Windows, macOS, Linux**: the core library, CLI, SFZ and MIDI export are plain Python with no platform code.
* **macOS**: `pip install wxPython numpy`, then `python3 -m paperjamz gui`. Menu shortcuts use the Command key. 7-Zip is
  available as `brew install sevenzip`. If you have a disk image, mount it in Finder and point the tools at the volume
  (for example `/Volumes/...`), since folders are searched recursively. wxPython may ask for a framework build of Python
  (python.org or Homebrew); use that, or `pythonw`. Audio preview plays through `afplay`.
* **Windows**: audio preview uses `winsound`. **Linux**: `paplay`, `aplay`, `ffplay` or `play`, whichever is installed.
* **What has been tested**: Linux with Python 3.11, 3.12 and 3.13, using the real Windows installer. The macOS and Windows
  paths (audio players, menus, VoiceOver and NVDA behaviour, wxPython installation) are written to be portable but have
  **not been run on those systems**. Reports are welcome.

## Install

```
pip install .            # core: pure Python, no dependencies
pip install .[sim]       # + numpy, for render-song / render-kit
pip install .[gui]       # + wxPython, for the manager
pip install -r requirements.txt   # or: everything at once (numpy, wxPython, pytest)
```

## Launch the GUI

From the repo folder (no install needed):

```
pip install wxPython numpy
python -m paperjamz gui "C:\Users\YOU\Documents\Paper Jamz"
```

The folder argument is optional; without it use File > Open. After `pip install .` you can also run `paperjamz gui`.

## Use

```
python -m paperjamz info    "Paper Jamz/songs/CheckItOut_guitar.pjs"
python -m paperjamz extract "Paper Jamz/instruments/garage.pji" -o out/
python -m paperjamz verify  "Paper Jamz"                 # rebuild everything, compare bytes
python -m paperjamz render-song "Paper Jamz/songs/CheckItOut_guitar.pjs" "Paper Jamz/instruments/garage.pji" -o pp.wav
python -m paperjamz render-kit  "Paper Jamz/instruments/jamcaster_kit_2.pji" -o grooves.wav
# put your own recordings into a guitar instrument (docs/RETONE.md): retone-dir, or retone-reel then retone-build
python -m paperjamz export-all "Paper Jamz" -o export                    # one folder per song (MIDI + FLAC audio) and per instrument, see docs/EXPORT.md
python -m paperjamz export-all "Paper Jamz" -o export --no-instruments --song-audio wav    # choose categories and the audio format
python -m paperjamz export-all "Paper Jamz" -o export --no-samples       # SFZ definitions only (nothing copyrighted in the output)
python -m paperjamz compose tracks song.mid                              # then: compose make --midi song.mid --audio song.mp3 -o MySong_guitar.pjs, see docs/COMPOSE.md
python -m paperjamz export-sfz "Paper Jamz/instruments" -o sfz_out    # SFZ + WAV samples, see docs/SFZ.md
python -m paperjamz gui "Paper Jamz"
```

```python
from paperjamz import adpcm, pjs, pji, api
song = pjs.parse(open("CheckItOut_guitar.pjs", "rb").read())
pcm = adpcm.decode_frames(song["streams"][1]["data"], song["streams"][1]["nsamples"])   # guitar track
chords, cues = pjs.chords_and_cues(song)
assert pjs.build(song) == open("CheckItOut_guitar.pjs", "rb").read()
```

## Tests

```
pytest                                   # codec + synthetic song tests
PJ_DATA="Documents/Paper Jamz" pytest    # + byte-exact rebuild of every shipped file
xvfb-run -a python tests/gui_smoke.py "Documents/Paper Jamz"   # headless GUI check
```

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Short version: never commit game files or audio, and mark every claim as verified, heard,
inferred or unknown.

## Documentation

* [`docs/FORMAT.md`](docs/FORMAT.md) - the file formats, with each claim marked confirmed / inferred / unknown
* [`docs/EXPORT.md`](docs/EXPORT.md) - the batch export: what each MIDI file contains and what is still unknown
* [`docs/SFZ.md`](docs/SFZ.md) - the SFZ export: keyswitch map, hi-hat choke, what is and is not modelled
* [`docs/COMPOSE.md`](docs/COMPOSE.md) - making song events from MIDI, chord charts and beat lists, with an engine preview (not yet tested on hardware)
* [`docs/DESKTOP_APP.md`](docs/DESKTOP_APP.md) - how the desktop software and the devices talk (notes only)

## Status

Everything that is written down as *confirmed* in `FORMAT.md` is either checked against all shipped files
(byte-exact rebuilds, length formulas) or checked by ear by an owner of the hardware. Nothing here has been
tested on a real device: **files built by this project have not been loaded onto an instrument.** The SFZ files
load in Sforzando; the MIDI files parse with an independent library (mido). Neither has been reviewed by ear
in a finished musical context yet. Python 3.11, 3.12 and 3.13 were tested; the code uses nothing newer than Python 3.7.

License: MIT (see `LICENSE`). The license covers this code and the SFZ definitions it writes, not any WowWee or third-party audio.


## Guitar engine

`paperjamz/guitar_engine.py` models the guitar's playing logic (E-tuned chromatic frets, chord rules, strum, legato, chord lock, bend, three song slots with the mode button, per-hardware default songs, Perfect Play and rhythm mode). See [docs/ENGINE.md](docs/ENGINE.md), which also explains how to play it live (`python -m paperjamz play-gui`). It is a work in progress and not yet verified against the hardware.

* Dump the original bytes of every component (`dump`) and fetch the original app (`fetch-app`): see `docs/DUMP.md`.
