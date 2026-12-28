"""paperjamz.compose - make the event track of a guitar or drum song from a MIDI file, a typed chord chart or a beat list.

Everything the shipped songs do with events is copied from them (see docs/FORMAT.md section 2):

    guitar  tempo, chords as three channel-0 notes (root, third, fifth, velocity 127, root first), strum cues
            (CC 85), the key as five channel-1 notes (a pentatonic scale counted up from its tonic), all-notes-off.
    drums   tempo, time signature, the key as seven channel-1 notes. No per-hit events: the kit plays its own
            grooves at the song's tempo.

Pipeline: source -> Score (seconds, chords, cues, key, tempo map) -> events_from_score -> 8-byte records that
`pjs.make_song` / `pjs.build` accept. A Score is plain data, so `describe()` can read it out and
`preview.py` can drive the guitar engine with it before anything goes near a device.

What is NOT known (and therefore only a choice made here): which cue pattern the guitar wants, whether a chord
change must sit on a cue, and the unexplained all-notes-off record some shipped songs carry shortly after the start.
NOTHING built here has been run on hardware.
"""
import math
import re
from dataclasses import dataclass, field

from . import rbchart
from . import smf as S

EVENT_RATE = 18750
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
ROOT_LOW = 52                       # chord roots in the shipped songs sit in 52..63 (E3 to D#4)
KEY_LOW = 60                        # key data tonics in the shipped songs sit in 60..71
PENTATONIC = {"major": (0, 2, 4, 7, 9), "minor": (0, 3, 5, 7, 10)}
SCALE = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}
_KK = {"major": (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88),
       "minor": (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)}


class ComposeError(ValueError):
    pass


@dataclass
class Chord:
    t: float                 # seconds
    root_pc: int
    quality: str             # "major" | "minor"
    approx: bool = False     # the source chord had more than a triad or no third; this is the nearest triad
    label: str = ""          # what the source called it, for the report
    shift: int = 0           # octaves above the default register (shipped songs go up to row 66 when the melody climbs)

    @property
    def name(self):
        return NAMES[self.root_pc] + ("m" if self.quality == "minor" else "")

    def root_note(self, octave=0):
        return ROOT_LOW + (self.root_pc - ROOT_LOW) % 12 + 12 * (octave + self.shift)

    def notes(self, octave=0):
        r = self.root_note(octave)
        return [r, r + (3 if self.quality == "minor" else 4), r + 7]


@dataclass
class Score:
    role: str                                        # "guitar" | "drums"
    tempo: list = field(default_factory=list)        # [(seconds, microseconds per quarter)]
    sigs: list = field(default_factory=list)         # [(seconds, numerator, denominator)]
    chords: list = field(default_factory=list)       # [Chord]
    cues: list = field(default_factory=list)         # [seconds]
    keys: list = field(default_factory=list)         # [(seconds, tonic_pc, "major"|"minor")]
    end: float = 0.0
    notes: list = field(default_factory=list)        # things the user should know about this conversion
    octave: int = 0                                  # chord roots are placed in 52..63; +1 moves every chord up an octave
    ch1_reset: float = None                          # seconds: write a channel-1 all-notes-off here (see below)
    emit_sigs: bool = None                           # write the time signature records (default: drums yes, guitar no)


class Curve:
    """Quarter-note position <-> seconds over a tempo list."""

    def __init__(self, tempo):
        self.segs, q = [], 0.0
        for i, (s, us) in enumerate(tempo):
            self.segs.append((s, q, us))
            if i + 1 < len(tempo):
                q += (tempo[i + 1][0] - s) * 1e6 / us

    def seconds(self, quarters):
        seg = self.segs[0]
        for sg in self.segs:
            if sg[1] <= quarters + 1e-12:
                seg = sg
        s, q, us = seg
        return s + (quarters - q) * us / 1e6

    def quarters(self, sec):
        seg = self.segs[0]
        for sg in self.segs:
            if sg[0] <= sec + 1e-12:
                seg = sg
        s, q, us = seg
        return q + (sec - s) * 1e6 / us


# ---------------------------------------------------------------- sources
@dataclass(frozen=True)
class Source:
    track: int                       # 0-based
    channel: int = None              # 0-based, None = every channel

    def __str__(self):
        return "track %d%s" % (self.track + 1, "" if self.channel is None else " channel %d" % (self.channel + 1))


def parse_source(text):
    """'2' = track 2, '2/1' = track 2 channel 1, '*/10' = every track, channel 10. Numbers count from 1."""
    m = re.fullmatch(r"\s*(\*|\d+)\s*(?:/\s*(\d+))?\s*", text or "")
    if not m or (m.group(1) == "*" and not m.group(2)):
        raise ComposeError("a source looks like 2 (track 2) or 2/1 (track 2, channel 1) or */10 (channel 10 anywhere), got %r" % text)
    tr = -1 if m.group(1) == "*" else int(m.group(1)) - 1
    ch = None if m.group(2) is None else int(m.group(2)) - 1
    if tr < -1 or (ch is not None and not 0 <= ch <= 15):
        raise ComposeError("track and channel numbers count from 1 (channels 1..16)")
    return Source(tr, ch)


def _notes_of(smf, sources, tm):
    out = []
    for src in sources:
        trs = range(len(smf.tracks)) if src.track < 0 else [src.track]
        for i in trs:
            if i >= len(smf.tracks):
                raise ComposeError("the file has %d tracks; there is no track %d" % (len(smf.tracks), i + 1))
            for n in smf.tracks[i].notes(src.channel):
                out.append((tm.seconds(n.start), tm.seconds(n.end), n.note, n.vel, n.channel))
    out.sort()
    return out


def list_tracks(smf):
    """Rows describing each track, for a table the user can read out: number, name, channels, notes, range,
    average simultaneous notes (high = chords), and a guess at its job."""
    tm = smf.tempo_map()
    rows = []
    for i, tr in enumerate(smf.tracks):
        notes = tr.notes()
        chans = sorted({n.channel + 1 for n in notes})
        poly = _mean_polyphony(notes, tm)
        if not notes:
            job = "no notes (tempo or text only)"
        elif chans == [10]:
            job = "drums (channel 10)"
        elif poly >= 2.2:
            job = "chords"
        elif poly >= 1.3:
            job = "mixed or arpeggio"
        else:
            job = "single line (melody or bass)"
        rows.append(dict(track=i + 1, name=tr.name, channels=chans, notes=len(notes),
                         low=min((n.note for n in notes), default=None), high=max((n.note for n in notes), default=None),
                         polyphony=round(poly, 2), job=job))
    return rows


