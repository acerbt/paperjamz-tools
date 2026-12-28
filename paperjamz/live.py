"""paperjamz.live - play the guitar engine in real time (needs numpy; sounddevice and mido only for real audio / MIDI).

    Mixer   audio-thread mixing: one monophonic guitar voice with legato crossfades, bend and vibrato by varispeed
            reading, the song's backing and guitar tracks (the guitar track gated for Perfect Play), clicks
    Player  GuitarEngine + Mixer + instrument + song, driven by MIDI messages or computer-keyboard key names
    run_cli the `paperjamz play` command

Nothing here has been heard on real hardware by the author; the logic is covered by tests that need no sound card.
"""
import math
import os
import sys
import threading
import time

import numpy as np

from . import adpcm as A
from . import pjs as L
from . import pji as P
from .guitar_engine import (Click, Damp, GuitarEngine, GuitarTrack, MidiMap, Notice, Pitch, Play, Settings, SongGuide,
                            SongStart, SongStop, Stop)
from .sim import Instrument, resample
from .slots import N_SLOTS, SlotBank, SlotError, minutes

FADE_SONG = 0.02                    # seconds: the song's guitar track fades in / out when gated
DAMP_TAU = 0.18                     # seconds: palm-mute damping, as in sim.Instrument.voice
INSTRUMENT_GAIN, SONG_GAIN, CLICK_GAIN = 0.9, 0.7, 0.8


# ---------------------------------------------------------------- mixer
class _Voice:
    """A sample read at a variable speed with a gain that ramps linearly (slope) and/or decays (decay)."""
    __slots__ = ("x", "pos", "g", "slope", "decay", "vari", "target")

    def __init__(self, x, pos=0.0, g=1.0, slope=0.0, decay=1.0, vari=True):
        self.x, self.pos, self.g, self.slope, self.decay, self.vari = x, float(pos), float(g), slope, decay, vari
        self.target = None                    # a level a ramp stops at, when it is not 0 or 1

    def read(self, n, ratio=1.0):
        ratio = ratio if self.vari else 1.0
        x, size = self.x, len(self.x)
        out = np.zeros(n, dtype=np.float32)
        if size >= 2 and self.pos < size - 1:
            idx = self.pos + np.arange(n) * ratio
            i0 = np.floor(idx).astype(np.int64)
            ok = i0 < size - 1
            i0c = np.minimum(i0, size - 2)
            frac = (idx - i0).astype(np.float32)
            out = x[i0c] * (1.0 - frac) + x[i0c + 1] * frac
            out[~ok] = 0.0
        ar = np.arange(n, dtype=np.float32)
        lo, hi = 0.0, 1.0
        if self.target is not None:
            lo, hi = (lo, self.target) if self.slope > 0 else ((self.target, hi) if self.slope < 0 else (lo, hi))
        gains = np.clip(self.g + self.slope * ar, lo, hi)
        if self.decay != 1.0:
            gains = gains * np.power(np.float32(self.decay), ar)
        out = out * gains
        self.g = float(np.clip(self.g + self.slope * n, 0.0, 1.0)) * (self.decay ** n if self.decay != 1.0 else 1.0)
        if self.target is not None and ((self.slope > 0 and self.g >= self.target) or (self.slope < 0 and self.g <= self.target)):
            self.g, self.slope, self.target = self.target, 0.0, None
        if self.slope > 0 and self.g >= 1.0:
            self.slope = 0.0
        self.pos += n * ratio
        return out

    @property
    def ended(self):
        return self.pos >= len(self.x) - 1 or (self.g <= 1e-4 and (self.slope <= 0))


