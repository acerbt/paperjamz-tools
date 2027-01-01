# SFZ export

`python -m paperjamz export-sfz "Paper Jamz/instruments" -o sfz_out` writes, for every `.pji`, a folder `<name>/` holding `<name>.sfz` and a `samples/` folder
of decoded WAVs (guitar-type instruments and drum kits). In the GUI: **File > Export as SFZ**.
Samples keep their native rate (9375 Hz guitar, 18750 Hz drums); the player resamples. Pitches come from the file's own
mapping table (`pitch_keycenter` plus `tune` reproduce each stored 16.16 ratio). Tested by parsing the output and checking
every region against the table; **not yet checked in a real SFZ player** (sfizz, Sforzando) by ear.

## Guitar-type instruments (monophonic, one note per key 40-99)

Key switches sit below the playable range:

| Key | MIDI | Articulation |
|---|---|---|
| C1 | 24 | Notes (default) |
| C#1 | 25 | Notes, palm-muted |
| D1 | 26 | Major chords, alternating strum 1 / strum 2 |
| D#1 / E1 | 27 / 28 | Major chords, strum 1 / strum 2 |
| F1 | 29 | Major chords, palm-muted |
| F#1 | 30 | Minor chords, alternating |
| G1 / G#1 | 31 / 32 | Minor chords, strum 1 / strum 2 |
| A1 | 33 | Minor chords, palm-muted |

| Key 34 (D2) | 34 | **Mute everything** - a trigger key, not a switch: plays silence and cuts whatever is ringing |

* The key you play is the note (or the chord root, 40-99). Major vs minor is the keyswitch, since SFZ has no fretboard.
* All regions share one group that cuts the previous sound in 12 ms, matching the monophonic hardware.
* **Velocity moves the start point of notes** (Notes key switch only), the volume stays the same (`amp_veltrack=0`). Hardest
  hits (121-127) play from the start like a strum; softer ones start later, 0.12 s, 0.35 s, 0.7 s, 1.2 s, up to 2.0 s in at
  velocities 1-20, never past half of a recording, as when the real guitar hammers on or slides. A later start is quieter, so each
  layer gets a `volume=` makeup (capped at 18 dB) measured from the recording itself. Chords are not layered. `--flat-notes` turns this off.
* **Ringing and release**: by default everything rings out (`one_shot`) until a new sound or the mute key replaces it.
  `--release 0.2` makes notes last only while the key is held, then fade over 0.2 s (sustain pedal CC64 also works in players that support it).
* **Not in SFZ**: the real guitar's "hammer on, lift off, hammer on again fast and the start creeps earlier in the sample" depends on
  timing state between key presses, which SFZ cannot hold. That belongs in the simulator engine, as does a strum-up/strum-down mode.
* Strum 1 is the up strum and strum 2 the down strum (by ear, from the stock sounds in garage; the minor columns are assumed to follow). Alternate uses a 2-step sequence per key;
  the hardware alternates globally, which plain SFZ cannot express.
* **Palm-muted notes**: 64-stream instruments (12-string, acoustic, acoustic compressed, banjo, rectifier, sitar) have a real
  palm-muted note recording. The 48-stream ones reuse the plain note sample there, so the exporter adds a short decay envelope
  (`ampeg_decay=0.15`) as a stand-in. That envelope is a guess, not the device's behaviour. Palm-muted chords are real recordings everywhere.
* Also not modelled: tilt octave, rip-strip bends, slide/tap offsets, Perfect Play (those are the device's logic, not sample data).

## Drum kits

General MIDI percussion keys 35-57, one region per key, one-shot. Keys are named for what plays: the kits give GM Side Stick and Hand
Clap the snare sample and GM Splash the second crash, so the SFZ comments say e.g. `// 37 Snare (GM Side Stick key)` and the sample files are
named `snare`, `crash_2`, `kick` and so on (see `FORMAT.md` for the full table). Closed (42), pedal (44) and open (46) hi-hat share a
choke group, so a closed or pedal hit cuts a ringing open hat (`--no-hat-choke` turns this off). The kit's second column is
identical to the first in all nine shipped kits, so there are no layers or round-robins to export.
The two click samples are written as extra WAVs but not mapped. They are named from the click table (`click_on_unused`, `click_off_metronome`, the shorter one), because the stored order differs between kits.
