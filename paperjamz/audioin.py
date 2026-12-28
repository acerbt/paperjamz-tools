"""paperjamz.audioin - get audio into the 16-bit mono PCM a song stream wants.

ffmpeg (if it is on PATH) does the work for any format, with a proper resampling filter. Without it, 16-bit PCM
WAV files are read directly and, if numpy is installed, low-passed and resampled here. Nothing else is guessed.
The converter inside the original app produced 18,750 Hz mono; that is the default.
"""
import os
import shutil
import subprocess
import wave

RATE = 18750


class AudioError(RuntimeError):
    pass


def shift(samples, seconds, rate):
    """Move audio later (seconds > 0: silence is put in front) or earlier (seconds < 0: that much is cut from the start)."""
    n = int(round(abs(seconds) * rate))
    if n == 0:
        return samples
    return [0] * n + list(samples) if seconds > 0 else list(samples[n:])


def load(path, rate=RATE, gain=1.0, offset=0.0):
    """-> list of int ``rate`` Hz mono samples (-32768..32767).  ``offset`` moves the audio later (positive: silence in front) or
    earlier (negative: cut from the start), for a recording whose start differs from the one the chart was made against."""
    return shift(_load(path, rate, gain), offset, rate)


_NEEDS_FFMPEG = (".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aif", ".aiff", ".mp4", ".alac")


def _load(path, rate, gain):
    ff = shutil.which("ffmpeg")
    if ff:
        cmd = [ff, "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(int(rate)), "-f", "s16le", "-"]
        if gain != 1.0:
            cmd[cmd.index("-vn") + 1:cmd.index("-vn") + 1] = ["-af", "volume=%g" % gain]
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode != 0:
            raise AudioError("ffmpeg could not read %s: %s" % (path, r.stderr.decode("utf-8", "replace").strip()[:300]))
        import array
        a = array.array("h")
        a.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
        return list(a)
    try:
        w = wave.open(path, "rb")
    except (wave.Error, EOFError, OSError) as e:
        hint = ""
        if str(path).lower().endswith(_NEEDS_FFMPEG):
            hint = (" - this looks like %s, which needs ffmpeg: install it (on Windows: winget install Gyan.FFmpeg, then open a new "
                    "window so it is on PATH) or convert the file to a 16-bit WAV first" % os.path.splitext(str(path))[1].lstrip(".").upper())
        raise AudioError("without ffmpeg only 16-bit PCM WAV files can be read (%s: %s)%s" % (path, e, hint))
    with w:
        if w.getsampwidth() != 2:
            raise AudioError("without ffmpeg only 16-bit WAV files can be read; this one has %d-bit samples" % (8 * w.getsampwidth()))
        ch, sr, raw = w.getnchannels(), w.getframerate(), w.readframes(w.getnframes())
    try:
        import numpy as np
    except ImportError:
        raise AudioError("install numpy or ffmpeg to convert audio")
    x = np.frombuffer(raw, dtype="<i2").astype(np.float64).reshape(-1, ch).mean(axis=1) * gain
    if sr != rate:
        x = _resample(x, sr, rate)
    return np.clip(np.round(x), -32768, 32767).astype(int).tolist()


def _resample(x, sr, rate):
    import numpy as np
    if rate < sr:                                         # low-pass first: windowed sinc at 0.45 of the new rate
        fc = 0.45 * rate / sr
        n = 255
        k = np.arange(n) - n // 2
        h = np.sinc(2 * fc * k) * np.hamming(n)
        h /= h.sum()
        x = np.convolve(x, h, mode="same")
    m = int(len(x) * rate / sr)
    return np.interp(np.arange(m) * sr / rate, np.arange(len(x)), x)
