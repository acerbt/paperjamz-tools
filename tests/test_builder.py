import os, wave
import pytest
np = pytest.importorskip("numpy")
from paperjamz import builder, align, cli, compose

R = builder.RATE


def tone_wav(path, secs=12.0, lead=0.0, bpm=120):
    """Audio with a loud tick on every beat of `bpm`, beginning `lead` seconds late."""
    n = int(secs * R); x = np.zeros(n)
    t = lead
    while t < secs - 0.1:
        i = int(t * R); w = np.sin(2 * np.pi * 800 * np.arange(300) / R) * np.exp(-np.arange(300) / 60) * 20000
        x[i:i + 300] += w[:max(0, min(300, n - i))] if i < n else 0
        t += 60.0 / bpm
    with wave.open(path, "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(R); f.writeframes(x.astype("<i2").tobytes())


def drums(tmp, **kw):
    a = str(tmp / "a.wav"); tone_wav(a, **{k: v for k, v in kw.items() if k in ("lead",)})
    return builder.Options(role="drums", bpm=120, audio=[a], **{k: v for k, v in kw.items() if k not in ("lead",)})


def test_options_have_the_cli_names_and_reject_unknown():
    assert builder.Options().audio_offset == 0.0
    with pytest.raises(TypeError):
        builder.Options(nonsense=1)


def test_prepare_reads_chart_and_audio_and_reuses_them(tmp_path):
    o = drums(tmp_path)
    s = builder.prepare(o)
    assert s.role == "drums" and s.audio is not None and abs(len(s.audio) / R - 12.0) < 0.01 and not s.problems
    s2 = builder.prepare(builder.copy(o, audio_offset=0.3), s)
    assert s2 is s                                                   # only the audio offset changed: nothing is read again
    s3 = builder.prepare(builder.copy(o, bpm=100), s)
    assert s3 is not s


def test_beats_follow_the_tempo_and_accent_the_bar(tmp_path):
    s = builder.prepare(drums(tmp_path))
    b = s.beats()
    assert abs(b[1][0] - 0.5) < 0.01 and b[0][1] and not b[1][1] and b[4][1]


def _first_click(x, start_search=0):
    return int(np.argmax(np.abs(x[start_search:]) > 3000)) + start_search


def test_render_moves_audio_with_the_offset_and_keeps_marks_fixed(tmp_path):
    s = builder.prepare(drums(tmp_path, lead=0.0))
    left, _ = builder.render(s, 0.0, 0.0, 3.0, kinds=(), split=False)
    right, _ = builder.render(s, 0.25, 0.0, 3.0, kinds=(), split=False)
    assert abs(_first_click(right) - _first_click(left) - int(0.25 * R)) <= 2
    mk, _ = builder.render(s, 0.0, 0.0, 3.0, kinds=("beat",), split=True)
    assert mk.shape[1] == 2 and mk[:, 1].max() > 3000 and abs(int(np.argmax(mk[:, 1] > 3000))) <= 2 and mk[:, 0].max() > 3000


def test_negative_offset_cuts_the_start_and_window_start_works(tmp_path):
    s = builder.prepare(drums(tmp_path, lead=0.4))
    x, _ = builder.render(s, -0.4, 0.0, 2.0, kinds=(), split=False)
    assert _first_click(x) <= 3                                      # the 0.4 s of lead is gone: the click now falls on the beat
    y, _ = builder.render(s, 0.0, 5.0, 2.0, kinds=("beat",), split=True)
    assert len(y) == 2 * R


def test_audio_that_is_off_from_the_marks_is_visibly_off_and_the_fix_lines_it_up(tmp_path):
    s = builder.prepare(drums(tmp_path, lead=0.3))
    def gap(off):
        x, _ = builder.render(s, off, 0.0, 4.0, kinds=("beat",), split=True)
        return _first_click(x[:, 0]) - _first_click(x[:, 1])
    assert abs(gap(0.0) - int(0.3 * R)) <= 3
    assert abs(gap(-0.3)) <= 3


def test_measure_offset_gives_the_audio_offset_to_use(tmp_path):
    rng = np.random.default_rng(3)
    base = rng.normal(0, 1, 60 * R) * (rng.random(60 * R) < 0.0003) * 20000
    k = np.exp(-np.arange(800) / 150) * np.sin(np.arange(800) * 0.4)
    ref = np.convolve(base, k, mode="same") + rng.normal(0, 20, len(base))
    new = np.concatenate([np.zeros(int(0.35 * R)), ref])
    for name, x in (("ref.wav", ref), ("new.wav", new)):
        with wave.open(str(tmp_path / name), "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(R); f.writeframes(np.clip(x, -32767, 32767).astype("<i2").tobytes())
    off, text = builder.measure_offset(str(tmp_path / "ref.wav"), str(tmp_path / "new.wav"))
    assert abs(off + 0.35) < 0.01 and "reliable" in text                   # the new file is 0.35 s late: pull the audio 0.35 s earlier
    with pytest.raises(builder.BuilderError):
        builder.measure_offset(str(tmp_path / "ref.wav"), None)


def test_guitar_marks_from_a_chart(tmp_path):
    ch = tmp_path / "c.txt"
    ch.write_text("C F G C\n")
    o = builder.Options(role="guitar", chart=str(ch), bpm=100)
    s = builder.prepare(o)
    assert s.chord_changes() and s.strums()
    names = {n for _, n in builder.marks(s, ("strum", "chord"))}
    assert names == {"strum", "chord"}


def test_offset_now_moves_chart_sources_too(tmp_path):
    ch = tmp_path / "c.txt"; ch.write_text("C F G C\n")
    a = builder.prepare(builder.Options(chart=str(ch), bpm=100))
    b = builder.prepare(builder.Options(chart=str(ch), bpm=100, offset=0.5))
    assert abs(b.strums()[1] - a.strums()[1] - 0.5) < 0.01 or abs(b.strums()[0] - a.strums()[0] - 0.5) < 0.01


def test_build_matches_the_command_line_and_reports_errors(tmp_path):
    o = drums(tmp_path); o.out = str(tmp_path / "x.pjs"); o.title = "T"
    code, text = builder.build(o)
    assert code == 0 and os.path.getsize(o.out) > 1000 and "wrote" in text
    code, text = builder.build(builder.Options())
    assert code == 2 and "give --midi" in text


def test_missing_things_give_builder_errors(tmp_path):
    with pytest.raises(builder.BuilderError):
        builder.prepare(builder.Options(chart=str(tmp_path / "none.txt")))
    with pytest.raises(builder.BuilderError):
        builder.prepare(builder.Options(bpm=100, audio=[str(tmp_path / "missing.wav")]))
