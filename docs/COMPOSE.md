# Making song events: MIDI, chord charts, beat lists

`paperjamz compose` turns a MIDI file, a typed chord chart or a list of beat times into the **event track** of a guitar
or drum song, shows you what the guitar engine will do with it, and can wrap it with audio into a `.pjs`.
**Nothing built here has been run on real hardware yet.** What *has* been checked: the records it writes are the same
records the shipped songs contain (below), and a song made by the original app's converter, with no events at all,
plays on a real guitar.

## Quick tour (Windows cmd)

```
python -m paperjamz compose tracks song.mid
python -m paperjamz compose make --midi song.mid --chords 2 --key auto --lines 40
python -m paperjamz compose make --midi song.mid --audio song.mp3 --title "My Song" --artist "Me" -o MySong_guitar.pjs
python -m paperjamz compose make --chart chords.txt --audio song.wav -o Chart_guitar.pjs
python -m paperjamz compose make --role drums --beats beats.txt --audio song.mp3 -o MySong_drums.pjs
python -m paperjamz compose make --role drums --bpm 128 --audio song.mp3 -o MySong_drums.pjs
python -m paperjamz compose preview MySong_guitar.pjs --instrument acoustic.pji --wav preview.wav
```

Every `make` prints a plain-text readout first: tempo, length, key, every chord with its time, then what the engine
would play (which chord, which recording row, down or up) and any approximations. Audio is optional for the readout and
needed only for `-o`. Audio goes through ffmpeg when it is installed (any format, proper resampling); without it 16-bit
WAV files are read directly. The song audio is stored as mono 18,750 Hz IMA ADPCM in 256-byte frames, as the shipped
songs are. Encoding is pure Python and takes a few seconds per minute of audio.

## Inputs

**MIDI** (`--midi`): format 0, 1 and 2, running status, SysEx, RIFF-wrapped `.rmi`, SMPTE time division, tempo maps
(every tempo change is kept and the timing follows it), time and key signatures. Text events are decoded as UTF-8,
then Windows-1252, then Latin-1. `compose tracks` lists each track with its channels, note range and the average number
of simultaneous notes, with a guess at its job. Sources are written `2` (track 2), `2/1` (track 2, channel 1) or `*/10`
(channel 10 anywhere); numbers count from 1.

* Chords (guitar): `--chords SRC` (repeatable); default the track with the most simultaneous notes. The file is cut into
  cells of `--step` quarter notes (default 1); each cell's notes, weighted by length, loudness and bass, are matched to the
  nearest major or minor triad. Sevenths, power chords, suspensions and the like are mapped to the nearest triad and
  **reported as approximate**, because the instruments only have major and minor chord recordings. `--min-cells N` merges
  a chord shorter than N cells that sits between two equal neighbours.
* Key: `--key auto` uses the file's key signature if it has one, else detects it from the notes
  (Krumhansl-Kessler). The key only decides which notes Notes mode offers. `--key Am`, `--key none`.
* Strum cues (CC 85): `--cues auto|none|grid|onsets|cc`. `auto` copies CC 85 from the file if present, else uses
  the onsets of `--rhythm SRC`, else writes none. The shipped songs have cues **only when they have a separate guitar
  audio track** (all two-stream guitar songs do, no one-stream song does), so a normal single-audio song gets none.

**Chord chart** (`--chart FILE`): plain text, no MIDI needed.

```
tempo=96
key=Am
| Am | F | C G | Am |
Em7 % Dm -
```

With `|`, the chords between bars share that bar. Without `|`, every word is one bar. `%` repeats the previous bar, `-`
(or `x`) holds the previous chord. `tempo=`, `time=3/4`, `key=` and `cue=BEATS` lines may appear anywhere, so tempo and
meter can change mid-song.

**Beat list** (`--beats FILE`, drums): one beat time in seconds per line (first column; other text is ignored). The tempo
map follows the beats: a new tempo event is written only when the tempo moves by more than 0.75 BPM. This is the hook
for a beat tracker such as Beat This!; run the tracker, save the beat times, feed them here.

