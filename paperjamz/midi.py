"""A minimal Standard MIDI File writer (format 1, pure Python)."""
import struct


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


class Track:
    def __init__(self, name=""):
        self.events, self.end = [], 0          # (tick, order, seq, bytes)
        if name:
            self.meta(0, 0x03, name.encode("latin1", "replace"), order=0)

    def add(self, tick, data, order=1):
        self.events.append((int(tick), order, len(self.events), bytes(data)))
        self.end = max(self.end, int(tick))

    def meta(self, tick, kind, payload, order=1):
        self.add(tick, bytes([0xFF, kind]) + vlq(len(payload)) + payload, order)

    def text(self, tick, s):
        self.meta(tick, 0x01, s.encode("latin1", "replace"))

    def tempo(self, tick, us_per_quarter):
        self.meta(tick, 0x51, struct.pack(">I", us_per_quarter)[1:], order=0)

    def time_signature(self, tick, nn, dd, cc, bb):
        self.meta(tick, 0x58, bytes([nn, dd, cc, bb]), order=0)

    def encode(self, end_tick=None):
        body, last = bytearray(), 0
        for tick, _, _, data in sorted(self.events, key=lambda e: e[:3]):
            body += vlq(tick - last) + data
            last = tick
        end = max(self.end, end_tick or 0)
        body += vlq(end - last) + b"\xff\x2f\x00"
        return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def encode(tracks, ppq=960, end_ticks=None, fmt=1):
    """tracks: list of Track; end_ticks: optional explicit end-of-track ticks (same length); fmt 0 needs one track."""
    assert fmt == 1 or len(tracks) == 1
    end_ticks = end_ticks or [None] * len(tracks)
    return (b"MThd" + struct.pack(">IHHH", 6, fmt, len(tracks), ppq)
            + b"".join(t.encode(e) for t, e in zip(tracks, end_ticks)))
