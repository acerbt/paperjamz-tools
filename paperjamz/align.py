"""Measure how far apart in time two recordings of the same music start.

The chart for a song was made against one particular recording.  A different copy of the song (a FLAC bought elsewhere, another
master, a version with a longer or shorter silence in front) has the same music at another time.  ``estimate`` finds that
difference, so the audio can be moved (``compose make --audio-offset``) or the chords and cues can be (``--offset``).

Method (needs numpy).  Both recordings are read as 8 kHz mono.  For each, a loudness curve is taken every 10 ms and reduced to its
rises (where notes and beats start), which survives a change of codec, level or EQ.  The two curves are cross-correlated over the
first ``window`` seconds (45 by default), within ``max_shift``; the peak is the offset, refined between steps.  If the two are the same master, a
second pass on the raw waveforms narrows it to a fraction of a millisecond.  A second look near the end of the recordings checks
that the offset still holds: a different speed or an edit makes them drift apart, and then no single offset fits.

What it cannot do: two different mixes of a song can differ in more than a shift.  The result carries a strength and a ratio
between the best and second-best peak; ``reliable`` is a rule of thumb on those, not a guarantee.  Listen to the start of the song.

Sign: ``offset_seconds`` is how much LATER the music occurs in the new recording than in the reference.
"""
from . import audioin

RATE = 8000
HOP = 80                       # 10 ms


class AlignError(Exception):
    pass


def _np():
    try:
        import numpy as np
        return np
    except ImportError:
        raise AlignError("alignment needs numpy (pip install numpy)")


def _flux(x):
    """Loudness rises, one value per 10 ms, with the slow trend removed and unit spread."""
    np = _np()
    n = len(x) // HOP
    if n < 50:
        raise AlignError("the recording is too short to measure")
    e = (x[:n * HOP].astype(np.float64).reshape(n, HOP) ** 2).mean(axis=1)
    lg = np.log(e + 1e-4 * (e.mean() + 1e-9) + 1e-12)
    f = np.maximum(np.diff(lg, prepend=lg[0]), 0.0)
    k = 101
    trend = np.convolve(f, np.ones(k) / k, mode="same")
    f = f - trend
    sd = f.std()
    return f / sd if sd > 0 else f


def _xcorr(a, b, lags):
    """sum_i a[i] * b[i + k] for each k in lags (positive k: b is later)."""
    np = _np()
    size = 1 << (len(a) + len(b) - 1).bit_length()
    c = np.fft.irfft(np.conj(np.fft.rfft(a, size)) * np.fft.rfft(b, size), size)
    return c[np.asarray(lags) % size]


def _peak(vals, lags, exclude=3):
    """-> (lag with parabolic refinement, peak, ratio to the best peak elsewhere)."""
    np = _np()
    i = int(np.argmax(vals))
    pk = float(vals[i])
    d = 0.0
    if 0 < i < len(vals) - 1:
        y0, y1, y2 = vals[i - 1], vals[i], vals[i + 1]
        den = y0 - 2 * y1 + y2
        if den != 0:
            d = 0.5 * (y0 - y2) / den
    mask = np.ones(len(vals), bool)
    mask[max(0, i - exclude):i + exclude + 1] = False
    other = float(vals[mask].max()) if mask.any() else 0.0
    return float(lags[i]) + d, pk, (pk / other if other > 0 else float("inf"))


def _coarse(fa, fb, max_lag):
    np = _np()
    lags = np.arange(-max_lag, max_lag + 1)
    vals = _xcorr(fa, fb, lags)
    lag, pk, ratio = _peak(vals, lags)
    norm = float(np.sqrt((fa ** 2).sum() * (fb ** 2).sum())) or 1.0
    return lag, pk / norm, ratio


