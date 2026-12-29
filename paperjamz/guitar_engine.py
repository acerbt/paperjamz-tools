"""paperjamz.guitar_engine - the guitar's playing logic as a pure state machine (no audio, no numpy).

It takes timed events (fret down/up, strum, palm mute, octave, bend, mod wheel, song start/stop, toggles, the mode
button) and returns *commands* (Play, Stop, Pitch, Click, GuitarTrack, SongStart, SongStop, Notice) that a renderer,
an SFZ/MIDI front end or a plugin can act on.

Evidence labels used below, as in docs/FORMAT.md:
  [ears]      described by someone who owns the hardware
  [verified]  checked against all ten shipped songs
  [assumed]   my reading of a description, or a placeholder to tune by ear; every number here is a setting

Free style (no song playing)
* The open string is E (row 40, the lowest row in a .pji). Positions: 0 = open string, 1..14 = the 14 active
  frets, one semitone each, so fret 4 is G#.                                                     [ears]
* Fret keys never start a sound. A strum sounds the fretted note or chord from the attack.        [ears]
* Chords: no fret held = E major (open). One fret = the major chord on that fret's note. Two
  neighbouring frets = the minor chord on the left one. Frets 1+2+3 together = E minor (open).    [ears]
  Any other combination plays the major chord of the fret pressed last.                         [assumed]
* A fret change while something rings is a hammer-on / pull-off and continues the sound:
      start = max(floor, last_start + (t - last_hit) - early)                                   [ears: creep and floor; assumed: formula]
* Chords: after a strum or chord change you have `lock_window` s to change chord; later changes
  stay pending until the next strum. Two keys pressed within `chord_settle` s count as one change. [ears; windows assumed]
* Strum goes either direction at will (down / up, or alternating).                              [ears]
* Palm mute cuts the guitar sound off at once.                                                  [ears]
* Octave: the octave key shifts the notes up 12 semitones while held; a second key shifts 24.    [assumed: keys]

Mode button (song mode)
* Pressing it plays the palm-muted low E chord. While the menu is open, frets 1..3 start the song in
  slot 1..3 and fret 4 plays the palm-muted chord on fret 4 (G#) and returns to free style, stopping any song.
  Palm mute stops the song and returns to free style whenever mode is active.                    [ears]
* Strums and hammer-ons are ignored while the menu is open.                                      [assumed]

With a song playing
* Perfect Play exists only for songs whose guitar file carries both a backing track and the guitar
  track (two streams) and strum cues.                                                            [verified: 7 of 10]
  The strum cues are markers: if you have not strummed at or before a marker (since the previous one), the
  song's guitar track stops playing at that marker. A strum after it plays the track through the next marker,
  and a strum before that marker counts as hitting it. The instrument is not played.            [stated by the user, from using the unit]
  (`perfect_rule="hold"` keeps the earlier guess: muted `perfect_hold` seconds after the last strum.)
* Rhythm mode = chords selected and Perfect Play unavailable or off: a strum plays the chord the song
  has at that moment; fret keys are ignored.                                                     [ears]
* Notes mode: the song's key data (a 5-note pentatonic set that changes through the song) is mapped across
  the 15 positions, three octaves, instead of chromatic frets.                                   [ears: idea; assumed: lowest note = open]
* Two toggles (Perfect Play, notes/chords) each emit an ON or OFF click.                        [ears; which state clicks which is assumed]

Bend and vibrato are simulated; range, depth and rate are settings.                             [assumed]
"""
import math
from bisect import bisect_right
from dataclasses import dataclass, replace

N_FRETS = 14
OPEN = 0
ROW_LO, ROW_HI = 40, 99                       # note rows in a .pji
N_SLOTS = 3


