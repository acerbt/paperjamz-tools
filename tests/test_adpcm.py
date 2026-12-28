import math
import random

from paperjamz import adpcm


def _tone(n, f=440.0, rate=18750, amp=12000):
    return [int(amp * math.sin(2 * math.pi * f * i / rate)) for i in range(n)]


def test_stream_length_formula_matches_encoder():
    for n in (1, 2, 506, 507, 508, 1013, 1014, 5000, 20000):
        x = _tone(n)
        assert len(adpcm.encode_frames(x)) == adpcm.stream_bytes_for(n), n


def test_roundtrip_is_close():
    x = _tone(20000)
    y = adpcm.decode_frames(adpcm.encode_frames(x), len(x))
    assert len(y) == len(x)
    err = sum((a - b) ** 2 for a, b in zip(x, y)) / len(x)
    sig = sum(a * a for a in x) / len(x)
    assert 10 * math.log10(sig / max(err, 1e-9)) > 25          # >25 dB SNR on a clean tone


def test_frame_first_sample_is_exact():
    x = _tone(3000)
    y = adpcm.decode_frames(adpcm.encode_frames(x), len(x))
    for k in range(0, len(x), adpcm.SPF):
        assert y[k] == x[k]


def test_frames_are_independent():
    random.seed(1)
    x = [int(random.gauss(0, 4000)) for _ in range(adpcm.SPF * 6)]
    data = adpcm.encode_frames(x)
    whole = adpcm.decode_frames(data, len(x))
    one = adpcm.decode_frames(data[2 * 256:3 * 256], adpcm.SPF)   # decode frame 2 alone
    assert one == whole[2 * adpcm.SPF:3 * adpcm.SPF]


def test_reencoding_a_decoded_frame_is_identical():
    random.seed(2)
    x = [int(random.gauss(0, 3000)) for _ in range(adpcm.SPF)]
    first = adpcm.encode_frames(x, si0=20)
    pcm = adpcm.decode_frames(first, adpcm.SPF)
    assert adpcm.encode_frames(pcm, si0=20) == first
