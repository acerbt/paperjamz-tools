import hashlib
import json
import math
import os

import numpy as np
import pytest

from paperjamz import adpcm, pji, retone


def _tone(n, f, amp):
    return [int(amp * math.sin(2 * math.pi * f * i / 9375)) for i in range(n)]


def make_instrument(streams=(9000, 12000, 7000), amp=(8000, 5000, 12000)):
    """A small but valid guitar-type instrument: one note (12 columns) that uses the three sounds, and two click streams."""
    snd = []
    for k, (n, a) in enumerate(zip(streams, amp)):
        pcm = _tone(n, 220 * (k + 1), a)
        snd.append(dict(rate=9375, nsamples=n, data=adpcm.encode_frames(pcm)))
    for k in range(2):
        pcm = _tone(600, 1800, 9000)
        snd.append(dict(rate=9375, nsamples=600, data=adpcm.encode_frames(pcm)))
    ents = [(i % 3, 65536, 0x1000) for i in range(12)]
    m = dict(guid=bytes(range(16)), title="Testcaster", meta=[(0x10000, b"\0\0\0\0"), (1, b"Testcaster")], lo=40, hi=40, entries=ents,
             click_word0=65536, clicks=[(3, 65536, 4096), (4, 65536, 4096)], streams=snd, version=65537)
    return pji.build_pjig(m)


def render(d, fn):
    """Stand-in for the DAW: the reel passed through a function on numpy arrays."""
    wav, layout = retone.make_reel(d, gap=1.0)
    p = os.path.join(os.path.dirname(__file__), "_reel_tmp.wav")
    open(p, "wb").write(wav)
    try:
        x, rate = retone.read_wav(p)
    finally:
        os.remove(p)
    return fn(x), rate, layout


def test_reel_holds_every_sound_but_the_clicks_with_gaps():
    d = make_instrument()
    wav, layout = retone.make_reel(d, gap=2.0)
    assert [s["index"] for s in layout["streams"]] == [0, 1, 2]
    assert layout["skipped_clicks"] == [3, 4]
    assert layout["streams"][1]["start"] == pytest.approx(1.0 + 9000 / 9375 + 2.0, abs=1e-3)
    assert layout["source_sha256"] == hashlib.sha256(d).hexdigest()
    assert wav[:4] == b"RIFF" and wav[20:22] == b"\x01\x00" and wav[34:36] == b"\x18\x00"     # 24-bit PCM


def test_passing_the_reel_straight_back_gives_the_same_file_layout_and_nearly_the_same_sound():
    d = make_instrument()
    x, rate, layout = render(d, lambda x: x)
    out, rep = retone.build_from_render(d, x, rate, layout)
    assert len(out) == len(d)
    a, b = pji.pjig_model(d), pji.pjig_model(out)
    assert a["entries"] == b["entries"] and a["clicks"] == b["clicks"] and a["guid"] == b["guid"]
    assert [s["data"] for s in a["streams"][3:]] == [s["data"] for s in b["streams"][3:]]       # the clicks are untouched
    assert rep["gain_db"] == pytest.approx(0.0, abs=0.3)
    assert rep["min_adpcm_snr_db"] > 20
    assert rep["bytes"] <= retone.GUITAR_SLOT_BYTES


def test_one_gain_for_the_whole_instrument_keeps_the_balance_between_sounds():
    d = make_instrument()
    x, rate, layout = render(d, lambda x: x * 0.25)                      # the tone is 12 dB quieter
    out, rep = retone.build_from_render(d, x, rate, layout)              # match: brought back up, all sounds by the same amount
    assert rep["gain_db"] == pytest.approx(12.04, abs=0.3)
    assert len({round(s["gain_db"], 6) for s in rep["streams"]}) == 1
    x2, _, _ = render(d, lambda x: x * 0.25)
    out2, rep2 = retone.build_from_render(d, x2, rate, layout, gain="none")
    assert rep2["gain_db"] == 0.0
    out3, rep3 = retone.build_from_render(d, x2, rate, layout, gain=6)
    assert rep3["gain_db"] == pytest.approx(6.0)


def test_loud_renders_are_turned_down_together_and_the_report_says_so():
    d = make_instrument()
    x, rate, layout = render(d, lambda x: np.clip(x * 20, -5, 5))
    out, rep = retone.build_from_render(d, x, rate, layout)
    assert rep["limited"] or rep["gain_db"] < 0
    assert any("turned down together" in w for w in rep["warnings"]) == rep["limited"]
    m = pji.pjig_model(out)
    peak = max(abs(v) for s in m["streams"][:3] for v in adpcm.decode_frames(s["data"], s["nsamples"]))
    assert peak < 32768


def test_tails_longer_than_the_original_are_cut_and_reported():
    d = make_instrument()
    wav, layout = retone.make_reel(d, gap=3.0)
    open("_r.wav", "wb").write(wav)
    x, rate = retone.read_wav("_r.wav"); os.remove("_r.wav")
    y = x.copy()
    e = layout["streams"][0]
    end = int(round((e["start"] + e["seconds"]) * rate))
    y[end:end + rate] = 0.3 * np.sin(np.arange(rate) / 9.0)               # a ringing tail after the first sound
    out, rep = retone.build_from_render(d, y, rate, layout)
    assert any("still ringing" in w and "0" in w for w in rep["warnings"])
    assert len(out) == len(d)