@dataclass(frozen=True)
class Settings:
    mode: str = "notes"            # "notes" or "chords"
    perfect_play: bool = False     # the user's toggle; only has an effect when a song supports it
    perfect_rule: str = "markers"  # "markers": the song's strum cues decide; "hold": muted perfect_hold seconds after a strum
    perfect_hold: float = 0.60     # "hold" rule only: seconds after the last strum before the song's guitar track is muted
    early: float = 0.20            # seconds: how much earlier than "continue" a legato note starts
    floor: float = 0.30            # seconds: a legato note never starts before this point in a recording
    max_start: float = None        # optional upper limit (seconds) on a legato start
    end_margin: float = 0.10       # seconds: a legato change needs this much of both recordings left at its start point
    lead_in: float = 10.0          # seconds: with Perfect Play, the song's guitar plays from the start until you strum
    guide_gain: float = 0.35       # level of the song's own guitar track under your notes (notes mode)
    rhythm_lookahead: float = 0.0  # seconds: in rhythm mode a strum plays the chord the song has this far ahead
    lock_window: float = 0.35      # seconds after a strum / chord change during which chords may change
    chord_settle: float = 0.025    # seconds: fret presses this close together count as one chord change
    crossfade: float = 0.012       # seconds: the old sound fades out and the new one in
    octave_shift: int = 12
    bend_range: float = 2.0        # semitones at full pitch-wheel deflection
    vibrato_depth: float = 50.0    # cents at full mod-wheel
    vibrato_rate: float = 5.5      # Hz

    def with_(self, **kw):
        return replace(self, **kw)


@dataclass(frozen=True)
class FretMap:
    """Free-style fret to note and chord map (no song). With a song, SongGuide's key data replaces the notes."""
    root: int = 40                 # note row of the open string: E, the lowest row in a .pji
    chord_root: int = 52           # chord row of the open string. [verified] In every guitar .pji the chord rows 40..63 repeat
                                   # one set of 12 samples, and rows 64..66 (E, F, F# a third time) hold different, higher
                                   # chords. Starting at 52 puts frets 12, 13 and 14 on them instead of wrapping to the open chords.

    def note(self, pos):
        return self.root + pos     # one semitone per fret

    def chord(self, held):
        """(group, root row) for the frets held, in press order. [ears: the rules; assumed: the fallback]"""
        hs, base = sorted(set(held)), self.chord_root
        if not hs:
            return "major", base                                       # open string: E major
        if hs == [1, 2, 3]:
            return "minor", base                                       # open E minor
        if len(hs) == 2 and hs[1] == hs[0] + 1:
            return "minor", base + hs[0]                               # two neighbours: minor on the left one
        return "major", base + held[-1]                                # one fret (or anything else): major


