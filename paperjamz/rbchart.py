"""paperjamz.rbchart - read Rock Band style notes.mid charts: which notes need a strum, and real pitches from Pro Guitar.

Conventions (community documentation of Harmonix's .mid chart format, https://thenathannator.github.io/GuitarGame_ChartFormats/,
checked on 2026-12-27; every number below is from there, not from this project's own measurement):

5-fret guitar tracks (PART GUITAR, PART BASS, PART RHYTHM, PART GUITAR COOP, PART KEYS)
    Per difficulty, notes are: open (base), green..orange (base+1..base+5), force HOPO (base+6), force strum (base+7),
    with base 59 Easy, 71 Medium, 83 Hard, 95 Expert (so Expert gems are 96..100). Open notes only count with an
    [ENHANCED_OPENS] text event. Note 104 marks tap notes; so does the Phase Shift SysEx 50 53 00 00 <diff> 04 <on/off> F7.
    Gems whose starts are within 10 ticks form one chord at the earliest start.
    A gem is a strum by default; it becomes a hammer-on/pull-off (needs no strum) when it is within
    (resolution / 3) + 1 ticks of the previous gem, is a single note, and is not in the previous gem's lane. A force-HOPO
    marker note covering the gem makes it a HOPO, a force-strum marker makes it a strum. Tap notes need no strum.
    [assumed here, the page does not say] after a chord, a single note is a HOPO only if its lane is not in the chord.

Pro Guitar tracks (PART REAL_GUITAR 17 frets, PART REAL_GUITAR_22)
    Per difficulty, notes base+0..base+5 are the six strings low E to high e, with base 24 Easy, 48 Medium, 72 Hard,
    96 Expert. The fret is the note-on velocity minus 100. Standard tuning E A D G B E is assumed (MIDI 40 45 50 55 59 64).
"""
from dataclasses import dataclass

from . import smf as S

BASE = {"easy": 59, "medium": 71, "hard": 83, "expert": 95}
PRO_BASE = {"easy": 24, "medium": 48, "hard": 72, "expert": 96}
STANDARD_TUNING = (40, 45, 50, 55, 59, 64)
FIVE_FRET = ("PART GUITAR", "PART RHYTHM", "PART GUITAR COOP", "PART BASS")
PRO = ("PART REAL_GUITAR_22", "PART REAL_GUITAR", "PART REAL_BASS", "PART REAL_BASS_22")
KNOWN = FIVE_FRET + PRO + ("PART KEYS", "PART DRUMS", "PART VOCALS", "EVENTS", "BEAT", "VENUE", "PART REAL_KEYS_X")
LANES = ("green", "red", "yellow", "blue", "orange")


class ChartError(ValueError):
    pass


def difficulty(name):
    d = (name or "expert").lower()
    d = {"x": "expert", "e": "easy", "m": "medium", "h": "hard"}.get(d, d)
    if d not in BASE:
        raise ChartError("difficulty must be easy, medium, hard or expert")
    return d


def is_chart(m):
    """True when the file looks like a Rock Band / Clone Hero chart (has PART tracks or a BEAT/EVENTS track)."""
    names = {t.name.strip().upper() for t in m.tracks}
    return bool(names & set(KNOWN)) and any(n.startswith("PART ") for n in names)


def find_track(m, name=None, candidates=FIVE_FRET):
    """Track index by exact name (case-insensitive) or by position 1.., or the first of `candidates` that exists."""
    if name:
        if str(name).isdigit() and 1 <= int(name) <= len(m.tracks):
            return int(name) - 1
        for i, t in enumerate(m.tracks):
            if t.name.strip().upper() == str(name).strip().upper():
                return i
        raise ChartError("no track named %r (tracks: %s)" % (name, ", ".join(repr(t.name) for t in m.tracks)))
    for c in candidates:
        for i, t in enumerate(m.tracks):
            if t.name.strip().upper() == c:
                return i
    raise ChartError("none of %s found" % ", ".join(candidates))


@dataclass(frozen=True)
class Gem:
    tick: int
    end: int
    lanes: frozenset                 # 0..4 (5 = open)
    strum: bool                      # needs a strum
    hopo: bool = False
    tap: bool = False
    forced: str = ""                 # "", "hopo" or "strum"

    @property
    def chord(self):
        return len(self.lanes) > 1


def _intervals(notes, key):
    return [(n.start, max(n.end, n.start + 1)) for n in notes if n.note == key]


def _inside(tick, ivs):
    return any(a <= tick < b for a, b in ivs)


def _ps_sysex(track, diff_index):
    """Phase Shift SysEx tap phrases: [(start, end)] for this difficulty (or all)."""
    out, start = [], None
    for e in track.events:
        if e.status in (0xF0, 0xF7) and e.data[:4] == b"PS\x00\x00" and len(e.data) >= 7 and e.data[5] == 4:
            if e.data[4] in (0xFF, diff_index):
                if e.data[6]:
                    start = e.tick if start is None else start
                elif start is not None:
                    out.append((start, max(e.tick, start + 1)))
                    start = None
    if start is not None:
        out.append((start, 1 << 60))
    return out


