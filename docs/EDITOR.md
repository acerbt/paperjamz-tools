# The song editor

    python -m paperjamz editor [--chart FILE | --midi FILE | --beats FILE | --bpm N] [--role guitar|drums] [--audio FILE] [--edit FILE] [--instrument FILE]

A keyboard-and-menu editor in wxPython (needs numpy and wxPython). With no arguments it opens Song settings (Ctrl+Shift+O). **F1** lists every command and its key; the list comes from the same table that builds the menus, so it cannot go out of date. The builder window (`build-gui`) is still there for a form-style setup.

## The model

- The **event list** is the main view: strum cues, chords and played stretches in time order, with the time, bar and beat, kind and detail. The playhead follows the selection.
- The **playhead** is a time on the song's own timeline. Beats are the grid, not list items. Every move says where you landed ("0:02.500, bar 2 beat 1, on the beat; next: strum cue at 0:03.000").
- **Unit length** is the grid (see Keys).
- The **fine step** is a percentage of a beat (0.01% up to 400%, default 1%), set with `-` (larger) and `=` (smaller). It can never be finer than **one tick**, the song's own time unit: events are stored in 1/18750 s, so a beat holds `beat length x 18750` ticks (9375 at 120 BPM, 3750 at 300 BPM). The step is rounded to whole ticks and shown as a tick count.
- **Snapping** (F9) applies when you insert (cues, chords). Moves by grid lines always land on grid lines, fine steps and the move-to-playhead command are exact, and tapped cues land exactly where you tapped.
- **Undo and redo** cover every edit. The first chord cannot be deleted or moved (a song starts on a chord).
- Saved edit files are the same text the command line takes with `--edit`, and **Build** runs `compose make` with them.
- The **audio offset** is a build setting, not a chart edit (not undoable). F3/F4 move it by 10 ms, Shift by 100 ms, Ctrl by 1 s; F6 measures it against a reference recording.

## Keys

The event keys follow the REAPER MIDI editor. Keys without Ctrl are caught by the window itself, so they work from the event list; Ctrl keys and F keys are menu accelerators. **F1** lists everything.

**Moving the playhead**

| Key | |
|---|---|
| Left, Right | previous, next event (chord, strum cue, stretch edge) |
| Alt+Shift+Left, Right | previous, next grid line at the unit length |
| Alt+Left, Right | the fine step (a percentage of a beat) |
| `-`, `=` | fine step larger, smaller (down to one tick) |
| PageUp, PageDown | previous, next bar |
| Ctrl+PageUp, Ctrl+PageDown | previous, next beat |
| Alt+PageUp, Alt+PageDown | 10 seconds |
| Ctrl+Home, Ctrl+End, Ctrl+G, Ctrl+P | start, end, go to a time, say the position |

**Moving the selected event**

| Key | |
|---|---|
| P, Shift+P (numpad 6, numpad 4 with Num Lock on) | later, earlier by a grid unit, onto the grid line |
| Alt+P, Alt+Shift+P (Alt+numpad 6, Alt+numpad 4) | later, earlier by the fine step ("by pixel") |
| Ctrl+Enter | exactly to the playhead |

**The unit length (the grid)**, Ctrl+Shift+1 to 9 and 0, REAPER's default order: whole, half, 32nd, quarter, quarter triplet, 16th, 16th triplet, 8th, 8th triplet, 32nd triplet. Lines are multiples of the unit counted in quarter notes from the start of the song, so a triplet grid repeats every few beats. F9 turns snapping on or off.

**Chords.** The window shows three read-only fields under the list: the playhead (time, bar and beat), the **chord in effect at the playhead** with its key and type and the song's key ("Am: A minor, fret 5; song key A minor"), and the **chord to insert**. The list's Detail column gives the same for each chord, so you can read chords without opening properties.

| Key | |
|---|---|
| Alt+Up, Alt+Down | the chord to insert: next root up, down (open string, then frets 1 to 14) |
| Q | the chord to insert: major or minor |
| I | insert that chord at the playhead |
| Shift+I | insert it, then move the playhead on by the unit length |
| Alt+Shift+Up, Down, Shift+Q | change the selected chord's root, type in place |
| Ctrl+Insert, F2 | insert, rename by typed name |

Selecting a chord in the list copies it into "chord to insert", so Alt+Up from a chord starts at that chord.

**Properties.** Enter opens the selected event's properties: its time in bars.beats.percent (`3.2.50` is bar 3, beat 2, halfway through), minutes:seconds.milliseconds, hours:minutes:seconds:frames (30 per second) or song ticks; for a chord also its root and type. Changing the format re-shows the same time. It is one undo step.

**Other.** Insert (Shift+Insert, then move on) strum cue; Delete; Space play or stop; Ctrl+Space a 4-second excerpt; F8 tap a cue while playing; Ctrl+Alt+Left, Right ripple (everything from the playhead on moves by the fine step); Ctrl+Z, Ctrl+Y, Ctrl+S, Ctrl+B; Ctrl+1 to 4 what you hear; F3 to F6 the audio offset.

## Hearing it

Preview marks (View menu, Ctrl+1 to 4): beat clicks, strum ticks, chord-change tones, audio left and marks right. With a guitar `.pji` in Song settings the strum ticks are the real guitar sound. Stopping leaves the playhead where you started, like a DAW with return-to-start.

## Chord limits

The song format holds major and minor chords on roots from the open string to fret 14 (chord rows 52 to 66; rows above 63 are the higher voicing). So the root list stops at fret 14, not 15: the guitar engine has 14 fret keys, and a 15th position would be the open string. Other chord types (7ths and so on) are not in the format, and a name such as F#m7 is stored as the nearest major or minor chord. The edit file records the higher voicing as `chord 0:09.500 F#m up 1`.

## What is not here yet

- Drum songs: you can see and hear the beat grid and line up the audio, but there are no editable events (no tempo editing yet).
- Played stretches (Ctrl+Shift+B, Ctrl+Shift+E) only take effect with guitar-only audio, as on the command line.
- No waveform or note editing; chords are a name at a time.

## Not verified

The window is tested headless (menus, keys, key hook, properties dialog, list, edits, playback calls with a stand-in player, save, build). Not checked: actual sound output, real key delivery on Windows (the key hook, Insert, Alt+numpad (Windows may treat it as an Alt code entry) and the Ctrl+Alt combinations may be taken by Windows or the screen reader and may need changing; `-` and `=` are plain keys, so on some keyboards `=` may need Shift to reach `+`), how a screen reader reads the list, and speech through accessible_output2 (used only if installed).
