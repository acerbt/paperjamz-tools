# The song editor

    python -m paperjamz editor [--chart FILE | --midi FILE | --beats FILE | --bpm N] [--role guitar|drums] [--audio FILE] [--edit FILE] [--instrument FILE]

A keyboard-and-menu editor in wxPython (needs numpy and wxPython). With no arguments it opens Song settings (Ctrl+Shift+O). **F1** lists every command and its key; the list comes from the same table that builds the menus, so it cannot go out of date. The builder window (`build-gui`) is still there for a form-style setup.

## The model

- The **event list** is the main view: strum cues, chords and played stretches in time order, with the time, bar and beat, kind and detail. The playhead follows the selection.
- The **playhead** is a time on the song's own timeline. Beats are the grid, not list items: move by beat, bar, event, 10 s or to a typed time, and the editor says where you are ("0:02.500, bar 2 beat 1, on the beat; next: strum cue at 0:03.000").
- **Snapping** (F9 cycles off, beat, half beat, quarter beat) applies to inserting, moving by a grid step and Quantize. Nudges in milliseconds are always exact, and tapped cues are put exactly where you tapped; quantize them afterwards if you want.
- **Undo and redo** cover every edit. The first chord cannot be deleted or moved (a song starts on a chord).
- Saved edit files are the same text the command line takes with `--edit`, and **Build** runs `compose make` with them, so the .pjs is the song the editor showed.
- The **audio offset** is a build setting, not a chart edit (not undoable; shown by "Say the position" and in the messages). F3/F4 move it by 10 ms, Shift by 100 ms, Ctrl by 1 s; F6 measures it against a reference recording.

## Keys (the main ones)

| | |
|---|---|
| Space / Ctrl+Space | play or stop from the playhead / play a 4-second excerpt starting 1 s before it |
| Ctrl+Left, Right | previous, next beat (Ctrl+Shift: bar; Ctrl+Up, Down: previous, next event) |
| Insert / Ctrl+Insert | strum cue / chord at the playhead |
| Alt+Left, Right | move the selected event 10 ms (Alt+Shift: 100 ms; Ctrl+Alt: one grid step) |
| F8 | while playing: add a strum cue where the music is now (Ctrl+F8 sets your tap latency) |
| Ctrl+Z, Ctrl+Y | undo, redo |
| Ctrl+S, Ctrl+B | save the edit file, build the song |

## Hearing it

Preview marks (View menu, Ctrl+1 to 4): beat clicks, strum ticks, chord-change tones, audio left and marks right. With a guitar `.pji` in Song settings the strum ticks are the real guitar sound. Stopping returns nothing: the playhead stays where you started, like a DAW with return-to-start.

## What is not here yet

- Drum songs: you can see and hear the beat grid and line up the audio, but there are no editable events (no tempo editing yet).
- Played stretches (Ctrl+Shift+B, Ctrl+Shift+E) only take effect with guitar-only audio, as on the command line.
- No waveform or note editing; chords are a name at a time.

## Not verified

The window is tested headless (menus, keys listed, list, edits, playback calls with a stand-in player, save, build). Not checked: actual sound output, real key delivery on Windows (Insert, Space, Ctrl+Alt combinations may be taken by Windows or the screen reader and may need changing), how a screen reader reads the list, and speech through accessible_output2 (used only if installed).
