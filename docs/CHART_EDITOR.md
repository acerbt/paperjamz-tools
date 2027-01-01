# The chart editor (in the app)

A section of the desktop app for making or changing the **event track** of one instrument's song: tempo, time signatures, the scale,
guitar chords and strum cues, microphone notes and markers. It opens a downloaded chart, a song made here, or starts empty. You can play
the chart against your own music, save it, and build a song file into `Songs`. **Nothing here has been run on a real instrument.** The
older Python editor (`docs/EDITOR.md`) is separate and unchanged.

## What is established and what is not

Read from the charts and songs themselves (three catalog charts, nine tracks):

* **Guitar** (track id 1): a chord is three channel-0 notes at loudness 127, root first; the old chord's note-offs come at the same
  instant. The scale is channel-1 notes at loudness 127 (the charts used six notes, a blues scale). Charts carry no strum cues and no tempo.
* **Drums** (track id 3): tempo records and time signature records only. Charts carry a tempo record every time the tempo moves.
* **Microphone** (track id 2): the scale as channel-1 notes at 127, melody notes at loudness 85 to 117 on **either** channel, and
  controller records (CC 76, 82, 83, 93) with values 0 or 127.

Reading a chart's guitar or drum track into the editor and writing it back gives **exactly the same records** (tested on the real charts,
apart from one all-notes-off record at the end, which the shipped songs have and the charts lack). Microphone melody notes and
markers also come back exactly; **scale changes inside a microphone track do not**: the original turns single notes on or off at
slightly different moments, and the editor writes each change as a whole new set.

**Not known:** what the microphone's CC 76, 82, 83 and 93 records mean (they are editable as plain markers, nothing more), whether the
guitar needs strum cues in a song that comes from a chart, whether the drums need anything beyond tempo, and how any of this behaves on an
instrument. Changing a chart this way is a guess until someone plays it.

## Using it

1. **Open** a downloaded chart (from the catalog), a song you made, or a saved chart; choose the instrument part; or **Start a new chart**.
2. **Map the tempo** (below), or set a tempo and time signature by hand.
3. Put in chords (guitar) or notes (microphone); listen; fix; save.
4. **Save chart** keeps your work as `Charts\<title> <instrument>.pjchart.json` (a new name every time, nothing overwritten).
   **Build the song** needs your music file; it writes `Songs\<title> - <artist> <instrument>.pjs`, ending where your music ends.

The event list holds everything in time order, each line saying the time, the bar and beat, and what it is. The playhead follows the selection.
Bars and beats come from the tempo and time signatures; **bar 1 starts at the first downbeat** (anything before it is a lead-in). Events keep their
times in seconds when you change the tempo, because the audio does not move.

## Keys (in the event list)

| Key | |
|---|---|
| Up, Down, Left, Right | previous or next event (the playhead goes with it) |
| Page Up, Page Down | previous or next bar |
| Ctrl+Page Up, Ctrl+Page Down | previous or next beat |
| Alt+Shift+Left, Alt+Shift+Right | previous or next grid line (the grid unit box sets the size) |
| Ctrl+Home, Ctrl+End | song start, song end |
| P, Shift+P | move the selected event later, earlier by a grid unit |
| Delete | delete the selected event |
| Enter | go to the new value box |
| Space | play from the playhead, or stop |
| Ctrl+C, Ctrl+V | copy the selected chord, note or cue; paste at the playhead |
| Ctrl+Z, Ctrl+Y | undo, redo |

Every action is also a button. Typing a chord name in the chord box and pressing Enter inserts it at the playhead and moves on by one grid unit.

## Typed input

* **Times:** `2:05.5` (minutes and seconds), `125.5s`, `5` (bar 5), `5.2` (bar 5 beat 2), `5.2.50` (halfway through that beat).
* **Chords:** `C`, `Am`, `F#m7`, `Bb/D`. Only major and minor exist on the instruments, so `7ths`, `sus` and the like become the nearest triad and the
  editor says how many did. Add `high` in the value box for the octave above.
* **Notes:** `C4`, `F#3`, `Bb4` (middle C is C4 = 60) or a number; then length in seconds and loudness 1 to 126.
* **Scale:** a tonic and a preset (`A Minor pentatonic`, `C Major`, `G Blues`, `D Dorian`, `Mixolydian`, `Harmonic minor`, `Natural minor`, `Major pentatonic`) or notes
  (`C D E G A`, or semitones `C 0 2 4 7 9`). Guitar songs shipped with a five-note scale, drums and microphone with seven; both are only defaults.
