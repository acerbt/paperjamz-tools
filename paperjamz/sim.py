"""paperjamz.sim - functional simulator core (needs numpy) for Paper Jamz Pro guitar-type instruments.

Column layout of a .pji note row (confirmed by the user, 2026-12-19):
    group   : 0 = single note, 1 = major chord, 2 = minor chord       (columns 0-3, 4-7, 8-11)
    within  : 0 = strum 1 (UP), 1 = strum 2 (DOWN), 2 = palm-mute 1, 3 = palm-mute 2
              [ears, 2027-01-01: the user knows the stock sounds; in garage, stream 16 (column 4 = strum 1) is the up strum and
              stream 23 (column 5 = strum 2) the down strum. The palm-mute pair is assumed to follow the same order (up, down);
              the two columns hold the same sample in every stock instrument, so it makes no audible difference there.]
Row = MIDI note of the chord root / single note (40..99).
Entry flag 0x10000 = palm-mute damping applied by the player (set on note-group palm columns).
"""
import numpy as np

from . import adpcm as A
from . import pji as P
from . import pjs as L

PPQ = 960          # ticks per quarter note in kit rhythm data (a groove = 7680 ticks = 2 bars of 4/4)
GROUP = {"note": 0, "major": 1, "minor": 2}
ART = {"up": 0, "down": 1, "palm_up": 2, "palm_down": 3}


class Instrument:
    def __init__(self, path):
        self.ins = P.parse(open(path, "rb").read())
        self.title = self.ins["title"]
        self._cache = {}

    def pcm(self, stream_idx):
        if stream_idx not in self._cache:
            st = self.ins["streams"][stream_idx]
            self._cache[stream_idx] = (np.array(A.decode_frames(st["data"], st["nsamples"]), dtype=np.float32), st["rate"])
        return self._cache[stream_idx]

    def lookup(self, group, note, art):
        col = GROUP[group] * 4 + ART[art]
        si, ratio, flags = P.entry(self.ins, note, col)
        return si, ratio, flags

    def voice(self, group, note, art, out_rate, start=0.0):
        """Render one triggered sound to out_rate (float32 mono, +-32768 scale), beginning `start` seconds into it."""
        si, ratio, flags = self.lookup(group, note, art)
        x, rate = self.pcm(si)
        step = ratio * rate / out_rate                       # source samples per output sample
        n = int((len(x) - 1) / step)
        pos = np.arange(n) * step
        y = np.interp(pos, np.arange(len(x)), x).astype(np.float32)
        if flags & 0x10000:                                   # palm-mute damping
            t = np.arange(n) / out_rate
            y *= np.exp(-t / 0.18).astype(np.float32)
        if start > 0:
            y = y[int(start * out_rate):]
        return y


def song_streams(path):
    s = L.parse(open(path, "rb").read())
    return s


def resample(x, rate, out_rate):
    n = int(len(x) * out_rate / rate)
    return np.interp(np.arange(n) * rate / out_rate, np.arange(len(x)), x).astype(np.float32)


def chord_timeline(song):
    c, q = L.chords_and_cues(song)
    return c, q


def _old_chord_timeline(song):
    """-> (chords [(t_sec, root, quality)], cues [t_sec]) from a guitar song's event track (18750 Hz timebase)."""
    recs = song["events"][0][1]
    by = {}
    for t, a, b, c, d in recs:
        by.setdefault(t, []).append((a, b, c))
    chords, cues = [], []
    for t in sorted(by):
        ons = sorted(b for a, b, c in by[t] if a == 0x90 and c > 0)
        if ons:
            iv = ons[1] - ons[0] if len(ons) > 1 else 4
            chords.append((t / 18750.0, ons[0], "minor" if iv == 3 else "major"))
        if any(a == 0xB0 and b == 0x55 for a, b, c in by[t]):
            cues.append(t / 18750.0)
    return chords, cues


class Kit(Instrument):
    """Drum kit (PJID): GM percussion notes 35..57, two identical columns per note."""
    def hit(self, note, vel=127, out_rate=18750):
        note = min(max(note, self.ins["lo"]), self.ins["hi"])
        si, ratio, flags = P.entry(self.ins, note, 0)
        x, rate = self.pcm(si)
        step = ratio * rate / out_rate
        n = int((len(x) - 1) / step)
        y = np.interp(np.arange(n) * step, np.arange(len(x)), x).astype(np.float32)
        return y * (vel / 127.0)


