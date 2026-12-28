import math, os, shutil, subprocess, wave
import pytest
np = pytest.importorskip("numpy")
from paperjamz import align, audioin

R = 8000


def music(seed, secs=100.0, rate=R):
    """Irregular hits (noise burst plus a decaying tone) over a slowly moving pad: nothing periodic to confuse a match."""
    rng = np.random.default_rng(seed)
    n = int(secs * rate); x = np.zeros(n)
    t = rng.uniform(0.2, 0.5)
    while t < secs - 1:
        i = int(t * rate); L = int(rng.uniform(0.1, 0.4) * rate); L = min(L, n - i)
        env = np.exp(-np.arange(L) / (0.25 * L)); f = rng.uniform(200, 2000)
        x[i:i + L] += env * (rng.normal(0, 0.3, L) + np.sin(2 * np.pi * f * np.arange(L) / rate) * rng.uniform(0.3, 0.8))
        t += rng.uniform(0.15, 0.9)
    x += 0.05 * np.sin(2 * np.pi * np.cumsum(200 + 50 * np.sin(np.arange(n) / rate / 3)) / rate)
    return x / np.abs(x).max() * 20000


def delayed(x, sec):
    n = int(round(abs(sec) * R))
    return np.concatenate([np.zeros(n), x]) if sec > 0 else x[n:]


def test_known_delay_found_to_a_millisecond():
    a = music(1)
    r = align.estimate_samples(a, delayed(a, 0.373))
    assert r["reliable"] and abs(r["offset_seconds"] - 0.373) < 0.002 and r["precise"] and not r["drift_ms"] or abs(r["drift_ms"]) < 20


def test_earlier_start_is_negative():
    a = music(2)
    r = align.estimate_samples(a, delayed(a, -0.2))
    assert r["reliable"] and abs(r["offset_seconds"] + 0.2) < 0.002


def test_zero_offset():
    a = music(3)
    assert abs(align.estimate_samples(a, a.copy())["offset_seconds"]) < 0.001


def test_survives_other_level_noise_and_a_filtered_copy():
    a = music(4)
    b = delayed(a, 0.55) * 0.4
    b = b + np.random.default_rng(9).normal(0, 800, len(b))
    b = np.convolve(b, np.ones(5) / 5, mode="same")                   # crude low-pass, like a different codec
    r = align.estimate_samples(a, b)
    assert r["reliable"] and abs(r["offset_seconds"] - 0.55) < 0.01


def test_unrelated_music_is_not_called_reliable():
    r = align.estimate_samples(music(5), music(6))
    assert not r["reliable"] and r["notes"]


def test_a_speed_difference_is_reported_as_drift():
    a = music(7, 100)
    t = np.arange(int(len(a) / 1.002)) * 1.002                       # played 0.2 % faster: 0.2 s apart after 100 s
    b = delayed(np.interp(t, np.arange(len(a)), a), 0.3)
    r = align.estimate_samples(a, b)
    assert r["drift_ms"] is not None and abs(r["drift_ms"]) > 20 and any("not constant" in n for n in r["notes"])


def test_constant_offset_shows_no_drift():
    a = music(8)
    r = align.estimate_samples(a, delayed(a, 1.25))
    assert r["drift_ms"] is not None and abs(r["drift_ms"]) < 20 and not r["notes"]


def test_too_short_is_an_error():
    with pytest.raises(align.AlignError):
        align.estimate_samples(np.zeros(100), np.zeros(100))


def test_report_says_which_option_to_use():
    a = music(10)
    r = align.estimate_samples(a, delayed(a, 0.4))
    t = align.report(r, "old.mp3", "new.flac")
    assert "--audio-offset -0.400" in t and "--offset +0.400" in t


def test_shift_pads_or_cuts():
    assert audioin.shift([1, 2, 3], 0.001, 2000) == [0, 0, 1, 2, 3]
    assert audioin.shift([1, 2, 3, 4], -0.001, 2000) == [3, 4]
    assert audioin.shift([1, 2], 0, 2000) == [1, 2]


def write_wav(path, x, rate=R):
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(np.clip(x, -32768, 32767).astype("<i2").tobytes())


def test_load_with_offset_and_align_on_files(tmp_path):
    a = music(11, 40)
    write_wav(str(tmp_path / "a.wav"), a); write_wav(str(tmp_path / "b.wav"), delayed(a, 0.25))
    pa = audioin.load(str(tmp_path / "a.wav"), R); pb = audioin.load(str(tmp_path / "b.wav"), R, offset=-0.25)
    assert abs(len(pa) - len(pb)) <= 2
    r = align.estimate(str(tmp_path / "a.wav"), str(tmp_path / "b.wav"))
    assert r["reliable"] and abs(r["offset_seconds"] - 0.25) < 0.003


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_a_24_bit_96k_stereo_flac_loads_and_aligns(tmp_path):
    a = music(12, 40, rate=96000)                                      # a hi-res "purchase": 24-bit, 96 kHz, two channels, 0.4 s of extra silence
    pcm = np.concatenate([np.zeros(int(0.4 * 96000)), a])
    for name, x, rate in (("ref.wav", a, 96000), ("new.wav", pcm, 96000)):
        st = np.repeat(x[:, None], 2, axis=1)
        with wave.open(str(tmp_path / name), "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(rate); w.writeframes(np.clip(st, -32768, 32767).astype("<i2").tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp_path / "new.wav"), "-sample_fmt", "s32", "-c:a", "flac", str(tmp_path / "new.flac")], check=True)
    out = audioin.load(str(tmp_path / "new.flac"), 18750)
    assert abs(len(out) - int(40.4 * 18750)) < 20 and max(abs(v) for v in out) > 3000
    r = align.estimate(str(tmp_path / "ref.wav"), str(tmp_path / "new.flac"))
    assert r["reliable"] and abs(r["offset_seconds"] - 0.4) < 0.01


def test_flac_without_ffmpeg_gets_a_helpful_message(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: None)
    p = tmp_path / "x.flac"; p.write_bytes(b"fLaC")
    with pytest.raises(audioin.AudioError, match="ffmpeg"):
        audioin.load(str(p))