def _mean_polyphony(notes, tm):
    if not notes:
        return 0.0
    edges = []
    for n in notes:
        edges.append((n.start, 1))
        edges.append((n.end, -1))
    edges.sort()
    cur, last, num, den = 0, edges[0][0], 0.0, 0.0
    for t, d in edges:
        if cur > 0 and t > last:
            dt = tm.seconds(t) - tm.seconds(last)
            num += cur * dt
            den += dt
        cur += d
        last = t
    return num / den if den else 1.0


def suggest_chord_source(smf):
    rows = [r for r in list_tracks(smf) if r["notes"] and r["channels"] != [10]]
    if not rows:
        raise ComposeError("the file has no pitched notes to read chords from")
    return Source(max(rows, key=lambda r: (r["polyphony"], r["notes"]))["track"] - 1)


# ---------------------------------------------------------------- chord naming
def detect_chord(weights, bass=None):
    """weights {pitch class: weight} -> (root_pc, quality, approximate). Majors and minors are the only qualities
    the instruments have, so sevenths, suspensions, power chords and the like land on the nearest one and are
    reported as approximations."""
    best = None
    for root in range(12):
        for q, third in (("major", 4), ("minor", 3)):
            tri = {root, (root + third) % 12, (root + 7) % 12}
            s = 0.0
            for pc, w in weights.items():
                s += w if pc in tri else -0.45 * w
            if bass == root:
                s += 0.35 * max(weights.values())
            if (root + third) % 12 not in weights:
                s -= 0.25 * max(weights.values())
            if best is None or s > best[0] + 1e-9:
                best = (s, root, q, tri)
    _, root, q, tri = best
    approx = any(pc not in tri for pc in weights) or ((root + (3 if q == "minor" else 4)) % 12) not in weights
    return root, q, approx


_CHORD_RE = re.compile(r"^([A-Ga-g])([#b\u266f\u266d]?)(.*)$")
_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def parse_chord_symbol(sym):
    """'F#m7' -> (6, 'minor', False). Qualities beyond major and minor are mapped to the nearest and flagged."""
    m = _CHORD_RE.match(sym.strip())
    if not m:
        raise ComposeError("cannot read the chord %r (try C, Am, F#m7, Bb)" % sym)
    pc = _BASE[m.group(1).upper()] + {"#": 1, "\u266f": 1, "b": -1, "\u266d": -1, "": 0}[m.group(2)]
    rest = m.group(3).split("/")[0]                          # a slash bass note does not change the triad
    low = rest.lower()
    minor = (low.startswith("m") and not low.startswith("maj")) or low.startswith("-") or low.startswith("dim")
    plain = low in ("", "m", "min", "-", "maj", "major", "minor")
    return pc % 12, "minor" if minor else "major", not plain


# ---------------------------------------------------------------- chords from notes
def _grid(tm, end_tick, step_q, ppq):
    """Grid cell boundaries in seconds: every step_q quarter notes."""
    out, k = [], 0
    step = max(1, int(round(step_q * ppq)))
    while k * step <= end_tick + step:
        out.append(tm.seconds(k * step))
        k += 1
    return out


def chords_from_notes(notes, grid, min_cells=1):
    """notes [(start_s, end_s, midi, vel, ch)], grid = boundary times. Detect one chord per cell, merge repeats."""
    cells = []
    for a, b in zip(grid, grid[1:]):
        w, low = {}, None
        for s, e, n, v, ch in notes:
            ov = min(e, b) - max(s, a)
            if ov <= 1e-6:
                continue
            w[n % 12] = w.get(n % 12, 0.0) + ov * (0.5 + v / 127.0)
            if low is None or n < low:
                low = n
        cells.append((a, w, None if low is None else low % 12))
    seq = []
    for a, w, low in cells:
        seq.append((a,) + (detect_chord(w, low) if w else (None, None, False)))
    # carry a chord over silent cells; the leading silence takes the first chord found
    first = next((x for x in seq if x[1] is not None), None)
    if first is None:
        raise ComposeError("no notes fall inside the song, so there is nothing to build chords from")
    fixed, prev = [], first
    for x in seq:
        prev = x if x[1] is not None else (x[0],) + prev[1:]
        fixed.append(prev)
    # a chord that lasts fewer than min_cells cells between two equal neighbours is absorbed
    if min_cells > 1:
        i = 0
        while i < len(fixed):
            j = i
            while j < len(fixed) and fixed[j][1:3] == fixed[i][1:3]:
                j += 1
            if 0 < i and j < len(fixed) and j - i < min_cells and fixed[i - 1][1:3] == fixed[j][1:3]:
                for k in range(i, j):
                    fixed[k] = (fixed[k][0],) + fixed[i - 1][1:]
            i = j
    out = []
    for a, r, q, ap in fixed:
        if out and (out[-1].root_pc, out[-1].quality) == (r, q):
            out[-1].approx = out[-1].approx or ap
            continue
        out.append(Chord(a, r, q, ap))
    out[0].t = 0.0
    return out


# ---------------------------------------------------------------- key
def detect_key(weights):
    """Krumhansl-Kessler: the (tonic_pc, mode) whose profile best correlates with the pitch-class weights."""
    vec = [weights.get(i, 0.0) for i in range(12)]
    if not any(vec):
        return 0, "major"
    best = None
    mv = sum(vec) / 12
    for mode in ("major", "minor"):
        prof = _KK[mode]
        pm = sum(prof) / 12
        for tonic in range(12):
            x = [vec[(tonic + i) % 12] - mv for i in range(12)]
            y = [p - pm for p in prof]
            den = math.sqrt(sum(a * a for a in x) * sum(b * b for b in y))
            c = sum(a * b for a, b in zip(x, y)) / den if den else -1
            if best is None or c > best[0]:
                best = (c, tonic, mode)
    return best[1], best[2]


def key_from_signature(sf, minor):
    major_tonic = (7 * sf) % 12
    return ((major_tonic + 9) % 12, "minor") if minor else (major_tonic, "major")