def gems(m, track=None, diff="expert", threshold=None):
    """The gems of a 5-fret track at one difficulty, with strum/HOPO/tap decided by the Rock Band rules above."""
    diff = difficulty(diff)
    idx = find_track(m, track)
    tr = m.tracks[idx]
    base = BASE[diff]
    thr = threshold if threshold is not None else m.ppq // 3 + 1
    enhanced = any(e.status == 0xFF and e.d1 in (0x01, 0x05, 0x06) and b"ENHANCED_OPENS" in e.data.upper() for e in tr.events)
    notes = tr.notes()
    lane_notes = [n for n in notes if base + (0 if enhanced else 1) <= n.note <= base + 5]
    if not lane_notes:
        raise ChartError("%r has no notes on %s (is that the right track and difficulty?)" % (tr.name, diff))
    lane_notes.sort(key=lambda n: (n.start, n.note))
    groups = []                                                 # snap notes within 10 ticks into a chord at the first start
    for n in lane_notes:
        if groups and n.start - groups[-1][0].start <= 10:
            groups[-1].append(n)
        else:
            groups.append([n])
    f_hopo, f_strum = _intervals(notes, base + 6), _intervals(notes, base + 7)
    taps = _intervals(notes, 104) + _ps_sysex(tr, list(BASE).index(diff))
    out, prev = [], None
    for g in groups:
        tick = g[0].start
        lanes = frozenset(n.note - base - 1 if n.note > base else 5 for n in g)
        end = max(n.end for n in g)
        forced = "hopo" if _inside(tick, f_hopo) else ""
        if _inside(tick, f_strum):
            forced = "strum" if not forced else ""              # both at once: leave the note as it naturally is
        tap = _inside(tick, taps)
        natural_hopo = (prev is not None and tick - prev.tick <= thr and len(lanes) == 1 and not (lanes & prev.lanes))
        if forced == "hopo":
            hopo = prev is not None
        elif forced == "strum":
            hopo = False
        else:
            hopo = natural_hopo
        gem = Gem(tick, end, lanes, strum=not (hopo or tap), hopo=hopo and not tap, tap=tap, forced=forced)
        out.append(gem)
        prev = gem
    return out


def cue_times(m, tm, track=None, diff="expert", which="strums", threshold=None):
    """Strum-cue times (seconds). which: 'strums' = gems that need a strum (HOPOs and taps are skipped, the way a player
    plays them), 'gems' = every gem, 'chords' = only the gems that are chords."""
    gs = gems(m, track, diff, threshold)
    if which == "strums":
        gs = [g for g in gs if g.strum]
    elif which == "chords":
        gs = [g for g in gs if g.chord]
    elif which != "gems":
        raise ChartError("which must be strums, gems or chords")
    return [tm.seconds(g.tick) for g in gs]


def summary(m):
    """One line per track that is part of a Rock Band chart: kind, difficulties present, gem counts."""
    out = []
    for i, t in enumerate(m.tracks):
        nm = t.name.strip().upper()
        notes = t.notes()
        have = {n.note for n in notes}
        if nm in FIVE_FRET + ("PART KEYS",):
            ds = [d for d, b in BASE.items() if any(b + 1 <= x <= b + 5 for x in have)]
            cnt = {d: sum(1 for n in notes if BASE[d] + 1 <= n.note <= BASE[d] + 5) for d in ds}
            out.append((i + 1, t.name, "5-fret gems (button notes, no pitches)", ", ".join("%s %d" % (d, cnt[d]) for d in ds) or "no notes"))
        elif nm in PRO:
            ds = [d for d, b in PRO_BASE.items() if any(b <= x <= b + 5 for x in have)]
            out.append((i + 1, t.name, "Pro guitar/bass (real strings and frets)", ", ".join(ds) or "no notes"))
        elif nm == "PART DRUMS":
            out.append((i + 1, t.name, "drums", ""))
        elif nm == "PART VOCALS":
            out.append((i + 1, t.name, "vocals (pitched notes)", "%d notes" % len(notes)))
        elif nm in ("EVENTS", "BEAT", "VENUE"):
            out.append((i + 1, t.name, "chart bookkeeping (sections, beat markers, camera)", ""))
    return out


def pro_notes(m, tm, track=None, diff="expert", tuning=STANDARD_TUNING):
    """[(start_s, end_s, midi pitch, velocity, channel)] from a Pro Guitar track: string notes with the fret in the velocity."""
    diff = difficulty(diff)
    idx = find_track(m, track, PRO)
    base = PRO_BASE[diff]
    out = []
    open_ = {}
    last = 0
    for e in m.tracks[idx].events:
        last = max(last, e.tick)
        if e.status >= 0xF0 or not (base <= e.d1 <= base + 5):
            continue
        key = (e.channel, e.d1)
        if e.is_note_on():
            open_.setdefault(key, []).append((e.tick, e.d2))
        elif e.is_note_off() and open_.get(key):
            s, v = open_[key].pop(0)
            if v >= 100:
                out.append((tm.seconds(s), tm.seconds(max(e.tick, s)), tuning[e.d1 - base] + v - 100, v, e.channel))
    if not out:
        raise ChartError("%r has no notes on %s" % (m.tracks[idx].name, diff))
    return sorted(out)


def end_tick(m):
    """The chart's own end marker: the [end] text event, normally in the EVENTS track."""
    for t in m.tracks:
        for e in t.events:
            if e.status == 0xFF and e.d1 in (0x01, 0x05, 0x06) and S.decode_text(e.data).strip().strip("[]").lower() == "end":
                return e.tick
    return None
