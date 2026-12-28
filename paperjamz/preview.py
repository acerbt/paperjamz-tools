"""paperjamz.preview - hear and read what a song's events will do, through the same engine the guitar logic lives in.

The input is the 8-byte event records (from a shipped .pjs or from compose.events_from_score). They are read back
with the very functions that read shipped songs (`pjs.chords_and_cues`, `pjs.key_changes`), turned into a
`SongGuide`, and a `GuitarEngine` is driven through the song with a scripted strummer. What comes out is the list of
commands the engine would send to the sound hardware: which chord, which recording row, down or up.

Guitar: rhythm mode (chords mode with Perfect Play off), the way a song with no separate guitar track plays.
Drums: the kit's own groove, repeated at the song's tempo map (the kit follows the song's tempo [ears]).

The audio renders need numpy and an instrument (.pji); the text parts need nothing.
"""
from dataclasses import dataclass, field

from . import pjs
from .compose import Curve
from .export import _split_meta
from .guitar_engine import GuitarEngine, Play, Settings, SongGuide

EVENT_RATE = pjs.EVENT_RATE


def _song(events, streams=1):
    return {"events": [(1, list(events))], "streams": [None] * streams}


def guide_from_events(events, has_guitar_track=False):
    return SongGuide.from_song(_song(events, 2 if has_guitar_track else 1))


def tempo_changes(events):
    """[(seconds, microseconds per quarter)] from the tempo records of an event list; 120 BPM if there are none."""
    tempos, _, _ = _split_meta(list(events))
    out = [(t / EVENT_RATE, us) for t, us in sorted(tempos)]
    if not out or out[0][0] > 0:
        out.insert(0, (0.0, 500000))
    return out


# ---------------------------------------------------------------- guitar
@dataclass
class GuitarPreview:
    guide: SongGuide
    strums: list                  # seconds
    commands: list = field(default_factory=list)
    end: float = 0.0

    @property
    def plays(self):
        return [c for c in self.commands if isinstance(c, Play)]


def strum_times(events, style="auto", guide=None, end=None):
    """When the scripted player strums. 'cues' = at every strum cue (CC 85), 'chords' = once at each chord start,
    'beats' / 'eighths' = on the beat grid of the tempo map, 'auto' = cues when the song has them, else beats."""
    guide = guide or guide_from_events(events)
    tempo = tempo_changes(events)
    curve = Curve(tempo)
    end = end if end is not None else max((r[0] for r in events), default=0) / EVENT_RATE
    if style == "auto":
        style = "cues" if guide.cues else "beats"
    if style == "cues":
        return sorted(guide.cues)
    if style == "chords":
        return [c[0] for c in guide.chords]
    if style in ("beats", "eighths"):
        step = 0.5 if style == "eighths" else 1.0
        out, k = [], 0
        while True:
            t = curve.seconds(k * step)
            if t > end:
                return out
            out.append(t)
            k += 1
    raise ValueError("strum style must be auto, cues, chords, beats or eighths")


def preview_guitar(events, strum="auto", has_guitar_track=False, settings=None, end=None):
    """Run the song through the engine in rhythm mode. Returns a GuitarPreview with every command produced."""
    guide = guide_from_events(events, has_guitar_track)
    end = end if end is not None else max((r[0] for r in events), default=0) / EVENT_RATE
    times = strum_times(events, strum, guide, end)
    eng = GuitarEngine((settings or Settings()).with_(mode="chords", perfect_play=False), song=guide)
    cmds = list(eng.song_start(0.0, defaults=False))
    ticks = sorted({(t, 1) for t in times} | {(c[0], 0) for c in guide.chords})
    for t, is_strum in ticks:
        cmds += eng.strum(t) if is_strum else eng.advance(t)
    cmds += eng.song_stop(end)
    return GuitarPreview(guide, times, cmds, end)


_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def _clock(sec):
    m, s = divmod(sec, 60)
    return "%d:%05.2f" % (m, s)