def parse_key(text):
    """'Am', 'F#', 'Bbm', 'D major', 'e minor' -> (tonic_pc, mode)."""
    m = re.fullmatch(r"\s*([A-Ga-g])([#b\u266f\u266d]?)\s*(m|min|minor|maj|major)?\s*", text or "")
    if not m:
        raise ComposeError("a key looks like C, Am, F#, Bbm, D major or E minor, got %r" % text)
    pc = (_BASE[m.group(1).upper()] + {"#": 1, "\u266f": 1, "b": -1, "\u266d": -1, "": 0}[m.group(2)]) % 12
    mode = "minor" if (m.group(3) or "").lower().startswith("m") and (m.group(3) or "").lower() not in ("maj", "major") else "major"
    return pc, mode


def key_notes(tonic, mode, role):
    """The channel-1 notes that carry a key: a pentatonic scale for the guitar, a seven-note scale otherwise, counted
    up from the tonic (shipped minor songs use the minor pentatonic starting on the minor tonic)."""
    steps = (PENTATONIC if role == "guitar" else SCALE)[mode]
    base = KEY_LOW + (tonic - KEY_LOW) % 12
    return [base + s for s in steps]


# ---------------------------------------------------------------- chord names stored as text in the MIDI file
_TEXT_CHORD = re.compile(r"^\[?\s*(?:chrd\d*\s+)?([A-G][#b\u266f\u266d]?(?:m|min|maj|dim|aug|sus|add|M|-|\+|\d)*(?:/[A-G][#b]?)?)\s*\]?$")


def chord_texts(smf, tm):
    """[(seconds, symbol)] from text, marker, lyric and cue-point meta events that are nothing but a chord symbol
    (C, Am7, [chrd0 F#m], Bb/D ...). Many chord charts and the pro-guitar charts of some games store chords this way."""
    out = []
    for tr in smf.tracks:
        for e in tr.events:
            if e.status == 0xFF and e.d1 in (0x01, 0x05, 0x06, 0x07):
                m = _TEXT_CHORD.match(S.decode_text(e.data).strip())
                if m:
                    out.append((tm.seconds(e.tick), m.group(1)))
    return sorted(out)


def chords_from_texts(texts):
    out = []
    for t, sym in texts:
        r, q, ap = parse_chord_symbol(sym)
        if out and (out[-1].root_pc, out[-1].quality) == (r, q):
            out[-1].approx = out[-1].approx or ap
            continue
        out.append(Chord(t, r, q, ap, sym))
    if out:
        out[0].t = 0.0
    return out


# ---------------------------------------------------------------- cues
def cues_from_onsets(notes, min_gap=0.06, merge=0.025):
    """One cue per rhythmic onset of the given notes (a strum pattern): onsets within `merge` seconds count as one."""
    out = []
    for t in sorted({round(n[0], 4) for n in notes}):
        if out and t - out[-1] < max(merge, min_gap):
            continue
        out.append(t)
    return out