def scale_note(key, n):
    """Note number n (0-based, ascending) of the scale a song's key data defines. The set can have any size and
    spread: its notes are reduced to pitch classes, counted up from the lowest one, and repeated every octave.
    [ears: the guitar sets are pentatonic; assumed: other sizes work the same way, as the mic and drum sets
    in the same songs are seven-note scales]"""
    lo = min(key)
    steps = sorted({(k - lo) % 12 for k in key})
    m = len(steps)
    return lo + 12 * (n // m) + steps[n % m]


class SongGuide:
    """What a guitar .pjs tells the engine: chords, strum cues, key sets, and whether the guitar track exists."""

    def __init__(self, chords=(), cues=(), keys=(), has_guitar_track=False):
        self.chords = sorted(chords)                       # [(t_sec, root_row, "major"|"minor")]
        self.cues = sorted(cues)                           # strum cue times (CC 85): the markers
        self.keys = sorted((t, sorted(k)) for t, k in keys if k)
        self.has_guitar_track = bool(has_guitar_track)
        self._ct = [c[0] for c in self.chords]
        self._kt = [k[0] for k in self.keys]

    @classmethod
    def from_song(cls, song):
        """Build from a parsed guitar song (paperjamz.pjs.parse). Perfect Play needs two streams: the backing
        track without guitar and the guitar track [verified: all two-stream songs have strum cues, the
        one-stream songs have none]."""
        from . import pjs
        chords, cues = pjs.chords_and_cues(song)
        keys = pjs.key_changes(song)
        return cls(chords, cues, keys, has_guitar_track=len(song["streams"]) == 2)

    @property
    def perfect_available(self):
        return self.has_guitar_track

    def chord_at(self, st):
        """(quality, root_row) of the chord the song has at song time st, or None."""
        if not self.chords:
            return None
        i = max(0, bisect_right(self._ct, st + 1e-9) - 1)
        _, root, q = self.chords[i]
        return q, root

    def chord_start(self, st):
        """Song time at which the chord in force at song time st began."""
        i = max(0, bisect_right(self._ct, st + 1e-9) - 1)
        return self._ct[i]

    def key_at(self, st):
        """The 5-note set in force at song time st, or None."""
        if not self.keys:
            return None
        return self.keys[max(0, bisect_right(self._kt, st + 1e-9) - 1)][1]


# ---------------------------------------------------------------- commands
@dataclass(frozen=True)
class Play:
    t: float
    group: str                     # "note" | "major" | "minor"  (matches sim.GROUP)
    note: int                      # row 40..99
    art: str                       # "down" | "up" | "palm_down" | "palm_up"
    start: float                   # seconds into the recording
    vel: int = 127
    legato: bool = False           # True = hammer-on / pull-off / chord change while ringing
    crossfade: float = 0.012


@dataclass(frozen=True)
class Damp:
    t: float                       # palm mute pressed while ringing


@dataclass(frozen=True)
class Stop:
    t: float


@dataclass(frozen=True)
class Pitch:
    t: float
    cents: float                   # bend now (vibrato is added by GuitarEngine.pitch_cents)


@dataclass(frozen=True)
class Click:
    t: float
    kind: str                      # "on" or "off": the instrument's ON-style or OFF-style click sample


@dataclass(frozen=True)
class SongStart:
    t: float
    slot: int                      # 0..2: the slot whose song should start (the player owns the audio)


@dataclass(frozen=True)
class SongStop:
    t: float


@dataclass(frozen=True)
class Notice:
    t: float
    text: str                      # something to say, no sound


@dataclass(frozen=True)
class GuitarTrack:
    t: float
    on: bool                       # unmute / mute the song's own guitar track (Perfect Play)
    level: float = 1.0             # how loud when on: 1.0 for Perfect Play, `guide_gain` under your own notes


class GuitarEngine:
    def __init__(self, settings=None, fret_map=None, song=None):
        self.s = settings or Settings()
        self.map = fret_map or FretMap()
        self.song = song                # a SongGuide, or None
        self.playing = False
        self._song_t0 = 0.0
        self.state = "free"             # "free", "select" (the mode menu is open) or "song" (a song is running)
        self.filled = frozenset()       # slots (0..2) where a song starts; the player keeps this up to date
        self.covered = frozenset()      # slots that are the right-hand part of a longer song: not selectable
        self.length_of = None           # callable(group, note, art) -> seconds of that recording, or None if unknown
        self._guide = 0.0               # level of the song's guitar track as a guide (notes mode)
        self._pre_song = None           # (mode, perfect_play) to go back to when the song ends
        self._rh = None                 # (group, root) of the chord a rhythm-mode strum is sounding
        self.slot_labels = ("empty",) * N_SLOTS
        self.held = []                  # fret positions 1..14, in press order
        self.palm = False
        self.oct_held = set()           # octave keys held: 1 = up one octave, 2 = up two
        self.bend_amount = 0.0          # -1..1
        self.mod_depth = 0.0            # 0..1
        self._next_dir = "down"
        self.ringing = None             # (group, note, art) of the sound now playing
        self._start = 0.0               # seconds into the recording at the last hit
        self._hit_t = 0.0               # time of the last hit
        self._note_t = 0.0              # time the current sound began (vibrato phase)
        self.lock_t = None
        self.pending = False
        self._settle_t = None           # when a pending chord change is due
        self._muted_ring = False        # a mode-button muted chord is sounding (not tracked as `ringing`)
        self._gate = False              # the song's guitar track is unmuted
        self._gate_deadline = None
        self._cue_i = 0                 # index of the next strum marker not yet passed
        self._window_strum = False      # a strum has landed since the previous marker

    # ------------------------------------------------------------ state
    @property
    def position(self):
        return self.held[-1] if self.held else OPEN

    @property
    def octave_up(self):
        return bool(self.oct_held)

    def _shift(self):
        return self.s.octave_shift * max(self.oct_held, default=0)

    @property
    def perfect_available(self):
        return self.song is not None and self.song.perfect_available

    def song_time(self, t):
        return t - self._song_t0

    def _markers(self):
        """True when the song's strum cues decide Perfect Play (the rule the user described), not a fixed hold."""
        return self.s.perfect_rule == "markers" and self.song is not None and bool(self.song.cues)

    def perfect_active(self):
        """Perfect Play is a chords feature: in notes mode your own notes sound over the song instead. [ears]"""
        return (self.playing and self.perfect_available and self.s.perfect_play and self.s.mode == "chords")

    def rhythm_active(self):
        return (self.playing and self.s.mode == "chords" and not self.perfect_active()
                and self.song is not None and bool(self.song.chords))

    def clock(self, t):
        """Position (seconds into the recordings) the ringing sound has reached at time t."""
        return self._start + (t - self._hit_t)

    def _fret_note(self, pos, t):
        key = self.song.key_at(self.song_time(t)) if (self.playing and self.song is not None) else None
        if key:                                         # the song's scale across the positions
            return scale_note(key, pos)
        return self.map.note(pos)

    def target(self, t):
        """(group, note) the current fretting would sound."""
        if self.s.mode == "chords":
            group, note = self.map.chord(self.held)
        else:
            group, note = "note", self._fret_note(self.position, t)
        return group, max(ROW_LO, min(ROW_HI, note + self._shift()))

    def _art(self, direction):
        return ("palm_" if self.palm else "") + direction

    def _ring(self, t, group, note, art, start):
        self.ringing = (group, note, art)
        self._start, self._hit_t, self._note_t = start, t, t

    # ------------------------------------------------------------ time
    def advance(self, t):
        """Commands that fall due by time t: the Perfect Play mute (at a missed marker, or after the last strum), a settled
        chord change."""
        out = []
        if self.playing and self.song is not None and self.song.cues:
            cues = self.song.cues
            # A marker is passed once time is strictly beyond it, so a strum exactly at a marker still counts for it.
            while self._cue_i < len(cues) and self._song_t0 + cues[self._cue_i] < t:
                at = self._song_t0 + cues[self._cue_i]
                if self._gate and self._markers() and not self._window_strum:
                    out.append(GuitarTrack(at, False))          # no strum at or before this marker: the track stops here
                    self._gate = False
                self._window_strum = False
                self._cue_i += 1
        if self._gate and self._gate_deadline is not None and t >= self._gate_deadline:
            out.append(GuitarTrack(self._gate_deadline, False))
            self._gate = False
        if self._settle_t is not None and t >= self._settle_t:
            due, self._settle_t = self._settle_t, None
            out += self._resolve(due)
        out += self._rhythm_follow(t)
        return out

    def _rhythm_follow(self, t):
        """Rhythm mode: if the song's chord changes within `lock_window` of your strum (you strummed a little early),
        the ringing chord moves to the new one when the song gets there, the way a chord change after a strum
        does. Later than that it stays until your next strum. [ears: early strums reach the right chord; window assumed]"""
        if self._rh is None or self.ringing is None or not self.rhythm_active():
            return []
        now = self.song.chord_at(self.song_time(t))
        if now is None or (now[0], now[1]) == self._rh:
            return []
        group, root = now
        change_t = self._song_t0 + self.song.chord_start(self.song_time(t))
        self._rh = (group, root)
        if self.lock_t is None or not (self.lock_t <= change_t <= self.lock_t + self.s.lock_window):
            return []
        note = max(ROW_LO, min(ROW_HI, root + self._shift()))
        out = self._legato(change_t, group, note)
        if out:
            self.lock_t = change_t                      # the window restarts, so a run of early changes can chain
        return out

    def song_start(self, t, defaults=True):
        """A song begins. By default it comes up in chords mode with Perfect Play on, or, when the song has no guitar
        track to play, Perfect Play off, which makes it rhythm mode. The song's guitar track starts at once so there
        is time to start strumming. The mode you had is put back when the song stops. [ears; hold time assumed]"""
        pre = self.advance(t)
        self.playing, self._song_t0 = True, t
        self._cue_i, self._window_strum = 0, False
        self.state = "song"
        self._rh = None
        if defaults:
            self._pre_song = (self.s.mode, self.s.perfect_play)
            self.s = self.s.with_(mode="chords", perfect_play=self.perfect_available)
        if self.perfect_active():
            pre.append(GuitarTrack(t, True))
            self._gate, self._gate_deadline = True, (None if self._markers() else t + self.s.lead_in)
        return pre + self._sync_guide(t)

    def song_stop(self, t):
        out = self.advance(t)
        if self._gate:
            out.append(GuitarTrack(t, False))
            self._gate = False
        if self.ringing is not None or self._muted_ring:
            out.append(Stop(t))
            self.ringing = None
            self._muted_ring = False
        if self.playing:
            out.append(SongStop(t))
            if self._pre_song is not None:
                self.s = self.s.with_(mode=self._pre_song[0], perfect_play=self._pre_song[1])
                self._pre_song = None
        self.playing = False
        self.state = "free"
        self._guide = 0.0
        self._rh = None
        return out

    def _guide_level(self):
        if self.playing and self.song is not None and self.song.has_guitar_track and self.s.mode == "notes":
            return self.s.guide_gain
        return 0.0

    def _sync_guide(self, t):
        """The song's own guitar plays quietly under your notes (notes mode); in chords mode Perfect Play owns it."""
        want = self._guide_level()
        if want == self._guide:
            return []
        self._guide = want
        return [GuitarTrack(t, want > 0.0, want if want > 0.0 else 1.0)]

    def _cut(self, t):
        """Silence the guitar at once: the instrument voice and, with Perfect Play, the song's own guitar track."""
        out = []
        self._settle_t = None
        if self.ringing is not None or self._muted_ring:
            out.append(Stop(t))
            self.ringing = None
            self._muted_ring = False
        if self._gate:
            out.append(GuitarTrack(t, False))
            self._gate = False
        return out

    # ------------------------------------------------------------ toggles
    def toggle_perfect(self, t):
        """ON click when Perfect Play turns on, OFF click when it turns off or is unavailable."""
        out = self.advance(t)
        if not self.perfect_available:
            self.s = self.s.with_(perfect_play=False)
            return out + [Click(t, "off")]
        on = not self.s.perfect_play
        self.s = self.s.with_(perfect_play=on)
        out.append(Click(t, "on" if on else "off"))
        if not on and self._gate:
            out.append(GuitarTrack(t, False))
            self._gate = False
        return out

    def toggle_mode(self, t):
        """Notes <-> chords. ON click for chords, OFF click for notes (which way round is assumed)."""
        out = self.advance(t)
        mode = "notes" if self.s.mode == "chords" else "chords"
        self.s = self.s.with_(mode=mode)
        out.append(Click(t, "on" if mode == "chords" else "off"))
        if mode == "notes" and self._gate:                       # Perfect Play's strummed guitar gives way to the guide
            out.append(GuitarTrack(t, False))
            self._gate = False
        self._rh = None
        return out + self._sync_guide(t)

    # ------------------------------------------------------------ the mode button
    def mode_press(self, t):
        """Plays the palm-muted low E chord and opens (or closes) the song menu. [ears; menu closing assumed]"""
        out = self.advance(t) + self._cut(t)
        out.append(Play(t, "major", self.map.chord_root, "palm_down", 0.0, 127, False, self.s.crossfade))
        self._muted_ring = True
        if self.state == "select":
            self.state = "song" if self.playing else "free"
            out.append(Notice(t, "Mode closed"))
        else:
            self.state = "select"
            parts = ["Fret %d: %s" % (i + 1, self.slot_labels[i]) for i in range(N_SLOTS)]
            out.append(Notice(t, "Mode. " + ". ".join(parts) + ". Fret 4: free style. Palm mute stops the song"))
        return out

    def _menu(self, t, fret):
        out = self.advance(t)
        if 1 <= fret <= N_SLOTS:
            slot = fret - 1
            if slot not in self.filled:                      # empty, or the right-hand part of a longer song: nothing starts
                why = "is part of the song in the slot to its left" if slot in self.covered else "is empty"
                return out + [Click(t, "off"), Notice(t, "Slot %d %s" % (fret, why))]
            if self.playing:
                out += self.song_stop(t)
            self.state = "song"
            return out + [SongStart(t, slot)]
        if fret == 4:                                    # back to free style with the muted chord on the fret-4 note
            out += self.song_stop(t) if self.playing else []
            self.state = "free"
            out.append(Play(t, "major", self.map.chord_root + 4, "palm_down", 0.0, 127, False, self.s.crossfade))
            self._muted_ring = True
            out.append(Notice(t, "Free style"))
        return out

    # ------------------------------------------------------------ events
    def strum(self, t, direction=None, vel=127):
        out = self.advance(t)
        if self.state == "select":
            return out                                  # the menu is open: no strumming
        if direction is None:
            direction = self._next_dir
        if direction not in ("down", "up"):
            raise ValueError("direction must be 'down' or 'up'")
        self._next_dir = "up" if direction == "down" else "down"
        self._window_strum = True                       # counts for the next marker, at or before it
        if self.perfect_active():                       # the song's own guitar plays; ours stays quiet
            if not self._gate:
                out.append(GuitarTrack(t, True))
                self._gate = True
            if not self._markers():
                self._gate_deadline = t + self.s.perfect_hold
            return out
        if self.rhythm_active():                        # the song's chord at this moment (plus the lookahead)
            group, root = self.song.chord_at(self.song_time(t) + self.s.rhythm_lookahead)
            tgt = (group, max(ROW_LO, min(ROW_HI, root + self._shift())))
            self._rh = (group, root)
        else:
            tgt = self.target(t)
        art = self._art(direction)
        self._settle_t = None
        self._muted_ring = False
        if not self.rhythm_active():
            self._rh = None
        self._ring(t, tgt[0], tgt[1], art, 0.0)
        self.lock_t = t
        self.pending = False
        out.append(Play(t, tgt[0], tgt[1], art, 0.0, vel, False, self.s.crossfade))
        return out

    def fret_down(self, t, fret):
        if not 1 <= fret <= N_FRETS:
            raise ValueError("fret must be 1..%d" % N_FRETS)
        if self.state == "select":
            return self._menu(t, fret)
        if fret in self.held:
            self.held.remove(fret)
        self.held.append(fret)
        return self.advance(t) + self._transition(t)

    def fret_up(self, t, fret):
        if fret in self.held:
            self.held.remove(fret)
        return self.advance(t) + self._transition(t)

    def octave(self, t, on, steps=1):
        """Octave key: steps=1 shifts up one octave while held, steps=2 up two."""
        (self.oct_held.add if on else self.oct_held.discard)(steps)
        return self.advance(t) + self._transition(t)

    def palm_mute(self, t, on):
        """Pressing it cuts the guitar off at once. Only with the mode menu open does it also stop the song and
        return to free style; during a song it is just a palm mute. [ears]"""
        out = self.advance(t)
        was, self.palm = self.palm, bool(on)
        if self.palm and not was:
            out += self._cut(t)
            if self.state == "select":
                out += self.song_stop(t)
        return out

    def mute(self, t):
        return self.advance(t) + self._cut(t)

    def bend(self, t, amount):
        self.bend_amount = max(-1.0, min(1.0, float(amount)))
        return [Pitch(t, self.bend_amount * self.s.bend_range * 100.0)]

    def mod(self, t, depth):
        self.mod_depth = max(0.0, min(1.0, float(depth)))
        return [Pitch(t, self.bend_amount * self.s.bend_range * 100.0)]

    def pitch_cents(self, t):
        """Bend plus vibrato at time t. A renderer or plugin asks for this once per block."""
        c = self.bend_amount * self.s.bend_range * 100.0
        if self.mod_depth > 0.0 and self.ringing is not None:
            c += self.mod_depth * self.s.vibrato_depth * math.sin(2.0 * math.pi * self.s.vibrato_rate * (t - self._note_t))
        return c

    # ------------------------------------------------------------ transitions
    def _len(self, group, note, art):
        if self.length_of is None:
            return None
        return self.length_of(group, note, art)

    def _alive(self, t):
        """Is the sound that is ringing still going at time t? One that has run out of recording is finished, and
        nothing can be hammered on or pulled off from it. [ears]"""
        if self.ringing is None:
            return False
        ln = self._len(*self.ringing)
        if ln is not None and self.clock(t) >= ln - self.s.end_margin:
            self.ringing = None
            return False
        return True

    def _legato(self, t, group, note):
        """Continue the ringing sound as (group, note): a hammer-on, pull-off, chord change or octave change.
        Nothing happens (the old sound carries on) when
          * the old sound has finished,
          * the new one would be a different kind of sound (a chord against a note),
          * the new recording has no length left at the point it would start from, so a short high note can't be
            hammered onto a long low one that has outlasted it.                                       [ears]"""
        if not self._alive(t):
            return []
        old_group, _, art = self.ringing
        if (group == "note") != (old_group == "note"):       # a note cannot turn into a chord or back
            return []
        start = max(self.s.floor, self.clock(t) - self.s.early)
        if self.s.max_start is not None:
            start = min(start, self.s.max_start)
        ln = self._len(group, note, art)
        if ln is not None and start >= ln - self.s.end_margin:
            return []
        self._ring(t, group, note, art, start)
        return [Play(t, group, note, art, start, 127, True, self.s.crossfade)]

    def _transition(self, t):
        if self.ringing is None or self.state == "select":
            return []                                   # nothing ringing: only the pending position changes
        if self.perfect_active() or self.rhythm_active():
            return []                                   # the song decides what sounds; frets are ignored
        if not self._alive(t):
            return []
        tgt = self.target(t)
        if (self.ringing[0], self.ringing[1]) == tgt:
            self._settle_t = None
            return []
        if (self.s.mode == "chords" or tgt[0] != "note") and self.s.chord_settle > 0:
            self._settle_t = t + self.s.chord_settle    # wait: the second key of a pair may be a moment behind
            return []
        return self._resolve(t)

    def _resolve(self, t):
        if self.ringing is None or self.perfect_active() or self.rhythm_active():
            return []
        tgt = self.target(t)
        if (self.ringing[0], self.ringing[1]) == tgt:
            return []
        chord = self.s.mode == "chords" or tgt[0] != "note"
        if chord and self.lock_t is not None and t - self.lock_t > self.s.lock_window:
            self.pending = True                         # locked: the next strum plays it
            return []
        out = self._legato(t, tgt[0], tgt[1])
        if out:
            if chord:
                self.lock_t = t
            self.pending = False
        return out


# ---------------------------------------------------------------- MIDI input
WHITE = (0, 2, 4, 5, 7, 9, 11)


def _white_keys(first, count):
    keys, k = [], first
    while len(keys) < count:
        if k % 12 in WHITE:
            keys.append(k)
        k += 1
    return keys


# Where each control sits, in semitones from the first fret key (an F). The 14 frets are the white keys from there,
# so the keys just above the last fret are 24 (F), 25 (F#), 26 (G), 27 (G#) ... A control can have two keys: one above
# the frets for a 37-key keyboard and one below the first fret for a 32-key keyboard, which has only three keys above.
# [assumed: the arrangement; ears: black keys for the two toggles]
LAYOUT = {
    "strum_down": (24,),                 # F, lower of the two strum keys
    "strum_up": (26,),                   # G, higher
    "notes_chords": (25,),               # F#, black
    "perfect": (27, -2),                 # G# (37 keys), D# below the frets (32 keys), black
    "palm": (28, -1),                    # A, E below the frets; held
    "song_mode": (29, -4),               # A#, C# below the frets, black: the mode button
    "octave": (30, -3),                  # B, D below the frets; held: up one octave
    "octave2": (31, -5),                 # C, C below the frets; held: up two octaves
}
ROLE_NAMES = {
    "strum_down": "strum down", "strum_up": "strum up", "notes_chords": "notes or chords toggle",
    "perfect": "Perfect Play or rhythm toggle", "palm": "palm mute (hold)", "song_mode": "mode button",
    "octave": "octave up (hold)", "octave2": "two octaves up (hold)", "mute": "mute",
}


class MidiMap:
    """Default key layout: 14 white keys starting on any F are the frets (the lowest F of a 32 or 37 key keyboard);
    the controls are placed by LAYOUT above. Pitch wheel = bend, CC1 = vibrato depth. Every role can be moved by
    giving it a key (or a list of keys). [assumed defaults]"""

    def __init__(self, first_fret_key=53, strum_down=None, strum_up=None, palm_mute=None, octave_up=None,
                 perfect_toggle=None, mode_toggle=None, mute=None, bend_cc=None, mod_cc=1, song_mode=None,
                 octave_up2=None):
        if first_fret_key % 12 != 5:
            raise ValueError("the first fret key must be an F")
        keys = _white_keys(first_fret_key, N_FRETS)
        self.frets = {k: i + 1 for i, k in enumerate(keys)}
        given = {"strum_down": strum_down, "strum_up": strum_up, "palm": palm_mute, "octave": octave_up,
                 "perfect": perfect_toggle, "notes_chords": mode_toggle, "mute": mute, "song_mode": song_mode,
                 "octave2": octave_up2}
        self.roles = {}                                  # role -> tuple of keys
        for role, offsets in LAYOUT.items():
            g = given.get(role)
            if g is None:
                ks = tuple(first_fret_key + o for o in offsets if 0 <= first_fret_key + o <= 127)
            else:
                ks = tuple(g) if isinstance(g, (list, tuple, set)) else (g,)
            self.roles[role] = ks
        self.roles["mute"] = () if mute is None else (tuple(mute) if isinstance(mute, (list, tuple, set)) else (mute,))
        self.key_role = {k: r for r, ks in self.roles.items() for k in ks if k not in self.frets}
        self.bend_cc = bend_cc            # None = use the pitch wheel
        self.mod_cc = mod_cc

    # the first key of a role, for code and tests that want one
    def key(self, role):
        return self.roles[role][0] if self.roles[role] else None

    strum_down = property(lambda self: self.key("strum_down"))
    strum_up = property(lambda self: self.key("strum_up"))
    palm_key = property(lambda self: self.key("palm"))
    octave_key = property(lambda self: self.key("octave"))
    perfect_key = property(lambda self: self.key("perfect"))
    mode_key = property(lambda self: self.key("notes_chords"))
    song_mode_key = property(lambda self: self.key("song_mode"))

    def layout_text(self):
        """Plain sentences listing every control and its keys, lowest key first, for the log and --help."""
        from .pjs import note_name
        lines = ["Frets 1 to 14: the white keys from %s up to %s" % (note_name(min(self.frets)), note_name(max(self.frets)))]
        for role in LAYOUT:
            ks = sorted(self.roles[role])
            if ks:
                lines.append("%s: %s" % (ROLE_NAMES[role], " or ".join(note_name(k) for k in ks)))
        return lines

    def note_on(self, eng, t, key, vel=127):
        if vel == 0:
            return self.note_off(eng, t, key)
        if key in self.frets:
            return eng.fret_down(t, self.frets[key])
        role = self.key_role.get(key)
        if role is None:
            return []
        return {"strum_down": lambda: eng.strum(t, "down", vel), "strum_up": lambda: eng.strum(t, "up", vel),
                "palm": lambda: eng.palm_mute(t, True), "octave": lambda: eng.octave(t, True, 1),
                "octave2": lambda: eng.octave(t, True, 2), "perfect": lambda: eng.toggle_perfect(t),
                "notes_chords": lambda: eng.toggle_mode(t), "song_mode": lambda: eng.mode_press(t),
                "mute": lambda: eng.mute(t)}[role]()

    def note_off(self, eng, t, key):
        if key in self.frets:
            return eng.fret_up(t, self.frets[key])
        role = self.key_role.get(key)
        if role == "palm":
            return eng.palm_mute(t, False)
        if role == "octave":
            return eng.octave(t, False, 1)
        if role == "octave2":
            return eng.octave(t, False, 2)
        return []

    def control(self, eng, t, cc, value):
        if cc == self.mod_cc:
            return eng.mod(t, value / 127.0)
        if self.bend_cc is not None and cc == self.bend_cc:
            return eng.bend(t, (value - 64) / 64.0)
        return []

    def pitch_wheel(self, eng, t, value14):
        return eng.bend(t, (value14 - 8192) / 8192.0)