* **Chord chart text:** `| Am | F | C G | Am |`, or one bar per word; `%` repeats the previous bar, `-` holds the chord, `key=Am` sets the scale. Chords land on the **chart's own
  bars**, so map the tempo first. `tempo=`, `time=` and `cue=` lines are ignored.

## Tempo mapping

* **Beat list (preferred).** [Beat This!](https://github.com/CPJKU/beat_this) (MIT; needs Python and PyTorch) writes a `.beats` file:
  `pip install beat-this`, then `beat_this song.mp3 -o song.beats`. Its README does not spell out the file's columns, so the reader accepts
  one beat time per line in seconds, optionally followed by the beat's number in its bar (1 = downbeat), separated by tabs, spaces or commas;
  headers are skipped. If yours differs, send me a few lines. With beat numbers the bars and meter follow the tracker; without them every N
  beats (box) start a bar, counted from the beat number you give.
* **Fitting.** Constant-tempo stretches are drawn between beats, each starting exactly on a beat, and a stretch is kept while every beat in it is within
  the tolerance (default 40 ms, bigger than Beat This!'s 20 ms frames) of an even grid. Lower tolerance gives more tempo changes. One odd bar in the
  numbering is treated as a tracker slip. **This fitting is my own**; the original converter's tempo events (38 in one chart) were made by something
  unknown.
* **Rough estimate (no Beat This!).** An onset curve, an autocorrelation for the tempo (preferring the faster of a tempo and its half), and dynamic
  programming for the beats. Tested on synthetic click tracks at 76 to 170 BPM (tempo within 2 BPM, nearly every beat within 40 ms) and a change of tempo;
  **not tested on real music**, where it will often be wrong about half or double speed and where the downbeat is simply the first beat. Use the tempo
  range boxes to limit it, and always listen with the clicks on.

## Copy, paste, sections

Copies are kept in **beats**, not seconds, so a chorus saved in a 120 BPM part lands on the beat in a 90 BPM part. Save bars (from, to) as a named
section, copy bars, paste at the playhead, or drop a section in; **lay out** a list such as `Verse, Chorus, Verse, Chorus` end to end from the playhead.
"Replace what is already there" clears the same kinds of events in the stretch first. Sections live inside the saved chart. Guitar sections hold chords and
cues, microphone sections notes and markers; tempo, time signatures and scale are not copied.

## Listening

Play makes clicks (accented on beat 1), chord tones, cue ticks and melody notes from the chart, and your music if you loaded it, all through the
browser's own sound. The audio offset box shifts the music against the chart the same way it does when a song is built (positive delays the music,
negative delays the chart). It is the chart's timing, not the instrument's.

## Free tab and chord libraries

Not built in, on purpose: chord and tab sites are copyrighted and their terms generally forbid scraping, the chords are often wrong or in another key,
and matching a sheet to a particular recording's timing is the hard part anyway. What the editor accepts instead: chord text you type or paste (above)
and, later if wanted, MIDI files you already have (the Python `compose` tool reads them today). This is not legal advice.

## Limits

One stream of audio at 18,750 Hz (a long song takes two slots); no two-stream guitar songs yet; no tempo editing for events already placed (they keep
their seconds); the window is tested headless with a simulated library, and the C# host change for `Charts\*.pjchart.json` needs nothing new (the file
name fits the existing rule).


## Reviewing the beats before they change the chart

"Load this beat list to review" and "Estimate from my music, to review" no longer touch the chart. They fill the list under "Beats under review", with a report (beat count, BPM and its range, beats to a bar, first downbeat, uneven gaps). Fix the list, then press "Apply these beats to the chart" (one undo step in the chart). "Discard them" throws the list away.

Fixes, each with its own undo ("Undo the last beat change"):

- Halve / Double the tempo: the detector chose the wrong metrical level. Halving keeps every second beat from the first downbeat; doubling adds a beat halfway between each pair.
- Repair skipped and doubled beats: fills a gap of two or more beats evenly, drops a beat closer than 55 percent of the usual spacing (never a bar start).
- Beats to a bar: re-marks bar starts every N beats from the first downbeat (2 to 12; needed for 6/8, 5/4 and the like).
- Make the selected beat the start of bar 1; start or end a bar at the selected beat; delete a beat; add a beat at the playhead; move the selected beat 10 ms earlier or later.
- Snap beats to sounds in my music: each beat moves to the strongest sound onset within 30 ms (needs the music file chosen in Listen).
- Listen to the beats: clicks on every beat, a higher click on bar starts, from the selected beat (with your music if "with music" is on).