def test_wrong_inputs_are_refused_with_a_reason():
    d = make_instrument()
    x, rate, layout = render(d, lambda x: x)
    with pytest.raises(retone.RetoneError, match="different instrument"):
        retone.build_from_render(d + b"\0", x, rate, layout)
    with pytest.raises(retone.RetoneError, match="Hz"):
        retone.build_from_render(d, x, 44100, layout)
    with pytest.raises(retone.RetoneError, match="silent"):
        retone.build_from_render(d, x * 0, rate, layout)
    with pytest.raises(retone.RetoneError, match="whole reel"):
        retone.build_from_render(d, x[: len(x) // 2], rate, layout)
    with pytest.raises(retone.RetoneError, match="only guitar-type"):
        retone.make_reel(b"PJID" + bytes(100))
    with pytest.raises(retone.RetoneError, match="one this program made"):
        retone.build_from_render(d, x, rate, {"format": "x"})


def test_title_and_identity_can_change_and_the_result_still_parses():
    d = make_instrument()
    x, rate, layout = render(d, lambda x: x)
    out, _ = retone.build_from_render(d, x, rate, layout, title="Testcaster Crunch", new_guid=True)
    m = pji.pjig_model(out)
    assert m["title"] == "Testcaster Crunch"
    assert m["guid"] != pji.pjig_model(d)["guid"]
    assert pji.parse(out)["sig"] == "PJIG"
    assert len(out) <= retone.GUITAR_SLOT_BYTES


def test_the_real_jamcaster_round_trips_when_the_data_is_there():
    root = os.environ.get("PJ_DATA")
    if not root or not os.path.exists(os.path.join(root, "instruments", "jamcaster.pji")):
        pytest.skip("PJ_DATA not set")
    d = open(os.path.join(root, "instruments", "jamcaster.pji"), "rb").read()
    x, rate, layout = render(d, lambda x: x)
    out, rep = retone.build_from_render(d, x, rate, layout)
    assert len(out) == len(d) and rep["min_adpcm_snr_db"] > 18


def test_dir_route_replaces_chosen_sounds_and_keeps_everything_else(tmp_path):
    from paperjamz import wavio
    d = make_instrument()
    wavio.write_wav(str(tmp_path / "test_stream01.wav"), _tone(4000, 330, 10000), 9375)     # shorter than the 12000 it replaces
    wavio.write_wav(str(tmp_path / "stream02.wav"), [int(9000 * math.sin(i / 5)) for i in range(16000)], 16000)   # another rate
    out, rep = retone.build_from_dir(d, str(tmp_path))
    a, b = pji.pjig_model(d), pji.pjig_model(out)
    assert a["entries"] == b["entries"] and a["clicks"] == b["clicks"] and a["guid"] == b["guid"]
    assert b["streams"][0]["data"] == a["streams"][0]["data"]
    assert [s["data"] for s in b["streams"][3:]] == [s["data"] for s in a["streams"][3:]]
    assert b["streams"][1]["nsamples"] == 4000
    assert b["streams"][2]["nsamples"] == pytest.approx(16000 * 9375 / 16000, abs=2)
    assert rep["kept"] == [0, 3, 4] and len(rep["replaced"]) == 2
    assert len(out) < len(d)
    assert all(p["adpcm_snr_db"] > 20 for p in rep["replaced"])


def test_dir_route_refuses_clicks_unknown_sounds_and_empty_folders(tmp_path):
    from paperjamz import wavio
    d = make_instrument()
    with pytest.raises(retone.RetoneError, match="no files named"):
        retone.build_from_dir(d, str(tmp_path))
    wavio.write_wav(str(tmp_path / "stream03.wav"), _tone(2000, 300, 5000), 9375)
    with pytest.raises(retone.RetoneError, match="only files are the metronome clicks"):
        retone.build_from_dir(d, str(tmp_path))
    wavio.write_wav(str(tmp_path / "stream00.wav"), _tone(3000, 300, 5000), 9375)
    out, rep = retone.build_from_dir(d, str(tmp_path))                                   # a click file next to a real one is ignored, with a note
    assert any("metronome click" in w for w in rep["warnings"]) and rep["kept"] == [1, 2, 3, 4]
    assert pji.pjig_model(out)["streams"][3]["data"] == pji.pjig_model(d)["streams"][3]["data"]
    os.remove(tmp_path / "stream03.wav"); os.remove(tmp_path / "stream00.wav")
    wavio.write_wav(str(tmp_path / "stream09.wav"), _tone(2000, 300, 5000), 9375)
    with pytest.raises(retone.RetoneError, match="no sound 9"):
        retone.build_from_dir(d, str(tmp_path))


def test_dir_route_refuses_what_would_not_fit_the_slot(tmp_path):
    from paperjamz import wavio
    d = make_instrument()
    wavio.write_wav(str(tmp_path / "stream00.wav"), [int(9000 * math.sin(i / 7)) for i in range(9375 * 300)], 9375)     # 300 s is about 1.4 MB, more than the whole slot
    with pytest.raises(retone.RetoneError, match="over the guitar's instrument slot"):
        retone.build_from_dir(d, str(tmp_path))


def test_dir_route_accepts_numbered_names_and_one_gain(tmp_path):
    from paperjamz import wavio
    d = make_instrument()
    for i, a in ((0, 2500), (1, 1200)):
        wavio.write_wav(str(tmp_path / ("s%02d_major_strum1_ds3.wav" % i)), _tone(3000 + 500 * i, 300, a), 9375)
    out, rep = retone.build_from_dir(d, str(tmp_path), gain="match")
    assert [p["index"] for p in rep["replaced"]] == [0, 1]
    assert rep["gain_db"] > 0                                           # they were quieter than the sounds they replace, so brought up together
    _, rep0 = retone.build_from_dir(d, str(tmp_path))
    assert rep0["gain_db"] == 0.0 and rep0["gain_mode"] == "none"