def guitar_report(pv, limit=None):
    """Plain text: what plays when. Chord changes that happen under a ringing strum are marked 'follows'."""
    plays = pv.plays
    lines = ["%d strums, %d chords in the song, %d strum cues" % (len(pv.strums), len(pv.guide.chords), len(pv.guide.cues))]
    if not pv.guide.chords:
        lines.append("the song has no chords: a strum in rhythm mode would have nothing to play")
    shown = plays if limit is None else plays[:limit]
    for p in shown:
        root = _NAMES[p.note % 12]
        lines.append("%s  %s%s  %s  row %d  %s%s" % (_clock(p.t), root, "m" if p.group == "minor" else "", p.art, p.note,
                     p.group, "  follows the song's chord change" if p.legato else ""))
    if limit is not None and len(plays) > limit:
        lines.append("... %d more" % (len(plays) - limit))
    # coverage: how long the strummer waits between a chord change and the first strum that sounds it
    gaps = []
    st = sorted(pv.strums)
    for t, _, _ in pv.guide.chords:
        nxt = next((s for s in st if s >= t - 1e-6), None)
        if nxt is not None:
            gaps.append(nxt - t)
    if gaps:
        lines.append("a new chord is first strummed %.2f s after it starts on average, at worst %.2f s"
                     % (sum(gaps) / len(gaps), max(gaps)))
    off_cue = sum(1 for t, _, _ in pv.guide.chords if not any(abs(t - c) < 0.005 for c in pv.guide.cues))
    if pv.guide.cues:
        lines.append("%d of %d chord changes do not fall on a strum cue (the shipped songs do this too)" % (off_cue, len(pv.guide.chords)))
    return "\n".join(lines)


def render_guitar(pv, instrument_path, out_path, backing=None, backing_rate=None, out_rate=18750):
    """Mix the engine's commands through a guitar .pji into a WAV; `backing` (float samples) is mixed underneath."""
    import numpy as np
    from . import sim
    from .wavio import write_wav
    inst = sim.Instrument(instrument_path)
    mix = sim.render_commands(inst, pv.commands, out_rate)
    if backing is not None:
        b = sim.resample(np.asarray(backing, dtype=np.float32), backing_rate or out_rate, out_rate) * 0.6
        n = max(len(b), len(mix))
        out = np.zeros(n, dtype=np.float32)
        out[:len(b)] += b
        out[:len(mix)] += mix
        mix = out
    peak = float(np.abs(mix).max()) if len(mix) else 0.0
    if peak > 0:
        mix = mix / max(1.0, peak) * 0.89 * 32767
    write_wav(out_path, mix.astype("int32").tolist(), out_rate)
    return len(mix) / out_rate


# ---------------------------------------------------------------- drums
def drum_report(events):
    """Plain text: tempo map and what the kit will be asked to do."""
    tempo = tempo_changes(events)
    _, sigs, _ = _split_meta(list(events))
    end = max((r[0] for r in events), default=0) / EVENT_RATE
    cur = Curve(tempo)
    lines = ["%s long, %d tempo %s, %.0f quarter notes in total" % (_clock(end), len(tempo), "setting" if len(tempo) == 1 else "settings",
                                                                       cur.quarters(end))]
    for s, us in tempo:
        lines.append("  from %s: %.1f BPM" % (_clock(s), 60e6 / us))
    if sigs:
        lines.append("  time signature %d/%d" % (sigs[0][1], 1 << sigs[0][2]))
    lines.append("the kit plays its own groove (2 bars of 4/4, with fills) at this tempo; the song carries no per-hit drum events")
    return "\n".join(lines)


def render_drums(events, kit_path, out_path, pattern=0, out_rate=18750, metronome=False):
    """Loop one of the kit's grooves across the song at the song's tempo map and write a WAV."""
    import numpy as np
    from . import pji, sim
    from .wavio import write_wav
    kit = sim.Kit(kit_path)
    m = pji.pjid_model(open(kit_path, "rb").read())
    pat = m["patterns"][pattern]["main"]
    ticks_per = m["pat_ticks"]
    end = max((r[0] for r in events), default=0) / EVENT_RATE
    curve = Curve(tempo_changes(events))
    mix = np.zeros(int((end + 4.0) * out_rate), dtype=np.float32)
    open_hat = None
    k = 0
    while curve.seconds(k * ticks_per / sim.PPQ) < end:
        base = k * ticks_per
        for t, st, d1, d2, _ in sorted(pat, key=lambda e: e[0]):
            if st & 0xF0 != 0x90 or d2 == 0:
                continue
            sec = curve.seconds((base + t) / sim.PPQ)
            if sec >= end:
                continue
            i = int(sec * out_rate)
            v = kit.hit(d1, d2, out_rate)
            if d1 in (42, 44) and open_hat is not None:
                oi, ov = open_hat
                if i - oi < len(ov):
                    ov[i - oi:] = 0
            if d1 == 46:
                open_hat = (i, v)
            seg = mix[i:i + len(v)]
            seg += v[:len(seg)]
        k += 1
    if metronome:
        q = 0
        while curve.seconds(q) < end:
            h = sim.metronome_hit(m, kit, accent=(q % 4 == 0), out_rate=out_rate)
            i = int(curve.seconds(q) * out_rate)
            seg = mix[i:i + len(h)]
            seg += h[:len(seg)]
            q += 1
    peak = float(np.abs(mix).max())
    if peak > 0:
        mix = mix / max(1.0, peak) * 0.89 * 32767
    write_wav(out_path, mix.astype("int32").tolist(), out_rate)
    return len(mix) / out_rate
