"""paperjamz.smf - a forgiving Standard MIDI File reader (pure Python, no dependencies).

Reads format 0, 1 and 2 files, RIFF-wrapped (.rmi) files, running status, SysEx, meta events and SMPTE time
division. It never invents data: what is in the file comes out as `Ev` records, and the helpers below (tempo map,
note pairing, text decoding) work on those.

An event is Ev(tick, status, d1, d2, data):
    channel message : status = 0x80..0xEF (channel in the low nibble), d1/d2 = data bytes, data = b""
    meta event      : status = 0xFF, d1 = meta type, d2 = 0, data = payload
    SysEx           : status = 0xF0 or 0xF7, data = payload
Note-on with velocity 0 is left as a note-on; use `is_note_on` / `is_note_off`.
"""
import struct
from bisect import bisect_right
from dataclasses import dataclass, field


class SmfError(ValueError):
    pass


@dataclass(frozen=True)
class Ev:
    tick: int
    status: int
    d1: int = 0
    d2: int = 0
    data: bytes = b""

    @property
    def channel(self):
        return self.status & 0x0F if self.status < 0xF0 else None

    @property
    def kind(self):
        return self.status & 0xF0 if self.status < 0xF0 else self.status

    def is_note_on(self):
        return self.kind == 0x90 and self.d2 > 0

    def is_note_off(self):
        return self.kind == 0x80 or (self.kind == 0x90 and self.d2 == 0)


@dataclass
class Track:
    events: list = field(default_factory=list)
    name: str = ""
    complete: bool = True            # False when the file ended inside this track

    def notes(self, channel=None):
        return pair_notes(self.events, channel)


@dataclass
class Smf:
    format: int
    division: int                    # ticks per quarter note, or (negative) SMPTE: -(fps) << 8 | ticks per frame
    tracks: list
    warnings: list = field(default_factory=list)

    @property
    def smpte(self):
        return self.division < 0

    @property
    def ppq(self):
        if self.smpte:
            raise SmfError("this file uses SMPTE time division, which has no quarter-note grid")
        return self.division

    def tempo_map(self):
        return TempoMap.from_smf(self)

    def time_signatures(self):
        """[(tick, numerator, denominator)] from every FF 58 event, first one per tick wins last; default 4/4."""
        out = {}
        for tr in self.tracks:
            for e in tr.events:
                if e.status == 0xFF and e.d1 == 0x58 and len(e.data) >= 2:
                    out[e.tick] = (e.data[0], 1 << e.data[1])
        res = [(t, n, d) for t, (n, d) in sorted(out.items())]
        if not res or res[0][0] > 0:
            res.insert(0, (0, 4, 4))
        return res

    def key_signatures(self):
        """[(tick, sharps_flats, is_minor)] from FF 59 events."""
        out = []
        for tr in self.tracks:
            for e in tr.events:
                if e.status == 0xFF and e.d1 == 0x59 and len(e.data) >= 2:
                    sf = e.data[0] - 256 if e.data[0] > 127 else e.data[0]
                    out.append((e.tick, sf, bool(e.data[1])))
        return sorted(out)

    def end_tick(self):
        return max((e.tick for tr in self.tracks for e in tr.events), default=0)


# ---------------------------------------------------------------- reading
def _vlq(d, p):
    v = 0
    for i in range(4):
        if p >= len(d):
            raise SmfError("file ends inside a variable-length number")
        b = d[p]
        p += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, p
    raise SmfError("variable-length number longer than 4 bytes")


def _unwrap_riff(d):
    """RIFF 'RMID' wrapper: the MIDI data is in the 'data' chunk."""
    if d[:4] != b"RIFF" or d[8:12] != b"RMID":
        return d
    p = 12
    while p + 8 <= len(d):
        tag, n = d[p:p + 4], struct.unpack_from("<I", d, p + 4)[0]
        if tag == b"data":
            return d[p + 8:p + 8 + n]
        p += 8 + n + (n & 1)
    raise SmfError("RIFF MIDI file has no data chunk")


_LEN = {0xC0: 1, 0xD0: 1}            # data bytes per channel message; everything else 2


def _read_track(d, p, end, warnings, idx):
    tr = Track()
    tick, running = 0, None
    while p < end:
        delta, p = _vlq(d, p)
        tick += delta
        if p >= end:
            warnings.append("track %d: ends after a delta time with no event" % idx)
            tr.complete = False
            break
        b = d[p]
        if b == 0xFF:                                           # meta
            if p + 2 > end:
                tr.complete = False
                break
            mt = d[p + 1]
            n, q = _vlq(d, p + 2)
            payload = bytes(d[q:q + n])
            if q + n > end:
                warnings.append("track %d: meta event cut off by the end of the track" % idx)
                tr.complete = False
            p = min(q + n, end)
            running = None
            tr.events.append(Ev(tick, 0xFF, mt, 0, payload))
            if mt == 0x2F:
                break
            if mt == 0x03 and not tr.name:
                tr.name = decode_text(payload)
        elif b in (0xF0, 0xF7):                                 # sysex
            n, q = _vlq(d, p + 1)
            payload = bytes(d[q:q + n])
            p = min(q + n, end)
            running = None
            tr.events.append(Ev(tick, b, 0, 0, payload))
        else:
            if b & 0x80:
                if b >= 0xF8:                                   # real-time byte inside a track: skip it
                    p += 1
                    continue
                running = b
                p += 1
            elif running is None:
                raise SmfError("track %d: data byte with no running status at offset %d" % (idx, p))
            kind = running & 0xF0
            if kind >= 0xF0:
                raise SmfError("track %d: unsupported system message 0x%02X" % (idx, running))
            n = _LEN.get(kind, 2)
            if p + n > end:
                warnings.append("track %d: last message is cut off" % idx)
                tr.complete = False
                break
            d1 = d[p]
            d2 = d[p + 1] if n == 2 else 0
            p += n
            tr.events.append(Ev(tick, running, d1 & 0x7F, d2 & 0x7F))
    return tr


