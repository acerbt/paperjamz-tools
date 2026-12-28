"""The song builder without switches: what the builder window does, as plain functions (no window needed, so it can be tested).

``Options`` holds the same settings as ``compose make``.  ``prepare`` reads the song and the audio once.  ``render`` mixes the
audio, moved by the current audio offset, with clicks or strums at the moments the chart says, so timing can be heard and the
audio nudged until they agree.  ``build`` is ``compose make`` itself, its text captured; the window adds no second code path
for writing a .pjs.

What a preview can and cannot tell you: it plays the chart's moments (beats, strum cues, chord changes) against the audio.
It is the chart that decides when things happen on the device; a preview that sounds right means the chart and the audio
agree, not that the song has been tried on hardware.
"""
import contextlib
import io
import os
from types import SimpleNamespace

from . import align, audioin, compose, preview

RATE = audioin.RATE


class BuilderError(Exception):
    pass


_DEFAULTS = dict(role="guitar", midi=None, chart=None, beats=None, bpm=None, chords=None, rhythm=None, key="auto", cues="auto",
                 rb_track=None, difficulty="expert", rb_which="strums", offset=0.0, cue_every=2.0, step=1.0, min_cells=1,
                 strum="auto", lines=24, instrument=None, wav=None, metronome=False, audio=None, save_edit=None, edit=None,
                 guitar_audio=None, audio_offset=0.0, rate=None, title=None, artist=None, out=None)


def Options(**kw):
    """Settings with the same names and defaults as ``compose make``."""
    bad = set(kw) - set(_DEFAULTS)
    if bad:
        raise TypeError("unknown setting(s): %s" % ", ".join(sorted(bad)))
    d = dict(_DEFAULTS)
    d.update(kw)
    return SimpleNamespace(**d)


def copy(o, **kw):
    d = dict(vars(o))
    d.update(kw)
    return Options(**d)


def song_key(o):
    """What decides the chart (everything but the audio offset, which only moves the audio)."""
    d = {k: v for k, v in vars(o).items() if k not in ("audio_offset", "out", "title", "artist", "instrument", "wav", "save_edit")}
    return repr(sorted((k, repr(v)) for k, v in d.items()))


class Session:
    """A song read once: the score, its events, and the first audio file unshifted at ``RATE``."""

    def __init__(self, opts, score, events, problems, audio, audio_path, play):
        self.opts, self.score, self.events, self.problems = opts, score, events, problems
        self.audio, self.audio_path, self.play = audio, audio_path, play
        self.key = song_key(opts)

    @property
    def role(self):
        return self.score.role

    def end(self, audio_offset=0.0):
        e = max((r[0] for r in self.events), default=0) / compose.EVENT_RATE
        if self.audio is not None:
            e = max(e, len(self.audio) / RATE + max(audio_offset, 0.0))
        return e

    def beats(self):
        """[(seconds, accent)] on every quarter note of the tempo map; accent on the first beat of each bar."""
        curve = compose.Curve(preview.tempo_changes(self.events))
        per = int(self.score.sigs[0][1]) if self.score.sigs else 4
        end = max((r[0] for r in self.events), default=0) / compose.EVENT_RATE
        if self.audio is not None:
            end = max(end, len(self.audio) / RATE)
        out, k = [], 0
        while True:
            t = curve.seconds(k)
            if t > end:
                return out
            out.append((t, k % per == 0))
            k += 1

    def strums(self):
        return preview.strum_times(self.events, self.opts.strum)

    def chord_changes(self):
        return [c[0] for c in preview.guide_from_events(self.events).chords]


def prepare(opts, previous=None):
    """Read the chart and (once) the audio.  ``previous``: an earlier Session, reused when nothing but the audio offset changed."""
    if previous is not None and previous.key == song_key(opts) and previous.audio_path == _first_audio(opts):
        previous.opts = opts
        return previous
    from . import cli
    try:
        sc = cli._make_score(opts)
    except OSError as e:
        raise BuilderError(str(e))
    except compose.ComposeError as e:
        raise BuilderError(str(e))
    play = []
    if opts.edit:
        try:
            play = compose.apply_edit_text(sc, open(opts.edit, encoding="utf-8-sig").read())
        except (OSError, compose.ComposeError) as e:
            raise BuilderError(str(e))
    audio = None
    path = _first_audio(opts)
    if previous is not None and previous.audio_path == path and path:
        audio = previous.audio
    elif path:
        try:
            audio = _np().asarray(audioin.load(path, RATE), dtype=_np().float32)
        except audioin.AudioError as e:
            raise BuilderError(str(e))
    ev = compose.events_from_score(sc)
    return Session(opts, sc, ev, compose.verify_events(ev, sc), audio, path, play)


def _first_audio(o):
    return compose.parse_stem_spec(o.audio[0])[0] if o.audio else None


def _np():
    try:
        import numpy as np
        return np
    except ImportError:
        raise BuilderError("previews need numpy (pip install numpy)")


# ---------------------------------------------------------------- sounds for the marks