Tempo changes to make when applying: follow the music (stretches of steady tempo, the default), one tempo per bar, a tempo for every beat, or one tempo for the whole song (a least-squares fit).

The design (analyse, report, review, apply; half/double; meter override; snapping) follows what REAPER's beat-mapping tools do. ReaWarp is GPL-3.0-or-later and this repository is MIT, so none of its code was read or used; only the ideas its README describes.


## The editor is its own workspace, laid out like a DAW (keyboard)

"Open the chart editor" opens a full-window workspace and makes the rest of the page inert (out of the tab order and the screen reader's reach). The workspace is one **arrange view**: the events list, which is the keyboard area where all the editing keys work, with the playhead position and the status line. Everything else is a dialog that one key opens from the arrange view. Dialogs are native modal `<dialog>` elements: focus stays inside, Tab cycles inside, Escape closes, and focus returns to the events list. Nothing is left in the tab order except the list.

| Key in the arrange view | Dialog |
|---|---|
| O | Open or start a chart |
| G | Go to a time or bar, and the grid unit |
| I | Put chords, strum cues, notes and markers in at the playhead (Enter inserts and moves on, so you can type a run of chords and press Escape at the end) |
| Enter | The selected event's time and value |
| T | Tempo, time signature and scale at the playhead |
| S | Copy, paste and sections |
| C | Chords from text |
| M | Tempo from the music (beat list file, estimate) |
| B | Beat This (install, find the beats) |
| R | Beats under review (fix, listen, apply) |
| L | Listen (your music file, offset, what to play) |
| F | Save, build the song, close the editor |
| F1 | The key list |

Letters are commands only while the events list has focus, so typing in a dialog is never taken as a command. F9 plays or stops from anywhere in the workspace. Escape in the arrange view closes the editor; the chart stays in memory if you reopen it. The editing keys in the arrange view are unchanged (Up/Down or Left/Right between events, Page Up/Down by bars, Control+Page Up/Down by beats, Space to play, Delete, P to move, Control+C/V/Z/Y).

Not verified in the real window: how the native webview treats showModal's focus handling and F1 (some webviews show their own help on F1; the page cancels it). Tested only with a simulated page.

## Beat This, installed and run from the app

The Beat This dialog (key B) asks the host (`host/PaperJamz.Host/BeatThis.cs`) to do the work; nothing runs until you press its button.

1. **Install** (one press, several minutes): the host uses `uv` (found on the PATH, or on Windows downloaded once from github.com/astral-sh/uv and checked against the SHA-256 published beside it) to make a private Python 3.12 and a private environment in `Paper Jamz\BeatThis`, then installs PyTorch and the `beat-this` package from PyPI. Choose **CPU** (about 350 MB) or **GPU** (`uv --torch-backend=auto`, picks the build for the installed NVIDIA driver; about 2.5 GB). The dialog recommends the GPU build only if `nvidia-smi` reports an NVIDIA GPU. After a GPU install the host checks that PyTorch can really use the GPU; if not, the install fails and says so. It never quietly becomes a CPU install. All sizes are approximate.
2. **Find the beats**: your music (chosen in Listen) is written as a mono 22050 Hz WAV to `Paper Jamz\Analysis`, Beat This runs on exactly the processor chosen at install, the WAV is deleted, and the `.beats` file it wrote is read into the Beats under review dialog (key R). The first run downloads the model (about 80 MB) from the Beat This authors' server, into the private folder.
3. If anything fails, the dialog shows the step and the last lines of output; the chart and the review list are untouched. "Cancel the running job" stops the process.

`--offline` refuses the install and the first analysis. The private folder can be deleted to remove everything.

Licensing: the Beat This code and `beat-this` package are MIT. The licence of the trained model file is stated differently by different sources (see above); nothing is shipped with this program, it is downloaded by you from the original source.

Not tested on a real machine: the C# host code was not compiled or run where it was written (no .NET there), so the install and run steps are untried. The page side and a simulated host are covered by tests. The `.beats` file is assumed to be one beat per line, time first and an optional beat number after it; that is unverified against real Beat This output.