class Mixer:
    """Not thread safe on its own: Player holds a lock around every call."""

    def __init__(self, rate):
        self.rate = rate
        self.cur = None
        self.fading = []
        self.oneshots = []
        self.backing = None
        self.guitar = None

    # --- instrument voice
    def _ramp(self, seconds):
        return 1.0 / max(1.0, seconds * self.rate)

    def play(self, x, start_idx, crossfade, legato):
        had = self.cur is not None
        if had:
            self.cur.slope = -self._ramp(crossfade)
            self.cur.decay = 1.0
            self.fading.append(self.cur)
        v = _Voice(x, pos=start_idx)
        if legato and had:
            v.g, v.slope = 0.0, self._ramp(crossfade)
        self.cur = v

    def damp(self):
        if self.cur is not None:
            self.cur.slope, self.cur.decay = 0.0, math.exp(-1.0 / (DAMP_TAU * self.rate))
            self.fading.append(self.cur)
            self.cur = None

    def stop(self, fade=0.012):
        if self.cur is not None:
            self.cur.slope = -self._ramp(fade)
            self.fading.append(self.cur)
            self.cur = None

    def click(self, x):
        self.oneshots.append(_Voice(x * CLICK_GAIN, vari=False))

    # --- song
    def song_play(self, backing, guitar=None):
        self.song_stop(immediate=True)
        self.backing = _Voice(backing * SONG_GAIN, vari=False)
        self.guitar = _Voice(guitar * SONG_GAIN, g=0.0, vari=False) if guitar is not None else None

    def gate(self, on, level=1.0):
        """Fade the song's guitar track to `level` (on) or to silence (off) over FADE_SONG seconds."""
        v = self.guitar
        if v is None:
            return
        goal = float(level) if on else 0.0
        if abs(goal - v.g) < 1e-6:
            v.slope, v.target = 0.0, None
            return
        v.target = goal
        v.slope = (goal - v.g) / max(1.0, FADE_SONG * self.rate)

    def song_stop(self, immediate=False):
        for v in (self.backing, self.guitar):
            if v is not None and not immediate:
                v.slope = -self._ramp(FADE_SONG)
                self.fading.append(v)
        self.backing = self.guitar = None

    @property
    def song_running(self):
        return self.backing is not None and not self.backing.ended

    # --- audio
    def render(self, n, ratio=1.0):
        out = np.zeros(n, dtype=np.float32)
        if self.cur is not None:
            out += self.cur.read(n, ratio)
            if self.cur.ended:
                self.cur = None
        for v in self.fading:
            out += v.read(n, ratio)
        self.fading = [v for v in self.fading if not v.ended]
        for v in self.oneshots:
            out += v.read(n, 1.0)
        self.oneshots = [v for v in self.oneshots if not v.ended]
        for v in (self.backing, self.guitar):
            if v is not None:
                out += v.read(n, 1.0)
        np.clip(out, -1.0, 1.0, out=out)
        return out


