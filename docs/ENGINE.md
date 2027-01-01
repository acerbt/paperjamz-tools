# Guitar engine

`paperjamz/guitar_engine.py` is the guitar's playing logic as a pure state machine: timed events in, commands out.
It has no audio and no dependencies, so the same code can sit behind a MIDI/HID front end, an offline renderer
(`sim.render_commands`), a Reaper JSFX port or a native plugin.

Labels: **[ears]** = described by someone who owns the hardware; **[assumed]** = my reading of that description, or a placeholder
to tune by ear. Every assumed number is a field of `Settings`.

## Trying it

Install what real-time playback needs, then use the window or the command line (Windows Command Prompt shown):

    pip install numpy wxPython sounddevice
    python -m paperjamz play-gui --data "C:\path\to\Paper Jamz"

In the window: choose an instrument, load songs into the slots (see "Song slots" below), press Start audio, then move to the
**Play area and event log** box and play. Every action is written there as a sentence, for example "Strum down: E2",
"G#2, hammer-on or change, starts 0.94 seconds in", "Click on", "Song guitar track on". Computer keyboard layout:

    Frets 1-14: 1 2 3 4 5 6 7 8 9 0 - = [ ]     Strum down: Space     Strum up: Enter
    Palm mute (also stops the song in mode): hold Shift     Octave up: hold Ctrl     Two octaves up: hold X
    Mode button: O     Mute: M     Bend up / down: Up / Down arrows (hold)     Vibrato: hold V
    Perfect Play on/off: P     Chords/notes: C     Start or stop the selected song: S

Command line, for a MIDI keyboard:

    python -m paperjamz play --list-devices
    python -m paperjamz play --list-midi
    python -m paperjamz play rectifier --song CheckItOut --song Scared@3 --data "C:\path\to\Paper Jamz" --midi 0 --device 3

* **MIDI.** On Windows nothing extra is needed: if `mido` and `python-rtmidi` are not available the player talks to the
  built-in Windows MIDI API directly (`paperjamz/winmidi.py`, not yet run by the author). On macOS and Linux install
  `pip install mido python-rtmidi`. `python -m paperjamz play --list-midi` prints the reason when nothing is listed, and the window
  writes the same sentence into the event log (**Refresh MIDI devices** re-scans). Another program (a DAW, for example) holding
  the keyboard also hides it. python-rtmidi has no prebuilt wheel for the newest Python versions and then wants a C compiler.
* If the first fret key is not where you want it, `--first-fret 41` moves it (any F). The default is F3 (MIDI 53), the lowest F of a keyboard whose lowest key is C3 (48).
* On Windows the default audio host can add a lot of delay. `--list-devices` shows each device with its host API, so you can pick a
  lower-latency one (WASAPI or ASIO if your PortAudio build has it), and the window has an **Audio output** box for the same thing.
  `--block 128` or `64` lowers the buffer further.
* Bend (pitch wheel or arrow keys) and vibrato are heard in live playback. The offline renderer does not apply them.
* The live player mixes the song's backing track and, when Perfect Play is on, gates its guitar track with a 20 ms fade.
  The song is played at the output rate, so there is no tempo control.
* Logic and mixing are covered by tests that need no sound card. The audio and MIDI backends themselves have **not** been run by the author.

## Positions and layout

* Positions are 0 (open string, **E**, the lowest row in a `.pji`) and 1-14 (the 14 active frets). Frets are **chromatic**: fret 4 is G#. **[ears]**
  Releasing the last held fret falls back to open, which is the pull-off.
* **Fret keys never start a sound.** A strum sounds the fretted note or chord from the attack. **[ears]**
* Strum samples: the lower key is down, the higher is up. **[ears]**
* **MIDI layout [assumed except where marked].** The 14 white keys starting on an F are the frets. Everything else is placed by
  distance from that first F, so it works on a 32-key (C to G) and a 37-key (C to C) keyboard when the frets start on the lowest F.
  The two toggles are on black keys **[ears]**:

      key (from the first fret key)     role
      F  above the frets                strum down
      F# above the frets  (black)       notes / chords toggle
      G  above the frets                strum up
      G# above the frets  (black)       Perfect Play / rhythm toggle        (37 keys)
      A  above the frets                palm mute, held                     (37 keys)
      A# above the frets  (black)       mode button                         (37 keys)
      B  above the frets                octave up, held                     (37 keys)
      C  above the frets                two octaves up, held                (37 keys)

  A 32-key keyboard has only three keys above the frets, so the same roles have a second key just below the first fret:

      D#  (black)   Perfect Play / rhythm toggle        E   palm mute, held
      C#  (black)   mode button                         D   octave up, held         C   two octaves up, held

  Both sets work on a 37-key keyboard. `python -m paperjamz play ...` prints the layout in note names. Pitch wheel = bend,
  mod wheel (CC1) = vibrato depth. `MidiMap(first_fret_key=..., strum_down=..., ...)` moves any role, and a role may have several keys.
