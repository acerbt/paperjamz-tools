# The song editor

    python -m paperjamz editor [--chart FILE | --midi FILE | --beats FILE | --bpm N] [--role guitar|drums] [--audio FILE] [--edit FILE] [--instrument FILE]

A keyboard-and-menu editor in wxPython (needs numpy and wxPython). With no arguments it opens Song settings (Ctrl+Shift+O). **F1** lists every command and its key; the list comes from the same table that builds the menus, so it cannot go out of date. The builder window (`build-gui`) is still there for a form-style setup.

## The model

- The **event list** is the main view: strum cues, chords and played stretches in time order, with the time, bar and beat, kind and detail. The playhead follows the selection.
- The **playhead** is a time on the song's own timeline. Beats are the grid, not list items. Every move says where you landed ("0:02.500, bar 2 beat 1, on the beat; next: strum cue at 0:03.000").
- **Unit length** is the grid: whole, half, quarter (a beat), eighth, sixteenth, 32nd or 64th note, set with Ctrl+Shift+1 to 7. Grid lines are that long from the start of each beat.
- The **fine step** is a percentage of a beat (0.01% up to 400%, default 1%), set with `-` (larger) and `=` (smaller). It can never be finer than **one tick**, the song's own time unit: events are stored in 1/18750 s, so a beat holds `beat length x 18750` ticks (9375 at 120 BPM, 3750 at 300 BPM). The step is rounded to whole ticks and shown as a tick count.
- **Snapping** (F9) applies when you insert. Moves by grid lines always land on grid lines, fine steps and the move-to-playhead command are exact, and tapped cues land exactly where you tapped.
- **Undo and redo** cover every edit. The first chord cannot be deleted or moved (a song starts on a chord).
- Saved edit files are the same text the command line takes with `--edit`, and **Build** runs `compose make` with them.
- The **audio offset** is a build setting, not a chart edit (not undoable). F3/F4 move it by 10 ms, Shift by 100 ms, Ctrl by 1 s; F6 measures it against a reference recording.

## Keys

The movement keys follow the REAPER MIDI editor with OSARA. The playhead keys and the event keys come in pairs: the same key with Ctrl moves the **selected event** by the same amount instead.

| Playhead | Selected event | |
|---|---|---|
| Left, Right | | previous, next event (chord, strum cue, stretch edge) |
| Alt+Shift+Left, Right | Ctrl+Shift+Left, Right | previous, next grid line at the unit length |
| Alt+Left, Right | Ctrl+Left, Right | the fine step |
| PageUp, PageDown | | previous, next bar |
| Ctrl+PageUp, PageDown | | previous, next beat |
| Alt+PageUp, PageDown | | 10 seconds |
| Ctrl+Home, End | | song start, end |
| | Ctrl+Enter | move the selected event exactly to the playhead |

Other keys: `-` and `=` fine step larger or smaller, Ctrl+Shift+1 to 7 unit length, Space play or stop from the playhead, Ctrl+Space a 4-second excerpt, Insert strum cue, Ctrl+Insert chord, Delete, F2 rename chord, Ctrl+U quantize, Ctrl+Alt+Left, Right ripple (move everything from the playhead on by the fine step), F8 tap a cue while playing, Ctrl+G go to a time, Ctrl+P say the position, Ctrl+Z, Ctrl+Y, Ctrl+S, Ctrl+B. **F1** lists all of them.

Plain keys (Left, Right, PageUp, PageDown, Space, `-`, `=`) are caught by the window itself rather than the menu, so they work from the event list; in the Messages box the arrows read the text instead.

## Hearing it

Preview marks (View menu, Ctrl+1 to 4): beat clicks, strum ticks, chord-change tones, audio left and marks right. With a guitar `.pji` in Song settings the strum ticks are the real guitar sound. Stopping leaves the playhead where you started, like a DAW with return-to-start.

## What is not here yet

- Drum songs: you can see and hear the beat grid and line up the audio, but there are no editable events (no tempo editing yet).
- Played stretches (Ctrl+Shift+B, Ctrl+Shift+E) only take effect with guitar-only audio, as on the command line.
- No waveform or note editing; chords are a name at a time.

## Not verified

The window is tested headless (menus, keys listed, list, edits, playback calls with a stand-in player, save, build). Not checked: actual sound output, real key delivery on Windows (the plain-key hook, Insert, and the Ctrl+Alt combinations may be taken by Windows or the screen reader and may need changing; `-` and `=` are plain keys, so on some keyboards `=` may need Shift to reach `+`), how a screen reader reads the list, and speech through accessible_output2 (used only if installed).