# ---------------------------------------------------------------- computer-keyboard layout
FRET_KEYS = ("1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "=", "[", "]")      # frets 1..14
KEYS_HELP = ("Frets 1-14: 1 2 3 4 5 6 7 8 9 0 - = [ ]    Strum down: Space    Strum up: Enter\n"
             "Palm mute (also stops the song in mode): hold Shift    Octave up: hold Ctrl    Two octaves up: hold X\n"
             "Mode button: O (then frets 1 to 3 pick the song in that slot, fret 4 returns to free style)\n"
             "Mute: M    Bend up/down: Up/Down arrows (hold)    Vibrato: hold V\n"
             "Perfect Play on/off: P    Chords/notes: C    Start or stop the selected song: S")


def _name(note):
    return L.note_name(note)


def describe(cmd):
    """One screen-reader friendly line for a command."""
    if isinstance(cmd, Play):
        what = _name(cmd.note) if cmd.group == "note" else "%s %s chord" % (_name(cmd.note), cmd.group)
        if cmd.legato:
            return "%s, hammer-on or change, starts %.2f seconds in" % (what, cmd.start)
        return "Strum %s: %s" % (cmd.art.replace("_", " "), what)
    if isinstance(cmd, Click):
        return "Click %s" % cmd.kind
    if isinstance(cmd, GuitarTrack):
        if cmd.on and cmd.level < 1.0:
            return "Song guitar track on, quietly"
        return "Song guitar track %s" % ("on" if cmd.on else "off")
    if isinstance(cmd, Damp):
        return "Palm mute damp"
    if isinstance(cmd, Stop):
        return "Stopped"
    if isinstance(cmd, Notice):
        return cmd.text
    if isinstance(cmd, SongStop):
        return "Song stopped"
    return ""


# ---------------------------------------------------------------- player
class Player:
    def __init__(self, instrument_path, song_path=None, rate=48000, settings=None, first_fret_key=53, clock=None,
                 on_text=None):
        self.rate = int(rate)
        self.inst = Instrument(instrument_path)
        if self.inst.ins["sig"] != "PJIG":
            raise ValueError("%s is not a guitar-type instrument" % os.path.basename(instrument_path))
        self.lock = threading.RLock()
        self.clock = clock or time.perf_counter
        self._t0 = self.clock()
        self.mixer = Mixer(self.rate)
        self.map = MidiMap(first_fret_key=first_fret_key)
        self.on_text = on_text                       # callable(str), may be called from any thread
        self._voices, self._pressed = {}, set()
        self.bank = SlotBank()                       # three slots of four minutes; payload = a loaded song
        self.selected = 0                            # the slot the Start song button / S key plays
        self.engine = GuitarEngine(settings or Settings())
        self.engine.length_of = self._length
        self._lengths = {}
        if song_path:
            self.load_song(0, song_path)

    # ------------------------------------------------------------ helpers
    def now(self):
        return self.clock() - self._t0

    def _say(self, text):
        if text and self.on_text:
            self.on_text(text)

    def _sync_slots(self):
        self.engine.filled = self.bank.starts()
        self.engine.covered = self.bank.filled() - self.bank.starts()
        self.engine.slot_labels = self.bank.labels()

    def load_song(self, slot, path):
        """Put a guitar song in slot 0..2 (it may need the slot to its right too). Raises SlotError or ValueError
        with a sentence that says why it did not go in. Returns the song's title."""
        song = L.parse(open(path, "rb").read())
        if song["sig"] != "PJSG":
            raise ValueError("%s is not a guitar song" % os.path.basename(path))
        title = dict(song["meta"]).get(1, b"").decode("latin1") or os.path.basename(path)
        st0 = song["streams"][0]
        seconds = st0["nsamples"] / float(st0["rate"])
        self.bank.check(slot, seconds, title)           # fail before the slow decoding

        def pcm(i):
            st = song["streams"][i]
            x = np.array(A.decode_frames(st["data"], st["nsamples"]), dtype=np.float32) / 32768.0
            return resample(x, st["rate"], self.rate)
        payload = {"guide": SongGuide.from_song(song), "backing": pcm(0),
                   "guitar": pcm(1) if len(song["streams"]) == 2 else None, "path": path}
        with self.lock:
            need = self.bank.place(slot, seconds, title, payload)
            self._sync_slots()
        self.selected = slot
        self._say("%s is in slot %d%s, %s long" % (title, slot + 1, " and %d" % (slot + 2) if need == 2 else (
            " to %d" % (slot + need) if need > 2 else ""), minutes(seconds)))
        return title

    def clear_slot(self, slot):
        song = self.bank.song_at(slot)
        if song and self.engine.playing and self.selected == song[0]:
            self._run(self.engine.song_stop)
        with self.lock:
            title = self.bank.clear(slot)
            self._sync_slots()
        self._say("Slot %d cleared%s" % (slot + 1, ": " + title if title else " (it was empty)"))
        return title

    def load_defaults(self, hardware, songs_folder):
        """Clear the slots and load the songs this hardware comes with (see paperjamz.hardware). Changing the
        instrument sound never calls this. Returns the titles loaded; songs missing from the folder are skipped
        with a message."""
        from . import hardware as H
        key = H.lookup(hardware)
        for slot in range(N_SLOTS):
            if self.bank.song_at(slot):
                self.clear_slot(slot)
        loaded = []
        for slot, name in enumerate(H.default_songs(key)):
            path = None
            for suffix in ("_guitar.pjs", ".pjs"):
                cand = os.path.join(songs_folder, name + suffix)
                if os.path.isfile(cand):
                    path = cand
                    break
            if path is None:
                self._say("%s is not in the songs folder" % name)
                continue
            loaded.append(self.load_song(slot, path))
        return loaded

    def slot_paths(self):
        """{start slot: file path} of what is loaded, so a rebuilt player can load the same songs again."""
        out = {}
        for slot in sorted(self.bank.starts()):
            out[slot] = self.bank.song_at(slot)[3]["path"]
        return out

    @property
    def song_title(self):
        s = self.bank.song_at(self.selected)
        return s[1] if s else ""

    @property
    def guide(self):
        return self.engine.song

    def _voice(self, group, note, art):
        key = (group, note, art)
        if key not in self._voices:
            self._voices[key] = (self.inst.voice(group, note, art, self.rate, 0.0) / 32768.0).astype(np.float32) * INSTRUMENT_GAIN
        return self._voices[key]

    def _length(self, group, note, art):
        """Seconds of recording a sound has when played from the start. Needs no decoding, only the stream header."""
        key = (group, note, art)
        if key not in self._lengths:
            si, ratio, flags = self.inst.lookup(group, note, art)
            st = self.inst.ins["streams"][si]
            sec = (st["nsamples"] - 1) / (st["rate"] * ratio)
            self._lengths[key] = min(sec, 5 * DAMP_TAU) if flags & 0x10000 else sec     # palm-muted sounds die away fast
        return self._lengths[key]

    def _click(self, kind):
        key = ("click", kind)
        if key not in self._voices:
            idx = self.inst.ins["clicks"][0 if kind == "on" else 1]
            x, rate = self.inst.pcm(idx)
            self._voices[key] = (resample(x, rate, self.rate) / 32768.0).astype(np.float32)
        return self._voices[key]

    def _apply(self, cmds):
        """Turn engine commands into mixer actions. Sample preparation happens outside the audio lock."""
        prepared = []
        for c in cmds:
            if isinstance(c, Play):
                prepared.append((c, self._voice(c.group, c.note, c.art)))
            elif isinstance(c, Click):
                prepared.append((c, self._click(c.kind)))
            else:
                prepared.append((c, None))
        with self.lock:
            for c, x in prepared:
                if isinstance(c, Play):
                    self.mixer.play(x, int(c.start * self.rate), c.crossfade, c.legato)
                elif isinstance(c, Click):
                    self.mixer.click(x)
                elif isinstance(c, Damp):
                    self.mixer.damp()
                elif isinstance(c, Stop):
                    self.mixer.stop()
                elif isinstance(c, GuitarTrack):
                    self.mixer.gate(c.on, c.level)
                elif isinstance(c, SongStop):
                    self.mixer.song_stop()
        for c in cmds:
            if isinstance(c, SongStart):
                self._start_slot(c.slot, c.t)
            else:
                self._say(describe(c))

    def _run(self, fn, *args):
        with self.lock:
            cmds = fn(self.now(), *args)
        self._apply(cmds)
        return cmds

    # ------------------------------------------------------------ settings and song
    def configure(self, **kw):
        with self.lock:
            self.engine.s = self.engine.s.with_(**kw)

    @property
    def song_loaded(self):
        return len(self.bank) > 0

    @property
    def song_playing(self):
        return self.engine.playing

    def _start_slot(self, slot, t=None):
        """Begin the song that covers `slot`. Returns False (with a spoken reason) if there is none."""
        song = self.bank.song_at(slot)
        if song is None:
            self._say("Slot %d is empty" % (slot + 1))
            return False
        start, title, seconds, pay = song
        with self.lock:
            self.mixer.song_play(pay["backing"], pay["guitar"])
            self.engine.song = pay["guide"]
            cmds = self.engine.song_start(self.now() if t is None else t)
            self.selected = start
        self._apply(cmds)                            # the song's guitar track starts at once under Perfect Play
        self._say("Song started: %s. %s" % (title, "Chords with Perfect Play on" if self.engine.perfect_active()
                  else "Rhythm mode: this song has no guitar track for Perfect Play"))
        return True

    def song_toggle(self):
        """Start the selected slot's song, or stop the one that is playing (the Start song button and the S key)."""
        if self.engine.playing:
            self._run(self.engine.song_stop)
            return
        if not self.song_loaded:
            self._say("No song loaded")
            return
        if self.bank.song_at(self.selected) is None:
            self.selected = min(self.bank.filled())
        self._start_slot(self.selected)

    # ------------------------------------------------------------ input
    def midi_message(self, msg):
        """A mido-style message (type, note, velocity, control, value, pitch)."""
        t = msg.type
        if t == "note_on":
            return self._run(lambda now: self.map.note_on(self.engine, now, msg.note, msg.velocity))
        if t == "note_off":
            return self._run(lambda now: self.map.note_off(self.engine, now, msg.note))
        if t == "control_change":
            return self._run(lambda now: self.map.control(self.engine, now, msg.control, msg.value))
        if t == "pitchwheel":
            return self._run(lambda now: self.map.pitch_wheel(self.engine, now, msg.pitch + 8192))
        return []

    def key_down(self, name):
        if name in self._pressed:
            return []                                # ignore the operating system's key repeat
        self._pressed.add(name)
        e = self.engine
        if name in FRET_KEYS:
            return self._run(e.fret_down, FRET_KEYS.index(name) + 1)
        return {"space": lambda: self._run(e.strum, "down"), "enter": lambda: self._run(e.strum, "up"),
                "shift": lambda: self._run(e.palm_mute, True), "ctrl": lambda: self._run(e.octave, True),
                "m": lambda: self._run(e.mute), "p": lambda: self._run(e.toggle_perfect),
                "c": lambda: self._run(e.toggle_mode), "s": lambda: self.song_toggle() or [],
                "o": lambda: self._run(e.mode_press), "x": lambda: self._run(e.octave, True, 2),
                "up": lambda: self._run(e.bend, 1.0), "down": lambda: self._run(e.bend, -1.0),
                "v": lambda: self._run(e.mod, 1.0)}.get(name, lambda: [])()

    def key_up(self, name):
        self._pressed.discard(name)
        e = self.engine
        if name in FRET_KEYS:
            return self._run(e.fret_up, FRET_KEYS.index(name) + 1)
        return {"shift": lambda: self._run(e.palm_mute, False), "ctrl": lambda: self._run(e.octave, False),
                "x": lambda: self._run(e.octave, False, 2),
                "up": lambda: self._run(e.bend, 0.0), "down": lambda: self._run(e.bend, 0.0),
                "v": lambda: self._run(e.mod, 0.0)}.get(name, lambda: [])()

    # ------------------------------------------------------------ audio
    def render(self, frames):
        """The next `frames` mono float32 samples. Called from the audio thread (or directly in tests)."""
        with self.lock:
            due = self.engine.advance(self.now())
        if due:
            self._apply(due)                        # the Perfect Play mute, a settled chord change
        with self.lock:
            ratio = 2.0 ** (self.engine.pitch_cents(self.now()) / 1200.0)
            block = self.mixer.render(frames, ratio)
            finished = self.engine.playing and not self.mixer.song_running
        if finished:
            self._run(self.engine.song_stop)
            self._say("Song finished")
        return block

    def audio_callback(self, outdata, frames, time_info, status):
        outdata[:, 0] = self.render(frames)


# ---------------------------------------------------------------- command line
def _files(folder, sub, suffix):
    """Files in folder/sub ending in suffix, case-insensitive, each listed once (Windows ignores case)."""
    d = os.path.join(folder, sub)
    try:
        names = os.listdir(d)
    except OSError:
        return []
    seen, out = set(), []
    for n in sorted(names, key=str.lower):
        if n.lower().endswith(suffix) and os.path.normcase(n) not in seen:
            seen.add(os.path.normcase(n))
            out.append(os.path.join(d, n))
    return out


def guitar_instruments(folder):
    out = []
    for f in _files(folder, "instruments", ".pji"):
        try:
            with open(f, "rb") as fh:
                if fh.read(4) == b"PJIG":
                    out.append(f)
        except OSError:
            pass
    return out


def guitar_songs(folder):
    return _files(folder, "songs", "_guitar.pjs")


_MIDI = {"backend": None}


def midi_inputs():
    """(names, problem). problem is a sentence explaining why the list is empty, or None.

    Tries mido (with python-rtmidi) first, then on Windows the built-in WinMM input in paperjamz.winmidi, which
    needs no packages. The backend that worked is remembered for open_midi()."""
    names = backend = problem = None
    try:
        import mido
    except ImportError:
        mido = None
        problem = "the mido package is not installed (pip install mido python-rtmidi)"
    if mido is not None:
        try:
            names, backend = list(mido.get_input_names()), "mido"
        except Exception as e:                               # usually python-rtmidi missing or failing to load
            problem = "%s: %s. Try: pip install python-rtmidi" % (type(e).__name__, e)
    if names is None and sys.platform.startswith("win"):
        try:
            from . import winmidi
            names, backend = winmidi.get_input_names(), "winmm"
        except Exception as e:
            problem = "%s; the Windows MIDI fallback failed too: %s" % (problem, e)
    if names is None:
        _MIDI["backend"] = None
        return [], "MIDI is unavailable: %s." % problem
    _MIDI["backend"] = backend
    if not names:
        return [], ("No MIDI input devices found. Connect the keyboard, close any program that may be holding it "
                    "(a DAW, for example), then use Refresh MIDI devices.")
    return names, None


def open_midi(name, callback):
    """Open a MIDI input by name (or number) and call callback(message) for each message. Returns a port with .close()."""
    if _MIDI["backend"] is None:
        midi_inputs()
    if _MIDI["backend"] == "mido":
        import mido
        names = list(mido.get_input_names())
        if isinstance(name, int) or str(name).isdigit():
            name = names[int(name)]
        return mido.open_input(name, callback=callback)
    if _MIDI["backend"] == "winmm":
        from . import winmidi
        return winmidi.open_input(name, callback)
    raise OSError("no MIDI backend is available")


def output_devices():
    """([(index, "name (host API)")], problem). problem explains an empty list, or is None."""
    try:
        import sounddevice as sd
    except ImportError:
        return [], "Audio is unavailable: the sounddevice package is not installed (python -m pip install sounddevice)."
    except OSError as e:                                     # the PortAudio library did not load
        return [], "Audio is unavailable: sounddevice could not load PortAudio (%s)." % e
    try:
        apis = sd.query_hostapis()
        devs = [(i, "%s (%s)" % (d["name"], apis[d["hostapi"]]["name"]))
                for i, d in enumerate(sd.query_devices()) if d["max_output_channels"] > 0]
    except Exception as e:
        return [], "Audio is unavailable: %s: %s." % (type(e).__name__, e)
    return devs, (None if devs else "No audio output devices were found.")


def find_file(name, data, sub, suffixes):
    if os.path.isfile(name):
        return name
    for suf in suffixes:
        cand = os.path.join(data or "", sub, name + suf)
        if os.path.isfile(cand):
            return cand
    raise SystemExit("cannot find %r (use a file path, or --data with the Paper Jamz folder)" % name)


def run_cli(args):
    if args.list_devices:
        devs, why = output_devices()
        print("\n".join("%d: %s" % d for d in devs) if devs else why)
        return 0
    if args.list_midi:
        names, why = midi_inputs()
        print("\n".join("%d: %s" % (i, n) for i, n in enumerate(names)) if names else why)
        return 0
    try:
        import sounddevice as sd
    except (ImportError, OSError) as e:
        raise SystemExit("real-time audio needs the sounddevice package (pip install sounddevice): %s" % e)
    if not args.instrument:
        raise SystemExit("give an instrument (a .pji file, or a name with --data)")
    inst = find_file(args.instrument, args.data, "instruments", (".pji",))
    player = Player(inst, None, rate=args.rate, first_fret_key=args.first_fret, on_text=print)
    if getattr(args, "hardware", None):
        from . import hardware as H
        try:
            player.load_defaults(args.hardware, os.path.join(args.data or "", "songs"))
        except ValueError as e:
            raise SystemExit(str(e))
    for spec in args.song or []:
        name, _, at = spec.rpartition("@")
        if not _ or not at.isdigit():
            name, at = spec, ""
        path = find_file(name, args.data, "songs", ("_guitar.pjs", ".pjs"))
        try:
            if at:
                player.load_song(int(at) - 1, path)
            else:                                           # the first slot where it fits
                st = L.parse(open(path, "rb").read())["streams"][0]
                slot = player.bank.first_fit(st["nsamples"] / float(st["rate"]))
                if slot is None:
                    raise SlotError("No slot has room for %s" % name)
                player.load_song(slot, path)
        except (SlotError, ValueError) as e:
            raise SystemExit(str(e))
    port = None
    if args.midi is not None:
        port = open_midi(args.midi, player.midi_message)
        print("MIDI input:", args.midi)
    print("MIDI layout:")
    print("\n".join("  " + line for line in player.map.layout_text()))
    print("  Pitch wheel bends, mod wheel is vibrato.")
    print("Type s then Enter to start or stop the selected song, o for the mode button, p or c for the toggles, q to quit.")
    with sd.OutputStream(samplerate=args.rate, channels=1, dtype="float32", blocksize=args.block,
                         device=(int(args.device) if args.device and args.device.isdigit() else args.device), callback=player.audio_callback, latency="low"):
        for line in sys.stdin:
            k = line.strip().lower()
            if k == "q":
                break
            if k in ("s", "p", "c", "m", "o"):
                player.key_down(k)
                player.key_up(k)
    if port is not None:
        port.close()
    return 0