def _fine(a, b, coarse_seconds, span=20.0, search=0.03):
    """Narrow the offset on the raw waveforms (same-master case).  -> (offset seconds, normalised correlation) or None."""
    np = _np()
    sh = int(round(coarse_seconds * RATE))
    start = int(min(len(a), len(b)) * 0.25)
    n = int(span * RATE)
    s = int(search * RATE)
    i0, i1 = max(0, start), min(len(a), start + n)
    j0 = i0 + sh - s
    j1 = i1 + sh + s
    if j0 < 0 or j1 > len(b) or i1 - i0 < RATE:
        return None
    x = a[i0:i1].astype(np.float64)
    y = b[j0:j1].astype(np.float64)
    x -= x.mean()
    y -= y.mean()
    lags = np.arange(0, 2 * s + 1)
    vals = _xcorr(x, y, lags)
    k, pk, _ = _peak(vals, lags)
    norm = float(np.sqrt((x ** 2).sum() * (y ** 2).sum())) or 1.0
    return coarse_seconds + (k - s) / RATE, pk / norm


def estimate_samples(a, b, max_shift=5.0, window=45.0):
    """a, b: sequences of samples at 8 kHz (the reference and the new recording).  -> dict, see ``report``."""
    np = _np()
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    fa_all, fb_all = _flux(a), _flux(b)
    w = int(window * 100)
    max_lag = int(max_shift * 100)
    for win in (w, 2000, 1000):                     # a speed difference smears a long window, so fall back to shorter ones
        if win > w:
            continue
        fa, fb = fa_all[:win + max_lag], fb_all[:win + max_lag]
        lag, strength, ratio = _coarse(fa, fb, max_lag)
        if strength >= 0.05 and ratio >= 1.5:
            break
    off = lag / 100.0
    notes = []
    fine = _fine(a, b, off)
    precise = False
    if fine and fine[1] >= 0.5:
        if abs(fine[0] - off) < 0.03:
            off, precise = fine[0], True
    reliable = strength >= 0.05 and ratio >= 1.5
    if not reliable:
        notes.append("no clear match: the two may not be the same music, or the part compared is silent")
    drift = None
    if reliable:
        L, m = 3000, 150                                    # the last 30 s, looked for within 1.5 s of where the start offset says
        sl = int(round(off * 100))
        s0 = min(len(fa_all) - L - 200, len(fb_all) - sl - L - m - 1)
        if s0 >= 3000 and s0 + sl - m >= 0:
            b0 = s0 + sl - m
            vals = _xcorr(fa_all[s0:s0 + L], fb_all[b0:b0 + L + 2 * m], np.arange(0, 2 * m + 1))
            k, pk, r2 = _peak(vals, np.arange(0, 2 * m + 1))
            if r2 >= 1.5:
                drift = (sl + (k - m)) * 10.0 - off * 1000.0
                if abs(drift) > 20:
                    notes.append("the offset is not constant: near the end the recordings differ by a further %+.0f ms (a different speed, "
                                 "or an edit), so one offset will not fit the whole song" % drift)
    return dict(offset_seconds=off, precise=precise, strength=strength, ratio=ratio, reliable=reliable, drift_ms=drift, notes=notes)


def estimate(reference, recording, max_shift=5.0, window=45.0):
    """Read two files (any format ffmpeg reads) and compare them."""
    a = audioin.load(reference, RATE)
    b = audioin.load(recording, RATE)
    if not a or not b:
        raise AlignError("one of the recordings is empty")
    return estimate_samples(a, b, max_shift, window)


def report(r, reference="the reference", recording="the new recording"):
    o = r["offset_seconds"]
    lines = ["%s: %+.3f s relative to %s (the music starts %s)" % (
        recording, o, reference, "later" if o > 0 else "earlier" if o < 0 else "at the same time"),
        "  measured to about %s; strength %.2f, peak ratio %.1f; %s" % (
            "a millisecond or less" if r["precise"] else "10 ms", r["strength"], min(r["ratio"], 99.0),
            "looks reliable" if r["reliable"] else "NOT reliable")]
    for n in r["notes"]:
        lines.append("  note: " + n)
    if r["reliable"]:
        lines.append("  to use it: compose make ... --audio %s --audio-offset %+.3f      (cuts or pads the audio so it matches)" % (recording, -o))
        lines.append("       or:   keep the audio and add  --offset %+.3f  (moves the chords and cues instead)" % o)
    return "\n".join(lines)