def read(data):
    """bytes -> Smf. Raises SmfError for files that are not MIDI or are damaged beyond reading."""
    d = _unwrap_riff(bytes(data))
    if d[:4] != b"MThd":
        raise SmfError("not a Standard MIDI File (no MThd header)")
    hl = struct.unpack_from(">I", d, 4)[0]
    if hl < 6 or len(d) < 8 + hl:
        raise SmfError("MIDI header is truncated")
    fmt, ntr, div = struct.unpack_from(">HHH", d, 8)
    if div & 0x8000:
        fps = 256 - (div >> 8)
        division = -((fps << 8) | (div & 0xFF))
    else:
        division = div
    if division == 0:
        raise SmfError("time division is zero")
    smf = Smf(fmt, division, [])
    p = 8 + hl
    while p + 8 <= len(d) and len(smf.tracks) < ntr:
        tag, n = d[p:p + 4], struct.unpack_from(">I", d, p + 4)[0]
        body = p + 8
        end = min(body + n, len(d))
        if end < body + n:
            smf.warnings.append("file ends %d bytes before the last track does" % (body + n - end))
        if tag == b"MTrk":
            tr = _read_track(d, body, end, smf.warnings, len(smf.tracks))
            smf.tracks.append(tr)
        p = body + n
    if len(smf.tracks) < ntr:
        smf.warnings.append("header promises %d tracks, found %d" % (ntr, len(smf.tracks)))
    if not smf.tracks:
        raise SmfError("no tracks found")
    return smf


# ---------------------------------------------------------------- text
def decode_text(b, encoding=None):
    """MIDI text events have no declared encoding. Try the given one, then UTF-8 (with or without BOM), then
    Windows-1252, and finally Latin-1, which can decode anything."""
    if encoding:
        try:
            return b.decode(encoding).strip("\x00 ")
        except (UnicodeDecodeError, LookupError):
            pass
    for enc in ("utf-8-sig", "cp1252", "latin1"):
        try:
            return b.decode(enc).strip("\x00 ")
        except UnicodeDecodeError:
            continue
    return ""


# ---------------------------------------------------------------- tempo
DEFAULT_US = 500000


class TempoMap:
    """tick <-> seconds across tempo changes (or a fixed SMPTE rate)."""

    def __init__(self, division, changes):
        self.division = division
        self.explicit = bool(changes)               # False: the file has no tempo event and 120 BPM is assumed
        if division < 0:
            fps, tpf = ((-division) >> 8), (-division) & 0xFF
            self._sec_per_tick = 1.0 / (fps * tpf)
            self.changes = [(0, DEFAULT_US)]
            self._segs = [(0, 0.0, DEFAULT_US)]
            return
        by = {}
        for t, us in sorted(changes):
            by[t] = us                                  # a later event at the same tick wins
        pts = sorted(by.items())
        if not pts or pts[0][0] > 0:
            pts.insert(0, (0, DEFAULT_US))
        self.changes = pts
        self._segs, sec = [], 0.0
        for i, (t, us) in enumerate(pts):
            self._segs.append((t, sec, us))
            if i + 1 < len(pts):
                sec += (pts[i + 1][0] - t) * us / 1e6 / division
        self._starts = [s[0] for s in self._segs]
        self._secs = [s[1] for s in self._segs]

    @classmethod
    def from_smf(cls, smf):
        ch = []
        for tr in smf.tracks:
            for e in tr.events:
                if e.status == 0xFF and e.d1 == 0x51 and len(e.data) == 3:
                    us = int.from_bytes(e.data, "big")
                    if us:
                        ch.append((e.tick, us))
        return cls(smf.division, ch)

    @property
    def has_tempo(self):
        return self.explicit

    def seconds(self, tick):
        if self.division < 0:
            return tick * self._sec_per_tick
        i = bisect_right(self._starts, tick) - 1
        t0, s0, us = self._segs[i]
        return s0 + (tick - t0) * us / 1e6 / self.division

    def tick(self, seconds):
        if self.division < 0:
            return seconds / self._sec_per_tick
        i = max(0, bisect_right(self._secs, seconds) - 1)
        t0, s0, us = self._segs[i]
        return t0 + (seconds - s0) * 1e6 * self.division / us

    def us_at(self, tick):
        if self.division < 0:
            return DEFAULT_US
        return self._segs[bisect_right(self._starts, tick) - 1][2]

    def bpm_at(self, tick):
        return 60e6 / self.us_at(tick)


# ---------------------------------------------------------------- notes
@dataclass(frozen=True)
class Note:
    start: int
    end: int
    note: int
    vel: int
    channel: int


def pair_notes(events, channel=None):
    """Match note-ons to note-offs (same channel and key, first in first out). Notes still open at the end of the
    track end at its last tick. Returns notes sorted by (start, pitch)."""
    open_, out, last = {}, [], 0
    for e in events:
        last = max(last, e.tick)
        if e.status >= 0xF0 or (channel is not None and e.channel != channel):
            continue
        key = (e.channel, e.d1)
        if e.is_note_on():
            open_.setdefault(key, []).append((e.tick, e.d2))
        elif e.is_note_off() and open_.get(key):
            s, v = open_[key].pop(0)
            out.append(Note(s, max(e.tick, s), e.d1, v, e.channel))
    for (ch, n), lst in open_.items():
        for s, v in lst:
            out.append(Note(s, max(last, s), n, v, ch))
    return sorted(out, key=lambda x: (x.start, x.note))