* **Octaves in notes mode.** Free-style notes are chromatic from E, so 15 positions cover about an octave. The octave keys
  (held) add 12 or 24 rows; both held counts as the higher. With a song playing in notes mode, the 15 positions already cover three octaves. **[assumed: the keys]**

## Legato (hammer-on, pull-off, chord change while ringing)

Every recording runs on a clock that starts at the strum attack. A transition at time *t* starts the new recording at

    start = max(floor, last_start + (t - last_hit) - early)

* Quick repeats (gap shorter than `early`) creep earlier each time, until they hit `floor`. Slower ones move later. **[ears: creep, floor; assumed: formula]**
* Nothing resets with time. A strum starts at 0 and zeroes the clock. **[ears]**
* The old sound fades out and the new one fades in over `crossfade` (default 12 ms, as in the SFZ). **[assumed]**
* Defaults: `early` 0.20 s, `floor` 0.30 s. Both are guesses to tune by ear. The floor should sit a little after each recording's attack.
* **A transition is refused, and the old sound simply carries on, when** (`_alive`, `_legato`) **[ears; margins assumed]**:
  the old recording has less than `end_margin` (0.10 s) left; it is a note changing to a chord or the reverse; or the new recording has no length
  left at the start point. This stops a hammer-on from a short high note to a long low one, where only the low one could sound.
  Lengths come from the recordings' own stream headers (`engine.length_of(group, note, art)`, supplied by the Player), capped for damped entries.

## Chords (free style)

* No fret held = **E major** (the open string). One fret = the **major** chord on that fret's note. Two neighbouring frets = the **minor**
  chord on the left one. Frets 1, 2 and 3 together = **E minor** (the open chord). **[ears]**
  Any other combination plays the major chord of the fret pressed last. **[assumed]**
* **Full chord range [verified on all 14 guitar `.pji`].** Chord rows 40..63 repeat one set of 12 samples every octave, but the E, F and F#
  block at rows 64..66 (and every 12 rows after) is a different, higher voicing. The open string is therefore chord row 52 (`FretMap.chord_root`),
  so frets 12, 13 and 14 land on 64..66 instead of wrapping to the open chords. Notes still use root 40 (E2).
* After a strum or a chord change you have `lock_window` seconds (default 0.35) to change chord. After that, fretting a new chord
  only sets it pending and it sounds at the next strum. A change inside the window restarts it. **[ears; window length assumed]**
* Pressing the two keys of a minor chord a moment apart would sound the major chord first. Presses within `chord_settle` seconds
  (default 0.025) of each other are treated as one change, so the engine waits that long before sounding it. **[assumed]**
* Notes have no lock. **[assumed]** Prestrum needs no special code: with nothing ringing, fretting only changes the pending position.

## Strum, palm mute, octave