def render_pattern(kit, events, bpm=110.0, out_rate=18750, tail=5.0, ppq=PPQ):
    """events: [(tick, status, d1, d2, d3)] -> float32 mono. Closed/pedal hat chokes open hat (46)."""
    sec = lambda t: t / ppq * 60.0 / bpm
    end = max(e[0] for e in events) if events else 0
    out = np.zeros(int((sec(end) + tail) * out_rate), dtype=np.float32)
    open_hat = None
    for t, st, d1, d2, d3 in sorted(events, key=lambda e: e[0]):
        if st & 0xF0 != 0x90 or d2 == 0:
            continue
        i = int(sec(t) * out_rate)
        v = kit.hit(d1, d2, out_rate)
        if d1 in (42, 44) and open_hat is not None:          # hi-hat choke
            o_i, o_v = open_hat
            keep = i - o_i
            if keep < len(o_v):
                o_v[keep:] = 0
        if d1 == 46:
            open_hat = (i, v)
        seg = out[i:i + len(v)]
        seg += v[:len(seg)]
    return out


def _write(path, mix, rate):
    from .wavio import write_wav
    mix = mix / max(1.0, float(np.abs(mix).max())) * 0.89 * 32767
    write_wav(path, mix.astype("int32").tolist(), rate)


def render_perfect_play(song_path, instrument_path, out_path, with_backing=True, out_rate=18750):
    """Strum the guitar song's current chord at every CC85 cue; monophonic voice (12 ms crossfade)."""
    song = L.parse(open(song_path, "rb").read())
    ins = Instrument(instrument_path)
    chords, cues = L.chords_and_cues(song)
    st0 = song["streams"][0]
    back = resample(np.array(A.decode_frames(st0["data"], st0["nsamples"]), dtype=np.float32), st0["rate"], out_rate)
    total = len(back)
    guitar = np.zeros(total + out_rate * 12, dtype=np.float32)
    fade = int(0.012 * out_rate)
    voices, cur, ci, k = [], None, 0, 0
    for t in cues:
        while ci < len(chords) and chords[ci][0] <= t + 1e-6:
            cur = chords[ci]; ci += 1
        if cur is None:
            continue
        v = ins.voice(cur[2], cur[1], "down" if k % 2 == 0 else "up", out_rate)
        k += 1
        i = int(t * out_rate)
        if voices:                                  # monophonic: choke the previous strum
            ps, pv = voices[-1]
            keep = i - ps + fade
            if keep < len(pv):
                pv = pv[:max(keep, 0)].copy()
                if len(pv) >= fade:
                    pv[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
                voices[-1] = (ps, pv)
        voices.append((i, v))
    for i, v in voices:
        guitar[i:i + len(v)] += v * 0.9
    mix = guitar[:total] + (back * 0.7 if with_backing else 0)
    _write(out_path, mix, out_rate)


def render_kit_grooves(kit_path, out_path, bpm=110.0, out_rate=18750):
    """Render a kit's four built-in grooves (2 bars each, played four times)."""
    m = P.pjid_model(open(kit_path, "rb").read())
    kit = Kit(kit_path)
    n = int(m["pat_ticks"] / PPQ * 60 / bpm * out_rate)
    parts = []
    for p in m["patterns"]:
        seg = render_pattern(kit, p["main"], bpm=bpm, out_rate=out_rate)[:n]
        parts += [seg] * 4
    _write(out_path, np.concatenate(parts), out_rate)


def metronome_hit(kit_model, kit, accent, out_rate=18750):
    """The metronome tick is the shorter of the kit's two clicks, the equivalent of the guitars' OFF click [ears]; accent = louder."""
    st = kit_model["streams"]
    si = min((c[0] for c in kit_model["clicks"]), key=lambda i: st[i]["nsamples"] / st[i]["rate"])   # the shorter click
    x, rate = kit.pcm(si)
    y = np.interp(np.arange(int((len(x) - 1) * out_rate / rate)) * rate / out_rate, np.arange(len(x)), x).astype(np.float32)
    return y * (1.0 if accent else 0.5)


def render_metronome(kit_path, bpm=110.0, bars=2, out_rate=18750):
    """The built-in metronome track: a tick every beat, accent on each bar's first beat."""
    m = P.pjid_model(open(kit_path, "rb").read())
    kit = Kit(kit_path)
    out = np.zeros(int(bars * 4 * 60.0 / bpm * out_rate) + out_rate, dtype=np.float32)
    for t, st, n, v, _ in m["metronome"]:
        if st == 0x90 and v and t < bars * 3840:
            i = int(t / PPQ * 60.0 / bpm * out_rate)
            h = metronome_hit(m, kit, accent=(n == 2), out_rate=out_rate)
            out[i:i + len(h)] += h[:len(out) - i]
    return out


class Looper:
    """The drum 'record' feature: a temporary 2-bar loop with overdub (as described by the owner).

    Hits are placed at their position inside the loop; recording again while the loop plays layers more hits.
    `kit` is anything with .hit(note, vel, out_rate) -> float32 array."""

    def __init__(self, kit, bpm=110.0, bars=2, out_rate=18750):
        self.kit, self.bpm, self.bars, self.rate = kit, bpm, bars, out_rate
        self.hits = []                                   # (position in loop, seconds; note; velocity)

    @property
    def loop_seconds(self):
        return self.bars * 4 * 60.0 / self.bpm

    def record(self, t_seconds, note, vel=127):
        """t_seconds: time since recording started; wraps into the loop, so overdubbing is just calling again."""
        self.hits.append((t_seconds % self.loop_seconds, note, vel))

    def clear(self):
        self.hits = []

    def render(self, loops=2, tail=3.0):
        n = int(self.loop_seconds * self.rate)
        out = np.zeros(n * loops + int(tail * self.rate), dtype=np.float32)
        for k in range(loops):
            for t, note, vel in self.hits:
                i = k * n + int(t * self.rate)
                h = self.kit.hit(note, vel, self.rate)
                seg = out[i:i + len(h)]
                seg += h[:len(seg)]
        return out


def render_commands(inst, commands, out_rate=18750, tail=3.0):
    """Offline mix of guitar-engine commands (paperjamz.guitar_engine) through an Instrument.
    Monophonic: each Play fades the previous sound out over its crossfade; a legato Play also fades in.
    Click commands mix the instrument's ON / OFF click. Pitch (bend, vibrato) and GuitarTrack (the song's own guitar) are not rendered."""
    from .guitar_engine import Play, Damp, Stop, Click
    cmds = sorted((c for c in commands if isinstance(c, (Play, Damp, Stop, Click))), key=lambda c: c.t)
    if not cmds:
        return np.zeros(0, dtype=np.float32)
    mix = np.zeros(int((cmds[-1].t + tail) * out_rate) + 1, dtype=np.float32)
    cur = [None]                                          # (first index, signal)

    def add(i0, seg):
        seg = seg[:max(0, len(mix) - i0)]
        mix[i0:i0 + len(seg)] += seg

    def close(ic, fade, damp=False):
        if cur[0] is None:
            return
        i0, y = cur[0]
        cur[0] = None
        n = ic - i0
        if n >= len(y):
            return add(i0, y)
        if damp:
            seg = y.copy()
            seg[n:] *= np.exp(-np.arange(len(y) - n) / (0.18 * out_rate)).astype(np.float32)
            return add(i0, seg)
        nf = max(1, int(fade * out_rate))
        seg = y[:n + nf].copy()
        k = len(seg) - n
        if k > 0:
            seg[n:] *= np.linspace(1.0, 0.0, k, dtype=np.float32)
        add(i0, seg)

    for c in cmds:
        ic = int(c.t * out_rate)
        if isinstance(c, Play):
            had = cur[0] is not None
            close(ic, c.crossfade)
            y = inst.voice(c.group, c.note, c.art, out_rate, c.start)
            if c.legato and had and len(y):
                nf = min(len(y), max(1, int(c.crossfade * out_rate)))
                y = y.copy()
                y[:nf] *= np.linspace(0.0, 1.0, nf, dtype=np.float32)
            cur[0] = (ic, y)
        elif isinstance(c, Click):                         # the instrument's ON / OFF click, mixed over the top
            idx = inst.ins["clicks"][0 if c.kind == "on" else 1]
            x, rate = inst.pcm(idx)
            add(ic, resample(x, rate, out_rate))
        elif isinstance(c, Damp):
            close(ic, 0.0, damp=True)
        else:
            close(ic, 0.012)
    close(len(mix), 0.0)
    return mix
