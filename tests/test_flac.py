"""The FLAC encoder, checked by a small independent decoder (CRC-8, CRC-16 and MD5 all verified), and by libFLAC via
soundfile when that is installed."""
import hashlib
import io
import math
import random
import struct

import pytest

from paperjamz import flac


class _R:
    def __init__(self, b):
        self.v, self.n, self.pos = int.from_bytes(b, "big"), len(b) * 8, 0

    def get(self, k):
        self.pos += k
        return (self.v >> (self.n - self.pos)) & ((1 << k) - 1) if k else 0

    def signed(self, k):
        x = self.get(k)
        return x - (1 << k) if x >> (k - 1) else x


def decode(blob):
    """Decode our own subset of FLAC (mono, 16-bit, constant / verbatim / fixed subframes). Returns (samples, rate, tags)."""
    assert blob[:4] == b"fLaC"
    i, tags, info = 4, {}, None
    while True:
        h = blob[i]
        ln = int.from_bytes(blob[i + 1:i + 4], "big")
        body = blob[i + 4:i + 4 + ln]
        if h & 0x7F == 0:
            info = body
        elif h & 0x7F == 4:
            vl = struct.unpack_from("<I", body, 0)[0]
            p = 4 + vl
            cnt = struct.unpack_from("<I", body, p)[0]
            p += 4
            for _ in range(cnt):
                l = struct.unpack_from("<I", body, p)[0]
                k, _, v = body[p + 4:p + 4 + l].decode().partition("=")
                tags[k] = v
                p += 4 + l
        i += 4 + ln
        if h & 0x80:
            break
    packed = int.from_bytes(info[10:18], "big")
    rate, total = packed >> 44, packed & ((1 << 36) - 1)
    out = []
    while i < len(blob):
        start = i
        assert blob[i:i + 2] == b"\xff\xf8", "bad sync at %d" % i
        code = blob[i + 2] >> 4
        j = i + 4
        lead = blob[j]
        extra = 0 if lead < 0x80 else bin(lead).index("0", 2) - 3          # leading ones, minus the lead byte itself
        j += 1 + extra                                   # the frame number
        if code == 12:
            n = 4096
        elif code == 6:
            n, j = blob[j] + 1, j + 1
        elif code == 7:
            n, j = struct.unpack_from(">H", blob, j)[0] + 1, j + 2
        else:
            raise AssertionError(code)
        assert blob[j] == flac._crc8(blob[i:j]), "header CRC"
        r = _R(blob[j + 1:])
        assert r.get(1) == 0
        typ = r.get(6)
        assert r.get(1) == 0
        if typ == 0:
            out += [r.signed(16)] * n
            used = r.pos
        elif typ == 1:
            out += [r.signed(16) for _ in range(n)]
            used = r.pos
        else:
            o = typ - 8
            x = [r.signed(16) for _ in range(o)]
            assert r.get(2) == 0
            po = r.get(4)
            res = []
            for p in range(1 << po):
                cnt = (n >> po) - (o if p == 0 else 0)
                k = r.get(4)
                for _ in range(cnt):
                    q = 0
                    while r.get(1) == 0:
                        q += 1
                    u = (q << k) | r.get(k)
                    res.append(-((u + 1) >> 1) if u & 1 else u >> 1)
            for e in res:
                if o == 0:
                    x.append(e)
                else:
                    pred = {1: lambda: x[-1], 2: lambda: 2 * x[-1] - x[-2], 3: lambda: 3 * x[-1] - 3 * x[-2] + x[-3],
                            4: lambda: 4 * x[-1] - 6 * x[-2] + 4 * x[-3] - x[-4]}[o]()
                    x.append(e + pred)
            out += x
            used = r.pos
        end = j + 1 + (used + 7) // 8
        assert struct.unpack_from(">H", blob, end)[0] == flac._crc16(blob[i:end]), "frame CRC"
        i = end + 2
    assert len(out) == total
    assert hashlib.md5(struct.pack("<%dh" % total, *out)).digest() == info[18:34], "MD5"
    return out, rate, tags


def _mixed(seed=5, segments=14):
    rnd = random.Random(seed)
    x = []
    for _ in range(segments):
        amp, f = rnd.choice([3, 200, 6000, 30000]), rnd.random() / 3
        x += [max(-32768, min(32767, int(amp * math.sin(i * f)) + rnd.randint(-amp // 4 - 1, amp // 4 + 1)))
              for i in range(rnd.randint(1000, 6000))]
    return x


CASES = {
    "sine": [int(12000 * math.sin(i / 9)) for i in range(20000)],
    "noise": [random.Random(1).randint(-32768, 32767) for _ in range(9000)],
    "silence": [0] * 10000,
    "constant": [1234] * 5000,
    "extremes": [32767, -32768] * 3000,
    "short": [5, -3, 200, -32768, 32767] * 5,
    "one block": [int(900 * math.sin(i / 4)) for i in range(4096)],
    "mixed": _mixed(),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_round_trip(name):
    x = CASES[name]
    out, rate, _ = decode(flac.encode(x, 18750))
    assert out == x and rate == 18750


def test_more_than_127_frames_need_a_multibyte_frame_number():
    x = [int(5000 * math.sin(i / 7)) for i in range(4096 * 300 + 10)]       # 301 frames
    assert decode(flac.encode(x, 9375))[0] == x


def test_the_pure_python_path_gives_identical_bytes(monkeypatch):
    if flac.np is None:
        pytest.skip("numpy is not installed, so there is only one path")
    x = CASES["mixed"]
    fast = flac.encode(x, 18750)
    monkeypatch.setattr(flac, "np", None)
    assert flac.encode(x, 18750) == fast


def test_it_really_compresses_and_silence_is_tiny():
    assert len(flac.encode(CASES["sine"], 18750)) < len(CASES["sine"]) * 2 * 0.6
    assert len(flac.encode(CASES["silence"], 18750)) < 300


def test_tags_are_written_and_empty_ones_skipped():
    _, _, tags = decode(flac.encode(CASES["short"], 9375, {"title": "Check It Out", "artist": "", "album": "Paper Jamz Pro"}))
    assert tags == {"TITLE": "Check It Out", "ALBUM": "Paper Jamz Pro"}


def test_values_outside_16_bits_are_clipped_not_wrapped():
    out, _, _ = decode(flac.encode([40000, -40000, 5], 9375))
    assert out == [32767, -32768, 5]


@pytest.mark.parametrize("name", ["mixed", "noise", "sine"])
def test_libflac_agrees(name):
    sf = pytest.importorskip("soundfile")
    got, rate = sf.read(io.BytesIO(flac.encode(CASES[name], 9375)), dtype="int16")
    assert rate == 9375 and list(got) == CASES[name]