* A strum goes either direction at will, or alternates when none is given. Strum 1 is the up strum and strum 2 the down strum. **[ears: the user, from the stock sounds in garage; minor and palm-mute pairs assumed to follow]**
* Palm mute selects the palm-muted recordings. **Pressing it cuts the guitar off at once** (a `Stop`, with the 12 ms fade, and with Perfect Play
  it also closes the song's own guitar track). **[ears]** It stops the song and returns to free style **only if the mode menu
  is open** (you pressed mode first). During a song it is just a palm mute. **[ears]**
* Octave keys add 12 or 24 rows (clamped to 99) and count as a transition if something rings. **[assumed]**

## The mode button and the song slots

**Slots.** `paperjamz/slots.py`: three slots of four minutes each, twelve minutes in all. A song over four minutes takes its slot and the
one to its right, and a song over eight minutes takes all three, so it has to start in slot 1. Songs may not overlap, and a
song that does not fit is refused with a sentence that says why ("... is 5:00 long, so it needs 2 slots: put it in slot 1 or 2").
Covered slots (the right-hand part of a long song) and empty slots are **not selectable**: the menu says so and nothing starts. **[ears: sizes and the right-hand rule; assumed: no overlaps]**
All ten shipped songs are under four minutes, so each takes one slot. In the window, pick a song and a slot and press **Load song into slot**;
on the command line, repeat `--song NAME` (the first slot where it fits) or `--song NAME@2`.

**Mode button** (`mode_press`): plays the **palm-muted low E chord** and opens the menu. While it is open **[ears]**:

* frets 1 to 3 start the song in slot 1 to 3 (an empty slot gives the OFF click and says so);
* fret 4 plays the palm-muted chord on the fret-4 note (**G#**) and returns to free style, stopping any song;
* **palm mute**, while the menu is open, stops the song and returns to free style.

Assumed: strums and other frets do nothing while the menu is open, pressing the mode button again closes the menu, and the Start song
button / S key plays the slot you last loaded or picked, as though it had been chosen from the menu.

**Default songs belong to the hardware** (`paperjamz/hardware.py`): Garage guitar and drums come with CheckItOut and KungFuYu; Jamcaster drums with
BestIsYetToCome and WhenDownComes (the Jamcaster guitar pair is assumed to be the same). `Player.load_defaults(hardware, folder)` fills slots 1 and 2.
Changing the sound never changes the loaded songs. Command line: `--hardware garage|jamcaster`.

## With a song playing (`SongGuide`, `song_start`, `song_stop`)

`SongGuide.from_song(parsed_guitar_pjs)` reads the chord timeline, strum cues (CC 85), key sets and whether a guitar track exists.

* **Perfect Play** exists only for songs whose guitar file has two streams, the backing track with no guitar plus the guitar track.
  **[verified]** BestIsYetToCome, CheckItOut, ImBored, KungFuYu, LowWound, NeverComingBack and WhenDownComes have it, and have strum cues.
  LoveKaraoke, Mysterio and Scared have one stream and no cues, so they don't.
* **Starting a song** (`song_start(t, defaults=True)`) switches to chords and turns Perfect Play on, or leaves it off (rhythm mode) when the song
  has no guitar track. Your earlier settings come back when the song stops. **[ears; restore assumed]**
* **The song's guitar track begins at once** and stays open until your first strum, or `lead_in` (10 s) passes, so you have time to start strumming. **[ears; 10 s assumed]**
* **Perfect Play needs chords mode.** In notes mode the song's guitar track plays all the time at `guide_gain` (0.35) as a guide. **[ears; level assumed]**
* **The strum cues are markers (rule found by the user on the unit, 2026-12-29).** The song's guitar track plays from the start. If you
  have not strummed at or before a marker (since the previous marker), the track stops playing at that marker. A strum after
  that plays the track through the onset of the next marker, and a strum that lands before the next marker counts as hitting it;
  the marker after that needs its own strum again. A strum exactly on a marker counts for it. The engine emits
  `GuitarTrack(on=True)` at the strum that restarts the track and `GuitarTrack(on=False)` at the missed marker's time.
  Stopping the song or turning Perfect Play off mutes at once. **[stated by the user; the first marker's window starting at
  the song start, and a song with no cues, are assumptions]** The earlier guess, `perfect_rule="hold"`: mute `perfect_hold`
  seconds (default 0.6) after the last strum, and `lead_in` seconds at the start, is kept as an option and is the fallback for a
  song with no cues. Open: whether the track resumes from the strum or from where the song would be (we assume the song's own
  timeline, as a muted track), and what the original does with a strum long before the next marker.
  The instrument itself is not played, and fret keys are ignored. **[ears; hold time assumed]**
  The mute is time driven: call `advance(t)` regularly (every event method also does it first) to collect it.
* **Rhythm mode** is chords selected with Perfect Play unavailable or off. A strum plays the chord the song has at that moment, and fret keys are ignored. **[ears]**
  Strumming early follows the song: if the song's chord changes within `lock_window` of your strum, the ringing chord legato-switches at that time,
  and the window restarts so changes chain. `rhythm_lookahead` (default 0.0 s) can also make a strum play the upcoming chord. **[ears; both assumed]**
* **Notes mode** maps the song's key set across the 15 positions (`scale_note`): the notes reduce to pitch classes counted from the lowest note
  and repeat every octave, so a set of any size or spread works. All ten guitar files use 5 notes; the microphone and drum files use 7.
  Position 0 is the lowest note of the set. Changes closer than 20 ms are merged (`key_changes`). **[ears: idea; assumed: lowest note = open]**
* Perfect Play only acts in chords mode. **[ears]**

## Toggles and clicks

`toggle_perfect(t)` and `toggle_mode(t)` each emit a `Click("on" | "off")`, the instrument's ON-style or OFF-style click sample
(`ins["clicks"]`). Perfect Play on = ON click, off or unavailable = OFF click, and nothing changes when it is unavailable.
Chords = ON click, notes = OFF click. **[ears: they click; which way round is assumed]**

## Bend and vibrato

`bend(t, -1..1)` and `mod(t, 0..1)` emit `Pitch` commands. `engine.pitch_cents(t)` returns bend plus a sine vibrato
(`vibrato_depth` cents, `vibrato_rate` Hz, phase starting at each new sound) for a renderer to poll per block. The offline renderer does not apply pitch yet. **[assumed]**

## Not done yet

Palm-muting a song that was started from the menu stops it, as described. If that turns out to be wrong for songs you play with
the palm held, the one line to change is in `GuitarEngine.palm_mute`.

The SFZ CC-offset layer, the Reaper JSFX, rendering the song's guitar track and pitch in the offline renderer, HID input, a native plugin, reading the guitar's strum hardware.
Nothing here has been checked against the hardware.