## What gets written (verified against the 10 shipped guitar songs)

All ten shipped guitar songs can be read into a Score and written back **record for record** apart from the
all-notes-off records (this is a test, `test_every_shipped_guitar_song_regenerates_record_for_record`, run with
`PJ_DATA` set). The conventions:

* Tempo: `FF 51 03 tt` then `(tt tt 00 00)`, at time 0 and at each change.
* Guitar chords: three channel-0 notes at velocity 127 (root, third, fifth; third 3 = minor, 4 = major), root first;
  the previous chord's note-offs come at the same instant, before the note-ons. Roots sit in 52..63 by default; the
  shipped songs go up to 66 when the melody climbs (`Chord.shift` is one octave per step).
* Strum cue: `B0 55 00`, written before the note-offs of its instant.
* Key: channel-1 notes at velocity 127 at the start (and at each key change), note-offs at the end. Guitar: five notes
  (pentatonic) counted up from the tonic, **minor-key songs use the minor pentatonic from the minor tonic**
  (ImBored: G A# C D F). The tonic sits in 60..71. Drums and microphone: seven notes, though one shipped drum song
  (KungFuYu) uses the five-note set. Key data is optional (ImBored's drum song has none).
* Drums: tempo, the time signature record (`FF 58 04 nn`, then `dd 18 08 00`), the key, nothing else. The kit plays its
  own grooves at the song's tempo.
* End: `B0 7B` (guitar) or `B1 7B` (drums). The shipped songs differ here, so this is a choice.

**Unexplained, optional:** 5 of the 10 shipped guitar songs and 3 drum songs carry a `B1 7B` (all notes off, channel 1)
exactly **3.25 beats after the start**; the others do not. It is not written by default; set `Score.ch1_reset =
compose.ch1_reset_after(score)` to write it. Whether the hardware cares is a question for the real device.

**Not decided by evidence:** whether a chord change must sit on a strum cue (in the shipped songs about half do not);
how strum cues are used beyond Perfect Play (there they are markers: see ENGINE.md); whether a guitar song may carry a time signature record (one shipped song does).

## The engine preview

`preview.py` reads the records back with the same functions that read shipped songs, builds a `SongGuide`, and runs the
real `GuitarEngine` in rhythm mode (chords mode, Perfect Play off) with a scripted strummer (`--strum cues|chords|beats|eighths|auto`).
The report lists each strum's time, chord, direction and recording row, notes strums that follow a chord change legato,
and shows how long a new chord waits for its first strum. With `--instrument X.pji --wav out.wav` it mixes the engine's
commands through the instrument. For drums it loops one of the kit's grooves across the song following the tempo map
(add `--metronome`). The song's own audio and the guitar track (Perfect Play) are not rendered.

## Songs with a guitar track (Perfect Play), and stems

`--audio` is the backing track **without** guitar, `--guitar-audio` is the guitar part alone (same length); together
they become the two streams the shipped Perfect Play songs have (stream 0 backing, stream 1 guitar). The shipped
two-stream songs store both at **9,375 Hz**, and a 216-second song at 9,375 Hz twice is about 2.05 MB, inside one song
slot (2,293,760 bytes), where 18,750 Hz plus 9,375 Hz would not fit. `--rate` overrides the default. A two-stream song
needs strum cues; the usual source is the real guitar part of a multitrack chart: `--rhythm SRC --cues onsets` turns the
note onsets of that track into cues. `compose make` prints how much of a slot the file uses.

Chord symbols written into a MIDI file as text, marker or lyric events (`C`, `Am7`, `[chrd0 F#m]`, `Bb/D`) can be used
directly with `--chords text`. Use `compose tracks` first to see what a multitrack file holds. Tracks that carry
button gems instead of pitches (the plain guitar part of a rhythm game chart) are useful for cues, not for chords.

You supply the audio and MIDI. Nothing in this repository contains or produces anyone's recordings or charts, and the tools
do not read protected or encrypted game archives; start from ordinary audio files and a MIDI file you are entitled to use.

## Rock Band style charts (notes.mid)

`compose tracks notes.mid` recognises a Rock Band / Clone Hero chart (tracks named `PART GUITAR`, `PART REAL_GUITAR`,
`EVENTS`...) and lists each part with its difficulties and gem counts. The conventions are the community-documented
ones (thenathannator.github.io/GuitarGame_ChartFormats), written into `rbchart.py` with their source.

* **Strum cues** (`--cues rb`): the gems of one track at one difficulty (`--rb-track "PART GUITAR"`, default;
  `--difficulty easy|medium|hard|expert`, default expert). `--rb-which strums` (default) keeps only the gems a player must
  strum: hammer-ons and pull-offs (a single new-lane note within resolution/3 + 1 ticks of the previous gem, or one forced
  by the force-HOPO note) and tap notes are skipped, and a force-strum note turns a hammer-on back into a strum.
  `gems` uses every note, `chords` only the chords. A lower difficulty gives fewer cues.
  One rule is assumed because the documentation is silent: a single note right after a chord is a hammer-on only when its
  lane is not part of that chord.
* **Chords**: the five-button part has no pitches. Use `--chords pro` to read a Pro Guitar track (`PART REAL_GUITAR`,
  string notes with the fret in the velocity, standard tuning) at the same difficulty, `--chords text` if the file carries
  chord symbols as text, or a typed chart. Without one of these, `compose` stops and says so instead of guessing.
* The chart's `[end]` event sets the song length; `--offset SECONDS` moves chords and cues when the audio does not start
  where the MIDI does (a trimmed stem, a `delay` in song.ini).

```
python -m paperjamz compose tracks notes.mid
python -m paperjamz compose make --midi notes.mid --chords pro --cues rb --difficulty hard --audio backing.wav --guitar-audio guitar.wav --title "Song" -o Song_guitar.pjs
```

## Lead / rhythm songs: editing chords and choosing what the player plays

A chart is not always what the player should get. When a song swaps between lead and rhythm guitar, the part the player
is not playing has to stay in the backing audio. Two options make this a text-file job:

```
python -m paperjamz compose make --midi notes.mid --chords pro --cues rb --save-edit song_edit.txt
(edit song_edit.txt)
python -m paperjamz compose make --midi notes.mid --chords pro --cues rb --edit song_edit.txt --audio backing.wav --guitar-audio guitar.wav --title "Song" -o Song_guitar.pjs
```

The edit file lists `chord T NAME` and `cue T` lines (any chord line replaces all chords, any cue line replaces all cues),
`end T`, and `play A - B` stretches (times are seconds or m:ss.sss). With play stretches the guitar stem goes into the
guitar stream **only inside them** and into the backing stream everywhere else, with a 30 ms crossfade at each edge, and
strum cues outside them are dropped. `--audio` is the backing track without that guitar, `--guitar-audio` is the whole
guitar stem (lead and rhythm together). Chords outside the played stretches are kept, so strumming there still
sounds right. Not tested on hardware: whether the guitar is happy with long silent stretches in its guitar stream.

### Several stems (Rock Band multitrack convention)

In a multitrack song the guitar stem holds only the part the chart follows. When the chart goes from rhythm to a solo
(or the other way), the part you are not playing is in the song stem. To let Perfect Play follow several parts, give
each part its own stem and its own stretches; `--audio` and `--guitar-audio` can be repeated:

```
python -m paperjamz compose make --midi notes.mid --chords pro --cues rb ^
  --audio song.opus --audio drums.opus --audio bass.opus ^
  --guitar-audio rhythm.opus@0:00-1:10,2:20-3:30 --guitar-audio lead.opus@1:10-2:20#-1 ^
  --title "Song" -o Song_guitar.pjs
```

`PATH[@A-B,C-D][#dB]`: with `@` the stem is Perfect Play only in those stretches and is mixed into the backing
elsewhere (so nothing is lost); `#-3` is a gain in dB. A guitar stem without `@` is Perfect Play throughout (or in the
edit file's `play` stretches). `--audio` stems are summed (gain only). Sums are turned down together only if they would
clip, and the readout says so. Opus, ogg, mp3 and so on need ffmpeg; without it only 16-bit WAV is read. The
song's total stays two streams, so the size estimate does not change with the number of stems.

## Not done yet

* The microphone's events (the CC 76 / 82 / 83 / 93 pairs and the melody notes) are not understood well enough to write.
* A song longer than one slot (the shipped song that big spans two) is built but the slot placement is not worked out.
* The original converter's exact resampler and gain are unknown (docs/DEVICE.md); audio is converted with ffmpeg here.
* No sending to a device: the DFU probe is read-only by design.


## Using a different recording (FLAC, another master, different silence)

`--audio` takes anything ffmpeg can read, FLAC included (install ffmpeg first; on Windows: `winget install Gyan.FFmpeg`, then open a new Command Prompt). Without ffmpeg only 16-bit WAV is read, and the error says so.

What FLAC changes: the source is cleaner, because it skips the lossy-codec step before the tool's own conversion. What it does not change: the guitar plays 18,750 Hz mono IMA ADPCM, so the sound on the device is the same quality class either way.

A chart is made against one particular recording. Another copy of the song may start earlier or later. Measure the difference:

    paperjamz align OLD_RECORDING NEW.flac

It prints how much later (+) or earlier (-) the music is in the new file, how sure it is, and which option to use:

- `--audio-offset S` moves the audio (positive: silence is put in front; negative: that much is cut from the start). Use this to keep an existing chart.
- `--offset S` moves the chords and cues instead and leaves the audio alone.

It reads the first 45 s by default and checks the last 30 s: if the two recordings drift apart (different speed, or an edit), it says so, and no single offset will fit. Two different mixes can differ by more than a shift, so listen to the start before trusting it. Not tested on real songs, only on synthetic signals and a generated 24-bit 96 kHz FLAC.


## The builder window

    python -m paperjamz build-gui [--audio FILE] [--midi FILE]

The same builder with no switches to remember (needs numpy and wxPython). Pages: **Song** (instrument, where the music comes from, tempo, key, title, artist), **Chords and cues**, **Audio** (audio file, optional guitar-only stems, a reference recording), **Preview and align**, **Build**. What it reports appears in the box at the bottom.

**Preview and align** is for hearing whether the chart and the audio agree before building:

- *Drums:* beat clicks on every quarter note of the tempo map, the first beat of each bar higher.
- *Guitar:* a plucked tone at each strum cue, and a low tone at chord changes; or the real guitar sound if you give a guitar `.pji`.
- *Split ears* puts the audio in the left ear and the chart's marks in the right, which makes a small gap easy to hear.
- *Audio offset* moves the audio against the chart (positive puts silence in front, negative cuts from the start). Buttons nudge it by 1 s, 100 ms or 10 ms either way. *Measure audio offset against the reference* sets it automatically from a recording the chart was made against (see `align`); play a preview afterwards, it is a measurement, not a guarantee.
- *Start at* and *Play for* let you check any stretch, such as the middle of the song, without rendering all of it. *Save preview as WAV* keeps what you heard.

*Build the song* runs `compose make` with the same settings, so the window and the command line cannot disagree; *Read the song* shows the report without writing, and *Save an edit file* writes the editable chords and cues. For drum songs the audio offset is what lines the grid up, because a constant tempo starts at time 0.

Limits: the preview is the chart's timing, not the device. Not tried on the guitar, and the window is tested only headless here.

Also fixed in this change: `--offset` was ignored for chord charts, beat files and constant tempo (it only worked with MIDI); it now moves chords and cues for those too.