def cues_on_grid(tm, end_tick, every_q, ppq):
    step = max(1, int(round(every_q * ppq)))
    return [tm.seconds(k * step) for k in range(0, end_tick // step + 1)]


# ---------------------------------------------------------------- Score from a MIDI file
def score_from_smf(smf, role="guitar", chords=None, rhythm=None, key="auto", cues="auto", chord_step=1.0,
                   min_cells=1, cue_every=2.0, end=None, rb_track=None, rb_difficulty="expert", rb_which="strums",
                   offset=0.0):
    """Convert a parsed MIDI file.

    role      "guitar" or "drums"
    offset    seconds to move chords and cues later (negative: earlier), for audio that does not start where the MIDI does
    chords    Source(s) the chords are read from (guitar); default: the track with the most simultaneous notes; the word
              'pro' reads the pitches of a Rock Band Pro Guitar track (PART REAL_GUITAR) at rb_difficulty;
              the word 'text' reads chord symbols written into the file's text / marker / lyric events
    rhythm    Source(s) whose note onsets become strum cues (cues="onsets")
    key       "auto" (key signature if the file has one, else detected from the notes), "none", or "Am"-style text
    cues      "auto" | "none" | "grid" | "onsets" | "cc" | "rb"  (guitar). "rb" reads a Rock Band style chart: the gems of
              rb_track (default PART GUITAR) at rb_difficulty, rb_which = strums (notes that need a strum; hammer-ons and
              taps skipped), gems (every note) or chords. auto: CC 85 if the file has it, else rhythm
              onsets if a rhythm source was given, else none. Songs without a separate guitar audio track have
              no cues in the shipped set.
    chord_step  length of the chord-detection cell in quarter notes
    min_cells   a chord shorter than this many cells between two equal neighbours is merged into them
    end       song length in seconds; default: the last event of the file
    """
    if role not in ("guitar", "drums"):
        raise ComposeError("role must be guitar or drums (the microphone's events are not understood well enough yet)")
    tm = smf.tempo_map()
    sc = Score(role)
    sc.notes += ["file: format %d, %d track(s)" % (smf.format, len(smf.tracks))] + list(smf.warnings)
    if smf.format == 2:
        sc.notes.append("format 2 file (independent sequences): only the tempo of the whole file is used")
    end_tick = smf.end_tick()
    rb = rbchart.is_chart(smf)
    if rb:
        sc.notes.append("looks like a Rock Band style chart (PART tracks)")
        et = rbchart.end_tick(smf)
        if et is not None:
            end_tick = et
    sc.end = end if end is not None else tm.seconds(end_tick)
    # tempo
    if smf.smpte:
        sc.tempo = [(0.0, S.DEFAULT_US)]
        sc.notes.append("SMPTE time division: the tempo is set to 120 BPM; timing is exact, the tempo only drives the drum grooves")
    else:
        sc.tempo = [(tm.seconds(t), us) for t, us in tm.changes]
        if not tm.has_tempo:
            sc.notes.append("the file has no tempo event: 120 BPM assumed")
    sc.sigs = [(tm.seconds(t), n, d) for t, n, d in smf.time_signatures()]
    # key
    pc_weights = {}
    if rb:                                                   # button gems are not pitches; use real pitches if the chart has them
        try:
            pitched = rbchart.pro_notes(smf, tm, rb_track if str(rb_track or "").upper().startswith("PART REAL") else None, rb_difficulty)
        except rbchart.ChartError:
            pitched = []
    else:
        pitched = [x for x in _notes_of(smf, [Source(-1)], tm) if x[4] != 9]
    for s_, e_, n_, v_, c_ in pitched:
        pc_weights[n_ % 12] = pc_weights.get(n_ % 12, 0.0) + (e_ - s_) * (0.5 + v_ / 127.0)
    if key == "none":
        pass
    elif key == "auto":
        sigs = smf.key_signatures()
        if sigs:
            sc.keys = [(tm.seconds(t), *key_from_signature(sf, mi)) for t, sf, mi in sigs]
            if sc.keys[0][0] > 0:
                sc.keys.insert(0, (0.0,) + sc.keys[0][1:])
            sc.notes.append("key taken from the file's key signature")
        elif pc_weights:
            sc.keys = [(0.0,) + detect_key(pc_weights)]
            sc.notes.append("key detected from the notes: %s %s (check it; a wrong key only changes which notes Notes mode offers)"
                            % (NAMES[sc.keys[0][1]], sc.keys[0][2]))
    else:
        sc.keys = [(0.0,) + parse_key(key)]
    if role == "drums":
        return sc
    # chords
    srcs = [chords] if isinstance(chords, Source) else ([] if chords in ("text", "pro") else list(chords or []))
    if chords == "pro":
        ptrack = rb_track if str(rb_track or "").upper().startswith("PART REAL") else None
        pn = rbchart.pro_notes(smf, tm, ptrack, rb_difficulty)
        grid = _grid(tm, end_tick, chord_step, smf.ppq) if not smf.smpte else [k * 0.5 * chord_step for k in range(int(sc.end / (0.5 * chord_step)) + 2)]
        sc.chords = chords_from_notes(pn, grid, min_cells)
        sc.notes.append("chords read from the Pro Guitar notes (%s difficulty), %d notes" % (rb_difficulty, len(pn)))
    elif chords is None and rb and not srcs:
        raise ComposeError("this is a Rock Band style chart: its guitar part is button gems, not pitches, so chords cannot "
                           "be read from it. Use --chords pro (needs a PART REAL_GUITAR track), --chords text (chord "
                           "symbols in the file) or a typed chord chart.")
    elif chords == "text":
        texts = chord_texts(smf, tm)
        if not texts:
            raise ComposeError("no chord symbols found in the text, marker or lyric events of this file")
        sc.chords = chords_from_texts(texts)
        sc.notes.append("chords read from %d chord symbols written into the file's text events" % len(texts))
    elif not srcs:
        srcs = [suggest_chord_source(smf)]
        sc.notes.append("chords read from %s (chosen because it has the most simultaneous notes)" % srcs[0])
    if srcs:
        cn = _notes_of(smf, srcs, tm)
        if not cn:
            raise ComposeError("%s has no notes" % ", ".join(map(str, srcs)))
        if smf.smpte:
            grid = [k * 0.5 * chord_step for k in range(int(sc.end / (0.5 * chord_step)) + 2)]
        else:
            grid = _grid(tm, end_tick, chord_step, smf.ppq)
        sc.chords = chords_from_notes(cn, grid, min_cells)
    if key == "auto" and rb and not sc.keys and sc.chords:
        w = {}
        for i, c in enumerate(sc.chords):
            d = (sc.chords[i + 1].t if i + 1 < len(sc.chords) else sc.end) - c.t
            for n in c.notes():
                w[n % 12] = w.get(n % 12, 0.0) + max(d, 0.0)
        sc.keys = [(0.0,) + detect_key(w)]
        sc.notes.append("key detected from the chords: %s %s" % (NAMES[sc.keys[0][1]], sc.keys[0][2]))
    # cues
    has_cc = any(e.status & 0xF0 == 0xB0 and e.d1 == 85 for tr in smf.tracks for e in tr.events)
    mode = cues
    if mode == "auto":
        mode = "cc" if has_cc else ("onsets" if rhythm else "none")
    if mode == "cc":
        sc.cues = sorted({round(tm.seconds(e.tick), 6) for tr in smf.tracks for e in tr.events
                          if e.status & 0xF0 == 0xB0 and e.d1 == 85})
    elif mode == "onsets":
        rs = [rhythm] if isinstance(rhythm, Source) else list(rhythm or [])
        if not rs:
            raise ComposeError("cues=onsets needs a rhythm source")
        sc.cues = cues_from_onsets(_notes_of(smf, rs, tm))
    elif mode == "rb":
        sc.cues = rbchart.cue_times(smf, tm, rb_track if not str(rb_track or "").upper().startswith("PART REAL") else None,
                                    rb_difficulty, rb_which)
        sc.notes.append("strum cues from %s, %s difficulty, %s: %d cues" % (rb_track or "PART GUITAR", rb_difficulty, rb_which, len(sc.cues)))
    elif mode == "grid":
        sc.cues = [] if smf.smpte else cues_on_grid(tm, end_tick, cue_every, smf.ppq)
    elif mode != "none":
        raise ComposeError("cues must be auto, none, grid, onsets, cc or rb")
    if mode == "none":
        sc.notes.append("no strum cues written (the shipped songs only have them when a separate guitar audio track exists)")
    sc.cues = [t for t in sc.cues if t <= sc.end + 1e-6]
    if offset:
        apply_offset(sc, offset)
    ap = sum(1 for c in sc.chords if c.approx)
    if ap:
        sc.notes.append("%d of %d chords are the nearest major/minor triad of something richer (sevenths, power chords, suspensions...)"
                        % (ap, len(sc.chords)))
    return sc


def apply_offset(sc, seconds):
    """Move chords, cues and later tempo changes by `seconds` (the first chord, key and tempo stay at 0)."""
    for c in sc.chords[1:]:
        c.t += seconds
    sc.chords = [sc.chords[0]] + [c for c in sc.chords[1:] if c.t > 0] if sc.chords else sc.chords
    sc.cues = [t + seconds for t in sc.cues if t + seconds >= 0]
    sc.tempo = [sc.tempo[0]] + [(t + seconds, us) for t, us in sc.tempo[1:] if t + seconds > 0]
    sc.end = max(sc.end + seconds, 0.0)
    sc.notes.append("chords and cues moved %+.3f s" % seconds)


# ---------------------------------------------------------------- Score from a typed chord chart
def score_from_chart(text, bpm=120.0, beats_per_bar=4, key="auto", cue_every=None, role="guitar"):
    """A chord chart typed as text, no MIDI needed.

        tempo=96
        time=3/4
        key=Am
        | Am | F | C G | Am |
        Em7 % Dm -            (% repeats the previous bar, - holds the previous chord, x is a rest that keeps the chord)

    With | in a line, the text between bars is one bar and the chords inside it share it equally; a line with no |
    is read as one bar per word ("Am F C G" is four bars). Lines may begin with
    tempo=, time=, key=, cue=BEATS (strum cue every BEATS beats). Tempo and time can change mid-chart by writing the
    directive on its own line between bars."""
    sc = Score(role)
    bar_len = beats_per_bar
    t_beats, cur_bpm = 0.0, float(bpm)
    sc.tempo = [(0.0, int(round(60e6 / cur_bpm)))]
    seconds = 0.0
    sc.sigs = [(0.0, beats_per_bar, 4)]
    prev_bar, chords, cue_beats, key_text = [], [], cue_every, key
    for raw in text.replace("\u2502", "|").splitlines():
        line = raw.split("#", 1)[0].strip() if raw.strip().startswith("#") else raw.strip()
        if not line:
            continue
        m = re.fullmatch(r"(tempo|bpm|time|key|cue)\s*=\s*(\S+)", line, re.I)
        if m:
            k, v = m.group(1).lower(), m.group(2)
            if k in ("tempo", "bpm"):
                cur_bpm = float(v)
                us = int(round(60e6 / cur_bpm))
                if t_beats == 0 and len(sc.tempo) == 1:
                    sc.tempo[0] = (0.0, us)
                else:
                    sc.tempo.append((seconds, us))
            elif k == "time":
                n, _, d = v.partition("/")
                bar_len = int(n) * 4.0 / int(d or 4)
                if sc.sigs and abs(sc.sigs[-1][0] - seconds) < 1e-9:
                    sc.sigs[-1] = (seconds, int(n), int(d or 4))      # a meter written before the first bar replaces the default
                else:
                    sc.sigs.append((seconds, int(n), int(d or 4)))
            elif k == "key":
                key_text = v
            else:
                cue_beats = float(v)
            continue
        bars = [b.strip() for b in line.strip("|").split("|")] if "|" in line else line.split()
        for bar in bars:
            if not bar:
                continue
            toks = bar.split()
            if toks == ["%"]:
                toks = prev_bar
            prev_bar = toks
            share = bar_len / len(toks)
            for tk in toks:
                if tk in ("-", "x", "X", "."):
                    pass                                    # holds the previous chord
                else:
                    r, q, ap = parse_chord_symbol(tk)
                    if not chords or (chords[-1].root_pc, chords[-1].quality) != (r, q):
                        chords.append(Chord(seconds, r, q, ap, tk))
                    elif ap:
                        chords[-1].approx = True
                seconds += share * 60.0 / cur_bpm
                t_beats += share
    if not chords:
        raise ComposeError("the chart has no chords")
    chords[0].t = 0.0
    sc.chords, sc.end = chords, seconds
    if key_text and key_text != "none":
        if key_text == "auto":
            w = {}
            for i, c in enumerate(chords):
                d = (chords[i + 1].t if i + 1 < len(chords) else sc.end) - c.t
                for n in c.notes():
                    w[n % 12] = w.get(n % 12, 0.0) + d
            sc.keys = [(0.0,) + detect_key(w)]
            sc.notes.append("key detected from the chords: %s %s" % (NAMES[sc.keys[0][1]], sc.keys[0][2]))
        else:
            sc.keys = [(0.0,) + parse_key(key_text)]
    if cue_beats and role == "guitar":
        cv, k = Curve(sc.tempo), 0
        while cv.seconds(k * cue_beats) <= sc.end + 1e-9:
            sc.cues.append(cv.seconds(k * cue_beats))
            k += 1
    ap = sum(1 for c in chords if c.approx)
    if ap:
        sc.notes.append("%d of %d chords are the nearest major/minor triad of something richer" % (ap, len(chords)))
    return sc


# ---------------------------------------------------------------- tempo from a list of beat times
def tempo_from_beats(beats, tolerance_bpm=0.75, window=4):
    """Beat times in seconds (from a beat tracker such as Beat This!) -> [(seconds, microseconds per quarter)].

    The tempo of each beat is the median over `window` neighbouring intervals; a new tempo event is only written
    when it differs from the one in force by more than `tolerance_bpm`. The first event sits at 0 and the first
    beat is taken to be a downbeat of a bar starting at `beats[0]` (audio before it is treated as a lead-in at the
    first tempo)."""
    b = sorted(float(x) for x in beats)
    if len(b) < 3:
        raise ComposeError("need at least three beats to find a tempo")
    gaps = [y - x for x, y in zip(b, b[1:])]
    if min(gaps) <= 0.05:
        raise ComposeError("beats closer than 50 ms apart: this list is not one beat per quarter note")
    out, cur = [], None
    for i in range(len(gaps)):
        lo, hi = max(0, i - window // 2), min(len(gaps), i + window // 2 + 1)
        med = sorted(gaps[lo:hi])[(hi - lo) // 2]
        bpm = 60.0 / med
        if cur is None or abs(bpm - cur) > tolerance_bpm:
            out.append((0.0 if not out else b[i], int(round(60e6 / bpm))))
            cur = bpm
    return out


# ---------------------------------------------------------------- Score -> event records
def _u(sec):
    return int(round(sec * EVENT_RATE))


def events_from_score(sc):
    """-> time-sorted list of (time@18750, b0, b1, b2, b3) records in the order the shipped songs use at each time:
    tempo, strum cue, key / chord note-offs, key note-ons, chord note-ons, all-notes-off."""
    ev = []                                  # (time, priority, seq, record)

    def add(t, prio, rec):
        ev.append((t, prio, len(ev), rec))

    tempo = sc.tempo or [(0.0, S.DEFAULT_US)]
    seen = set()
    for sec, us in sorted(tempo):
        t = _u(sec)
        if t in seen:
            continue
        seen.add(t)
        add(t, 0, (t, 0xFF, 0x51, 0x03, (us >> 16) & 0xFF))
        add(t, 0.1, (t, (us >> 8) & 0xFF, us & 0xFF, 0, 0))
    if sc.emit_sigs if sc.emit_sigs is not None else sc.role == "drums":
        done = set()
        for sec, n, d in sc.sigs:
            t = _u(sec)
            if (t, n, d) in done:
                continue
            done.add((t, n, d))
            add(t, 0.2, (t, 0xFF, 0x58, 0x04, n))
            add(t, 0.3, (t, int(round(math.log2(d))), 24, 8, 0))
    end = _u(sc.end)
    keys = sorted(sc.keys)
    prev = []
    for i, (sec, tonic, mode) in enumerate(keys):
        t = _u(sec)
        for n in prev:
            add(t, 2, (t, 0x81, n, 0, 0))
        prev = key_notes(tonic, mode, sc.role)
        for n in prev:
            add(t, 3, (t, 0x91, n, 127, 0))
    for n in prev:
        add(end, 2, (end, 0x81, n, 0, 0))
    if sc.role == "guitar":
        for c in sc.cues:
            t = _u(c)
            add(t, 1, (t, 0xB0, 85, 0, 0))
        cur = []
        for c in sc.chords:
            t = _u(c.t)
            for n in cur:
                add(t, 2.5, (t, 0x80, n, 0, 0))
            cur = c.notes(sc.octave)
            for n in cur:
                add(t, 4, (t, 0x90, n, 127, 0))
        for n in cur:
            add(end, 2.5, (end, 0x80, n, 0, 0))
        add(end, 9, (end, 0xB0, 123, 0, 0))
    else:
        add(end, 9, (end, 0xB1, 123, 0, 0))
    if sc.ch1_reset is not None:
        t = _u(sc.ch1_reset)
        add(t, 5, (t, 0xB1, 123, 0, 0))
    ev.sort(key=lambda e: e[:3])
    return [e[3] for e in ev]


def verify_events(records, sc, tol=1.0 / EVENT_RATE * 2):
    """Read the records back the way the player reads a shipped song and compare with the Score. Returns a list of
    problems (empty = consistent). Only meaningful for guitar scores."""
    from . import pjs
    problems = []
    song = {"events": [(1, list(records))], "streams": []}
    if records != sorted(records, key=lambda r: r[0]):
        problems.append("records are not time-sorted")
    bpm = pjs.tempo_bpm(song)
    want = 60e6 / sc.tempo[0][1] if sc.tempo else None
    if want and (bpm is None or abs(bpm - want) > 0.01):
        problems.append("first tempo reads back as %s, expected %.3f BPM" % (bpm, want))
    if sc.role != "guitar":
        return problems
    chords, cues = pjs.chords_and_cues(song)
    if len(chords) != len(sc.chords):
        problems.append("%d chords read back, %d written" % (len(chords), len(sc.chords)))
    else:
        for (t, root, q), c in zip(chords, sc.chords):
            if abs(t - c.t) > tol or root != c.root_note(sc.octave) or q != c.quality:
                problems.append("chord at %.3f s reads back as %s %s" % (c.t, NOTE_NAME(root), q))
    if len(cues) != len(sc.cues):
        problems.append("%d cues read back, %d written" % (len(cues), len(sc.cues)))
    if sc.keys:
        keys = pjs.key_changes(song)
        if not keys or keys[0][1] != key_notes(sc.keys[0][1], sc.keys[0][2], "guitar"):
            problems.append("the key does not read back")
    return problems


def ch1_reset_after(sc, beats=3.25):
    """The time (seconds) `beats` quarter notes into the song. Five of ten shipped guitar songs and three of the
    drum songs carry a channel-1 all-notes-off (B1 7B) exactly 3.25 beats after the start, which nobody has
    explained; the others do not, so it is optional. Set `sc.ch1_reset` to this to write it."""
    return Curve(sc.tempo or [(0.0, S.DEFAULT_US)]).seconds(beats)


def NOTE_NAME(n):
    return NAMES[n % 12] + str(n // 12 - 1)


# ---------------------------------------------------------------- reading it out
def describe(sc):
    """A plain-text rundown meant to be read out: tempo, length, key, every chord with its time and bar and beat."""
    lines = []
    bpm0 = 60e6 / sc.tempo[0][1] if sc.tempo else 120.0
    lines.append("%s song, %s long, %.1f BPM%s" % (sc.role, _mmss(sc.end), bpm0,
                 "" if len(sc.tempo) < 2 else ", with %d tempo change%s" % (len(sc.tempo) - 1, "" if len(sc.tempo) == 2 else "s")))
    for sec, us in sc.tempo[1:]:
        lines.append("  tempo %.1f BPM at %s" % (60e6 / us, _mmss(sec, 1)))
    sg = sc.sigs[0] if sc.sigs else (0, 4, 4)
    lines.append("time signature %d/%d" % (sg[1], sg[2]))
    for sec, tonic, mode in sc.keys:
        lines.append("key %s %s at %s: %s" % (NAMES[tonic], mode, _mmss(sec),
                     " ".join(NAMES[n % 12] for n in key_notes(tonic, mode, sc.role))))
    if not sc.keys:
        lines.append("no key data")
    if sc.role == "guitar":
        lines.append("%d chords, %d strum cues" % (len(sc.chords), len(sc.cues)))
        for c in sc.chords:
                lines.append("  %s  %s%s" % (_mmss(c.t, 2), c.name + ("  (from %s)" % c.label if c.label and c.label != c.name else ""),
                                          "  approximate" if c.approx else ""))
    for n in sc.notes:
        lines.append("note: " + n)
    return "\n".join(lines)


def _mmss(sec, places=0):
    m, s = divmod(max(sec, 0.0), 60)
    return "%d:%0*.*f" % (m, 3 + places if places else 2, places, s)


# ---------------------------------------------------------------- Score without a file
def score_from_bpm(bpm, end, role="drums", key="none", beats_per_bar=4):
    """A constant-tempo score of `end` seconds: all a drum song needs when the audio is the only source."""
    sc = Score(role, tempo=[(0.0, int(round(60e6 / bpm)))], sigs=[(0.0, beats_per_bar, 4)], end=float(end))
    if key not in ("none", None):
        sc.keys = [(0.0,) + parse_key(key)]
    return sc


def score_from_beats(beats, end=None, role="drums", key="none", tolerance_bpm=0.75):
    """A drum score whose tempo follows a list of beat times (seconds), e.g. the output of a beat tracker."""
    sc = Score(role, tempo=tempo_from_beats(beats, tolerance_bpm), sigs=[(0.0, 4, 4)],
               end=float(end if end is not None else max(beats)))
    sc.notes.append("tempo follows %d beats: %d tempo setting(s)" % (len(beats), len(sc.tempo)))
    if key not in ("none", None):
        sc.keys = [(0.0,) + parse_key(key)]
    return sc


def fit_to_length(sc, seconds):
    """Make a score end when the audio ends: later events are dropped, an earlier end is extended."""
    if sc.end > seconds + 0.5:
        sc.notes.append("the music is %.1f s longer than the audio; the extra is cut off" % (sc.end - seconds))
    elif sc.end < seconds - 0.5:
        sc.notes.append("the audio is %.1f s longer than the music; the last chord / key carries on to the end" % (seconds - sc.end))
    sc.end = float(seconds)
    sc.chords = [c for c in sc.chords if c.t < seconds]
    sc.cues = [t for t in sc.cues if t <= seconds]
    sc.keys = [k for k in sc.keys if k[0] < seconds]
    sc.tempo = [t for t in sc.tempo if t[0] < seconds] or sc.tempo[:1]
    return sc


SLOT_BYTES = 0x230000        # distance between song slots on the guitar (inferred from a dump; docs/DEVICE.md)


def song_bytes_estimate(seconds, rates):
    """Rough size of a .pjs with one audio stream per entry of `rates` (ADPCM frames: 256 bytes per 507 samples)."""
    return int(sum(seconds * r / 507.0 * 256 for r in rates)) + 2048


def build_song(sc, pcm, rate, title, artist="", guid=None, guitar_pcm=None):
    """Score + audio (int16 mono samples at `rate`) -> .pjs bytes in the shipped layout.

    One stream: the whole mix, Rhythm mode only. With `guitar_pcm` (same length and rate): two streams, stream 0 =
    the backing track WITHOUT guitar and stream 1 = the guitar part, which is what the shipped Perfect Play songs have
    [verified: all two-stream guitar songs]. Those also have strum cues, so a two-stream song without cues is
    refused. The shipped guitar songs store both streams at 9,375 Hz; one song at 18,750 Hz is bigger than a slot.
    UNTESTED ON HARDWARE as built here; the layout is the one the original songs use."""
    from . import adpcm, pjs
    pcm = list(pcm)
    if not pcm:
        raise ComposeError("the audio is empty")
    if guitar_pcm is not None:
        if sc.role != "guitar":
            raise ComposeError("a guitar track only makes sense in a guitar song")
        guitar_pcm = list(guitar_pcm)
        if abs(len(guitar_pcm) - len(pcm)) > rate * 0.05:
            raise ComposeError("the guitar track is %.2f s and the backing track %.2f s: they must be the same length"
                               % (len(guitar_pcm) / rate, len(pcm) / rate))
        n = min(len(pcm), len(guitar_pcm))
        pcm, guitar_pcm = pcm[:n], guitar_pcm[:n]
        if not sc.cues:
            raise ComposeError("a song with a guitar track needs strum cues (all shipped ones have them): use --rhythm "
                               "with the guitar part, or --cues grid")
    fit_to_length(sc, len(pcm) / rate)
    ev = events_from_score(sc)
    streams = [dict(rate=rate, nsamples=len(pcm), data=adpcm.encode_frames(pcm))]
    if guitar_pcm is not None:
        streams.append(dict(rate=rate, nsamples=len(guitar_pcm), data=adpcm.encode_frames(guitar_pcm)))
    sig = {"guitar": "PJSG", "drums": "PJSD"}[sc.role]
    song = pjs.make_song(sig, title, artist, guid, streams, ev, end_time=_u(sc.end))
    out = pjs.build(song)
    back = pjs.parse(out)
    if list(map(tuple, back["events"][0][1])) != list(map(tuple, ev)) or len(back["streams"]) != len(streams):
        raise ComposeError("internal check failed: the events did not survive building the file")
    if len(out) > SLOT_BYTES:
        sc.notes.append("the file is %d bytes, %d more than one song slot (%d); the shipped song that big covers two slots"
                        % (len(out), len(out) - SLOT_BYTES, SLOT_BYTES))
    else:
        sc.notes.append("the file is %d bytes: %.0f%% of one song slot" % (len(out), 100.0 * len(out) / SLOT_BYTES))
    return out


# ---------------------------------------------------------------- Editable score text and lead/rhythm stem splitting
def _clock(t):
    m, s = divmod(max(t, 0.0), 60.0)
    return "%d:%06.3f" % (int(m), s)


def parse_clock(s):
    """'83.5', '1:23.5' or '1:02:03' -> seconds."""
    try:
        parts = [float(x) for x in s.strip().split(":")]
    except ValueError:
        raise ComposeError("cannot read the time %r (use seconds or m:ss.sss)" % s)
    if not 1 <= len(parts) <= 3:
        raise ComposeError("cannot read the time %r" % s)
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t


def edit_text(sc, play=None):
    """The chords, strum cues and played stretches of a Score as plain text you can edit and feed back with --edit."""
    out = ["# Paper Jamz score. Times are seconds or m:ss.sss. Lines starting with # are ignored.",
           "# play A - B   the stretch the player plays: guitar audio is in the guitar stream there and in the backing",
           "#              stream everywhere else, and strum cues outside it are dropped. No play line = everything.",
           "# chord T NAME [up N]   replaces all chords if any chord line is present (Am, F#m7, Bb ...); up N = N octaves higher voicing",
           "# cue T          replaces all strum cues if any cue line is present",
           "# end T          song length", ""]
    for a, b in play or []:
        out.append("play %s - %s" % (_clock(a), _clock(b)))
    out.append("end %s" % _clock(sc.end))
    out.append("")
    for c in sc.chords:
        out.append("chord %s %s%s%s" % (_clock(c.t), c.name, " up %d" % c.shift if c.shift else "",
                                       "   # approximate: " + c.label if c.approx and c.label else ""))
    out.append("")
    for t in sc.cues:
        out.append("cue %s" % _clock(t))
    return "\n".join(out) + "\n"


def apply_edit_text(sc, text):
    """Apply an edited score text to `sc`. -> list of (start, end) played stretches ([] = all)."""
    chords, cues, play, end = [], [], [], None
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()          # a # starts a comment only at a word start: F#m is a chord
        if not line:
            continue
        w = line.split()
        try:
            if w[0] == "chord" and len(w) >= 3:
                pc, q, ap = parse_chord_symbol(w[2])
                shift = 0
                if len(w) >= 5 and w[3] == "up":
                    if not w[4].isdigit() or int(w[4]) > 3:
                        raise ComposeError("'up' takes a number of octaves, 0 to 3")
                    shift = int(w[4])
                elif len(w) > 3:
                    raise ComposeError("do not understand %r" % line)
                chords.append(Chord(parse_clock(w[1]), pc, q, ap, w[2], shift))
            elif w[0] == "cue" and len(w) == 2:
                cues.append(parse_clock(w[1]))
            elif w[0] == "play" and len(w) == 4 and w[2] == "-":
                a, b = parse_clock(w[1]), parse_clock(w[3])
                if b <= a:
                    raise ComposeError("the play stretch ends before it starts")
                play.append((a, b))
            elif w[0] == "end" and len(w) == 2:
                end = parse_clock(w[1])
            else:
                raise ComposeError("do not understand %r" % line)
        except ComposeError as e:
            raise ComposeError("edit file line %d: %s" % (n, e))
    if chords:
        chords.sort(key=lambda c: c.t)
        if chords[0].t > 0:
            raise ComposeError("edit file: the first chord must be at 0:00 (a song starts on a chord)")
        sc.chords = chords
    if cues:
        sc.cues = sorted(cues)
    play.sort()
    for (a1, b1), (a2, b2) in zip(play, play[1:]):
        if a2 < b1:
            raise ComposeError("play stretches overlap (%s and %s)" % (_clock(a2), _clock(b1)))
    if play:
        kept = [t for t in sc.cues if any(a <= t < b for a, b in play)]
        if len(kept) != len(sc.cues):
            sc.notes.append("%d strum cues outside the played stretches were dropped" % (len(sc.cues) - len(kept)))
        sc.cues = kept
    if end is not None:
        sc.end = end
    sc.notes.append("chords, cues or play stretches edited from a text file (%d chords, %d cues, %d play stretches)"
                    % (len(sc.chords), len(sc.cues), len(play)))
    return play


def split_stems(backing, guitar, play, rate, fade=0.03):
    """Lead/rhythm songs: -> (backing_out, guitar_out). The guitar stem is heard in the guitar stream inside the `play`
    stretches and mixed into the backing stream everywhere else, with a short linear crossfade (`fade` seconds each side)
    so the switch does not click. Both inputs are int sample lists at `rate`; the output length is the longer one."""
    import array
    n = max(len(backing), len(guitar))
    mask = [0.0] * n                                     # 1.0 = the guitar is the player's
    f = max(int(fade * rate), 1)
    for a, b in play:
        s, e = int(a * rate), min(int(b * rate), n)
        for i in range(max(s - f, 0), min(s + f, n)):
            mask[i] = max(mask[i], min(1.0, (i - (s - f)) / (2.0 * f)))
        for i in range(max(s + f, 0), max(e - f, 0)):
            mask[i] = 1.0
        for i in range(max(e - f, 0), min(e + f, n)):
            mask[i] = max(mask[i], 1.0 - (i - (e - f)) / (2.0 * f))
    bo, go = array.array("h", [0]) * n, array.array("h", [0]) * n
    for i in range(n):
        b_ = backing[i] if i < len(backing) else 0
        g_ = guitar[i] if i < len(guitar) else 0
        m = mask[i]
        go[i] = int(g_ * m)
        v = b_ + g_ * (1.0 - m)
        bo[i] = -32768 if v < -32768 else 32767 if v > 32767 else int(v)
    return bo, go


def parse_stem_spec(spec):
    """'path[@A-B,C-D][#dB]' -> (path, ranges or None, gain_db). Times are seconds or m:ss.sss. '@' and '#' are used because
    ':' and ',' already appear in Windows paths and times."""
    path, gain, ranges = spec, 0.0, None
    if "#" in path:
        path, g = path.rsplit("#", 1)
        try:
            gain = float(g)
        except ValueError:
            raise ComposeError("cannot read the gain %r in %r (use #-3 for minus 3 dB)" % (g, spec))
    if "@" in path:
        path, r = path.rsplit("@", 1)
        ranges = []
        for part in r.split(","):
            if "-" not in part:
                raise ComposeError("cannot read the stretch %r in %r (use @0:30-1:10,2:00-2:40)" % (part, spec))
            a, b = part.split("-", 1)
            ranges.append((parse_clock(a), parse_clock(b)))
    return path, ranges, gain


def mix_stems(backing, guitar, play, rate, fade=0.03):
    """backing: [(pcm, gain_db)]; guitar: [(pcm, ranges|None, gain_db)]. A guitar stem with ranges is in the guitar stream
    only there and in the backing stream elsewhere; one without ranges follows `play` (the edit file's stretches), or is
    in the guitar stream throughout if there are none. -> (backing_pcm, guitar_pcm, notes). Sums are scaled down together
    only if they would clip."""
    import array
    n = max([len(p) for p, _ in backing] + [len(p) for p, _, _ in guitar] + [0])
    bsum, gsum = [0.0] * n, [0.0] * n
    notes = []
    for pcm, db in backing:
        k = 10 ** (db / 20.0)
        for i, v in enumerate(pcm):
            bsum[i] += v * k
    for pcm, ranges, db in guitar:
        k = 10 ** (db / 20.0)
        r = ranges or play or [(0.0, n / float(rate) + 1)]
        b, g = split_stems([], pcm, r, rate, fade)
        for i in range(len(b)):
            bsum[i] += b[i] * k
            gsum[i] += g[i] * k
    out = []
    for name, s in (("backing", bsum), ("guitar", gsum)):
        peak = max(map(abs, s)) if s else 0
        if peak > 32767:
            f = 32767.0 / peak
            s = [v * f for v in s]
            notes.append("the %s mix would clip, so it was turned down by %.1f dB" % (name, -20 * math.log10(f)))
        out.append(array.array("h", [int(round(v)) for v in s]))
    return out[0], out[1], notes
