# Batch export

`python -m paperjamz export-all "Paper Jamz" -o export` (the first argument can also be the official installer or an archive, see the README; or **File > Export everything open** in the GUI) writes:

```
export/songs/<song>/<song>_guitar.mid, _microphone.mid, _drums.mid     one folder per song: the MIDI
export/songs/<song>/audio/<song>_guitar_backing_track.flac, ...        and the recordings (FLAC by default)
export/instruments/<instrument>/<instrument>.sfz + samples/*.wav       one folder per instrument (see SFZ.md)
export/instruments/<kit>/grooves/metronome.mid                         drum kits only:
export/instruments/<kit>/grooves/groove_1.mid ... groove_4.mid           each groove and
export/instruments/<kit>/grooves/groove_1_fill_1.mid, _fill_2.mid ...   each fill is its own file
```

## Choosing what to export

The GUI asks first, in a small dialog: **instruments** (with or without their sample WAVs), **songs**, and under songs the
**MIDI files** and the **audio format** (FLAC, WAV or none). The choices are remembered until you close the program. On the
command line:

| Option | Effect |
|---|---|
| `--no-instruments` | songs only |
| `--no-songs` | instruments only |
| `--no-midi` | songs: skip the MIDI files |
| `--song-audio flac` / `wav` / `none` | songs: format of the recordings (default `flac`) |
| `--no-samples` | instruments: write only the `.sfz` files (the sample names are fixed, so anyone can drop their own export of the samples next to them) |

plus the SFZ options (`--poly`, `--release`, `--flat-notes`, `--no-hat-choke`, see SFZ.md). A single file's streams can be
written with `python -m paperjamz extract FILE -o DIR --format flac` (or `wav`, the default there).

## Song audio

Each song part holds one or two streams: a guitar part has the **backing track (no guitar)** and the **guitar track**, or a single
**guitar mix** in three songs; microphone and drum parts have one **full mix**. They are decoded losslessly from the IMA ADPCM data
at their stored rate (9375 Hz for guitar parts, 18750 Hz for the others, mono, 16 bit). Both formats hold exactly the same samples.

* **FLAC** is the default: about 80 to 85 % of the WAV's size here (the decoded ADPCM is fairly noisy, so there is not much to
  squeeze), with title, artist, album and a description of the stream as tags. The encoder is built in
  (`paperjamz/flac.py`, no library needed). With numpy installed a song stream encodes in well under a second; without it the same
  code runs in plain Python and writes identical files, about 8 times slower (several minutes for all 36 streams).
* **WAV** needs nothing and is the format to use if some other tool cannot read FLAC.

The songs are licensed music: keep the exported audio for your own use.

## Song MIDI (format 1, 960 ticks per quarter)

Everything in the event track is kept, converted from the file's 1/18750 s time base through the song's own tempo, so
nothing is quantised or invented. Track 0 holds the title, artist, tempo and time signature (some songs).

| Song | Track | Contents |
|---|---|---|
| guitar | Chords (channel 1) | Each note group is a chord, root first; 3 semitones to the next note = minor, 4 = major. A text label ("E", "Am") is added at every chord. CC85 = strum cue. CC123 = all notes off. |
| guitar | Key data (channel 2) | The 5-note pentatonic scale that Perfect Play off uses; changes at key changes. |
| microphone | Melody (channel 1) | Channel 0 notes (inferred melody). CC76/82/83/93 pairs are kept but their meaning is unknown. |
| microphone | Key data (channel 2) | The 7-note scale. |
| drums | Key data only | Drum songs hold no per-hit events, only tempo and key data. Songs with no events at all get no file. |

Microphone songs carry **no tempo**; the MIDI says 120 BPM as a placeholder while keeping every event at its correct time in seconds.

## Kit grooves MIDI

`instruments/<kit>/grooves/` has 13 single-track (format 0) files per kit: `metronome.mid`, `groove_1.mid` ... `groove_4.mid`
(2 bars, made to loop) and `groove_N_fill_1.mid` / `groove_N_fill_2.mid` (the two fill buttons on the drum set [ears]).
Channel 10 General MIDI notes exactly as stored, 960 ticks per quarter (inferred). The metronome uses note 2 (accent) and
note 3 (tick), the kit's shorter OFF-style click. Fill events are exported as stored: a fill starts anywhere from beat 1 to beat 4 of its
bar, and in 67 of the 72 fills the last real hit lands exactly on the next downbeat (tick 3840). Each file ends exactly at the
part's length (7680 ticks for a groove, 3840 for a fill) so it loops cleanly. Tempo is a 120 BPM placeholder because the device
syncs grooves to the song.