def _tone(freq, ms, decay_ms, level=1.0, noise=0.0):
    np = _np()
    n = int(RATE * ms / 1000.0)
    t = np.arange(n) / RATE
    x = np.sin(2 * np.pi * freq * t)
    if noise:
        x = x + noise * np.random.default_rng(1).normal(0, 1, n)
    return (x * np.exp(-t * 1000.0 / decay_ms) * level).astype(np.float32)


def sounds():
    """name -> short waveform.  Beats are high ticks (the bar's first beat higher), strums a lower pluck, chord changes a soft low tone."""
    return {"beat": _tone(1000, 40, 10), "accent": _tone(1600, 50, 14), "strum": _tone(330, 160, 45, 0.9, 0.15),
            "chord": _tone(165, 220, 70, 0.6)}


def marks(session, kinds):
    """-> sorted [(seconds, sound name)] for the kinds asked for: 'beat', 'strum', 'chord'."""
    out = []
    if "beat" in kinds:
        out += [(t, "accent" if acc else "beat") for t, acc in session.beats()]
    if "strum" in kinds:
        out += [(t, "strum") for t in session.strums()]
    if "chord" in kinds:
        out += [(t, "chord") for t in session.chord_changes()]
    return sorted(out)


def render(session, audio_offset=0.0, start=0.0, length=20.0, kinds=("beat",), audio_gain=0.8, click_gain=0.7, split=False,
           instrument=None):
    """Mix the audio (moved by ``audio_offset``) with the chart's marks over [start, start + length] seconds of the chart's time.
    -> (int16 numpy array, rate); shape (n,) or, with ``split``, (n, 2): audio in the left ear, marks in the right.
    ``instrument``: a guitar .pji; the guitar's own strums (the engine's output) replace the strum ticks."""
    np = _np()
    end = session.end(audio_offset)
    if length is None or start + length > end:
        length = max(end - start, 0.0)
    if length <= 0:
        raise BuilderError("nothing to play from %.1f s on: the song ends at %.1f s" % (start, end))
    n = int(round(length * RATE))
    i0 = int(round(start * RATE))
    a = np.zeros(n, dtype=np.float32)
    if session.audio is not None:
        src = session.audio
        shift = int(round(audio_offset * RATE))
        lo, hi = i0 - shift, i0 - shift + n                  # which stretch of the file lands in the window
        s0, s1 = max(lo, 0), min(hi, len(src))
        if s1 > s0:
            a[s0 - lo:s1 - lo] = src[s0:s1]
    m = np.zeros(n, dtype=np.float32)
    snd = sounds()
    use = [k for k in kinds if not (instrument and k == "strum")]
    for t, name in marks(session, use):
        i = int(round(t * RATE)) - i0
        w = snd[name]
        if i + len(w) <= 0 or i >= n:
            continue
        j0, j1 = max(i, 0), min(i + len(w), n)
        m[j0:j1] += w[j0 - i:j1 - i]
    if instrument and "strum" in kinds:
        from . import sim
        pv = preview.preview_guitar(session.events, session.opts.strum)
        g = sim.render_commands(sim.Instrument(instrument), pv.commands, RATE)
        g = np.asarray(g, dtype=np.float32)
        g = g / max(float(np.abs(g).max()), 1e-9) if len(g) else g          # the engine's level is arbitrary: scale to full
        seg = g[i0:i0 + n]
        m[:len(seg)] += seg
    a *= audio_gain * 20000.0 / max(1.0, float(np.abs(session.audio).max()) if session.audio is not None and len(session.audio) else 1.0)
    m *= click_gain * 20000.0
    if split:
        out = np.stack([a, m], axis=1)
    else:
        out = a + m
    return np.clip(out, -32767, 32767).astype(np.int16), RATE


def wav_file_bytes(samples, rate):
    """WAV file bytes for a mono (n,) or stereo (n, 2) int16 array."""
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1 if samples.ndim == 1 else 2)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes(samples.astype("<i2").tobytes())
    return buf.getvalue()


def measure_offset(reference, session_or_path, max_shift=5.0):
    """How the audio would have to move to line up with ``reference`` (the recording the chart was made against).
    -> (audio_offset seconds to use, align's report).  Raises BuilderError when no match is found."""
    path = session_or_path if isinstance(session_or_path, str) or session_or_path is None else session_or_path.audio_path
    if not path:
        raise BuilderError("choose the audio first")
    try:
        r = align.estimate(reference, path, max_shift=max_shift)
    except (align.AlignError, audioin.AudioError, OSError) as e:
        raise BuilderError(str(e))
    text = align.report(r, os.path.basename(reference), os.path.basename(path))
    if not r["reliable"]:
        raise BuilderError(text)
    return -float(r["offset_seconds"]), text


def build(opts):
    """Run ``compose make`` with these settings.  -> (exit code, its text, with any error).  Writes ``opts.out`` when set."""
    from . import cli
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.cmd_compose_make(opts)
    return code, (out.getvalue() + err.getvalue()).strip()
