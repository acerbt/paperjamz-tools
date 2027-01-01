"""paperjamz.retone - re-render a guitar instrument's sounds through your own effects and rebuild the .pji (needs numpy, scipy).

The workflow:
  1. make_reel(): every sound of a guitar-type .pji (PJIG) decoded and laid end to end on one WAV, with silence between them,
     plus a layout file that says where each one sits. The two metronome clicks are left out (they are not guitar sounds).
  2. Put the reel in a DAW, run it through the amp or effects (one render per tone) and render it to one WAV.
  3. build_from_render(): cut the render back into sounds using the layout, bring each to the instrument's own rate (9375 Hz),
     encode it, and rebuild the .pji with the same note table, the same lengths and everything else unchanged.

Every sound keeps the length it had, so the rebuilt file is the same size as the original (plus or minus a changed title), which is what
the unit's instrument slot needs. Anything a tone adds after the original length (reverb and delay tails) is cut off with a short fade,
and the report says how much was cut. Nothing here writes to a unit.

Same sound level for every note: one gain for the whole instrument (matching the original's overall loudness, then lowered if
anything would clip), never a gain per note, so the tone keeps its own balance between notes.
"""
import hashlib
import json
import math
import struct

from . import adpcm, pji, wavio

GUITAR_SLOT_BYTES = 0x120000      # the guitar's instrument slot (docs/DEVICE.md)
REEL_RATE = 48000                 # 9375 x 128 / 25: an exact ratio, so the decoded sounds are resampled without rounding


class RetoneError(Exception):
    pass


def _np():
    try:
        import numpy as np
        from scipy import signal
    except ImportError as e:              # pragma: no cover
        raise RetoneError("re-toning needs numpy and scipy (pip install numpy scipy)") from e
    return np, signal


def _model(d):
    if d[:4] != b"PJIG":
        raise RetoneError("only guitar-type instruments (PJIG) can be re-toned; this file is %r" % d[:4].decode("latin1"))
    return pji.pjig_model(d)


def tone_streams(m):
    """Indices of the sounds that are re-toned: every stream except the two metronome clicks."""
    clicks = {c[0] for c in m["clicks"]}
    return [i for i in range(len(m["streams"])) if i not in clicks]


def _pcm(np, stream):
    return np.array(adpcm.decode_frames(stream["data"], stream["nsamples"]), dtype=np.float64) / 32768.0


def make_reel(d, rate=REEL_RATE, gap=4.0, lead=1.0):
    """-> (wav bytes, layout dict). `gap` seconds of silence after every sound gives reverb and delay room to ring out."""
    np, signal = _np()
    m = _model(d)
    if rate % 9375 == 0:
        up, down = rate // 9375, 1
    else:
        g = math.gcd(rate, 9375); up, down = rate // g, 9375 // g
    parts, pos, entries = [np.zeros(int(round(lead * rate)))], int(round(lead * rate)), []
    for i in tone_streams(m):
        s = m["streams"][i]
        if s["rate"] != 9375:
            raise RetoneError("stream %d is %d Hz, not 9375 Hz" % (i, s["rate"]))
        x = signal.resample_poly(_pcm(np, s), up, down)
        parts += [x, np.zeros(int(round(gap * rate)))]
        entries.append(dict(index=i, start=pos / rate, seconds=s["nsamples"] / 9375.0, samples=s["nsamples"]))
        pos += len(x) + int(round(gap * rate))
    pcm = np.concatenate(parts)
    peak = float(np.max(np.abs(pcm))) or 1.0
    layout = dict(format="paperjamz-reel-1", title=m["title"], rate=rate, gap=gap, lead=lead, source_sha256=hashlib.sha256(d).hexdigest(),
                  skipped_clicks=sorted({c[0] for c in m["clicks"]}), streams=entries, peak=peak)
    return wav_float_bytes(pcm, rate), layout


def wav_float_bytes(x, rate):
    """Mono 24-bit PCM WAV (every DAW reads it) from floats in -1..1."""
    np, _ = _np()
    v = np.clip(np.round(np.asarray(x) * 8388607.0), -8388608, 8388607).astype("<i4")
    raw = v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    n = len(raw)
    hdr = b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 3, 3, 24) + b"data" + struct.pack("<I", n)
    return hdr + raw


def read_wav(path):
    """-> (mono float64 array in -1..1, rate). Any common PCM or float WAV, any channel count (averaged to mono)."""
    np, _ = _np()
    from scipy.io import wavfile
    try:
        rate, x = wavfile.read(path)
    except Exception as e:
        raise RetoneError("could not read %s as a WAV file: %s" % (path, e)) from e
    if x.dtype.kind == "u":
        x = (x.astype(np.float64) - 128) / 128.0
    elif x.dtype.kind == "i":
        x = x.astype(np.float64) / float(1 << (8 * x.dtype.itemsize - 1))
    else:
        x = x.astype(np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    return x, int(rate)


def _db(v):
    return 20 * math.log10(v) if v > 1e-9 else -99.0


def build_from_render(d, x, rate, layout, gain="match", limit=0.98, fade_ms=30.0, title=None, new_guid=False, only=None):
    """Rebuild the instrument `d` with each sound taken from the rendered mono signal `x` (at `rate`).
    gain: "match" (one gain so the whole instrument is as loud, by RMS, as the original), "none", or a number of decibels.
    Returns (new .pji bytes, report dict). Raises RetoneError for anything that does not fit; never returns a half-made file."""
    np, signal = _np()
    if layout.get("format") != "paperjamz-reel-1":
        raise RetoneError("the layout file is not one this program made")
    if layout["source_sha256"] != hashlib.sha256(d).hexdigest():
        raise RetoneError("the layout was made from a different instrument file than the one given")
    if rate != layout["rate"]:
        raise RetoneError("the render is %d Hz but the reel was %d Hz; render at the project's rate and leave the sample rate setting alone" % (rate, layout["rate"]))
    m = _model(d)
    need = int(round(layout["streams"][-1]["start"] * rate)) + int(round(layout["streams"][-1]["seconds"] * rate))
    if len(x) < need:
        raise RetoneError("the render is %.1f s long but the reel is at least %.1f s; render the whole reel, start to end" % (len(x) / rate, need / rate))
    if len(x) > need + int(round((layout["gap"] + 30) * rate)):
        raise RetoneError("the render is %.1f s long but the reel is about %.1f s; render only the reel, not more" % (len(x) / rate, (need + layout["gap"] * rate) / rate))
    g = math.gcd(9375, rate)
    up, down = 9375 // g, rate // g
    wanted = set(only) if only is not None else None
    cut, per = {}, []
    for e in layout["streams"]:
        i, n = e["index"], e["samples"]
        a = int(round(e["start"] * rate))
        seg_len = int(round(n / 9375.0 * rate))
        seg = x[a:a + seg_len].copy()
        tail = x[a + seg_len:a + seg_len + int(round(min(layout["gap"], 2.0) * rate))]
        f = min(len(seg), max(1, int(fade_ms / 1000.0 * rate)))
        seg[-f:] *= np.linspace(1.0, 0.0, f)
        y = signal.resample_poly(seg, up, down)
        y = (y[:n] if len(y) >= n else np.concatenate([y, np.zeros(n - len(y))]))
        cut[i] = y
        ref = _pcm(np, m["streams"][i])
        per.append(dict(index=i, samples=n, rms_db=_db(float(np.sqrt(np.mean(y ** 2)))), orig_rms_db=_db(float(np.sqrt(np.mean(ref ** 2)))),
                        peak_db=_db(float(np.max(np.abs(y)))), tail_db=_db(float(np.sqrt(np.mean(tail ** 2)))) if len(tail) else -99.0))
    allx = np.concatenate([cut[i] for i in sorted(cut)])
    allr = np.concatenate([_pcm(np, m["streams"][i]) for i in sorted(cut)])
    rms_new, rms_old = float(np.sqrt(np.mean(allx ** 2))), float(np.sqrt(np.mean(allr ** 2)))
    if rms_new < 1e-5:
        raise RetoneError("the render is silent (nothing louder than -100 dB); check the effect was not bypassed and the whole reel was rendered")
    if gain == "match":
        k = rms_old / rms_new
    elif gain == "none":
        k = 1.0
    else:
        k = 10 ** (float(gain) / 20.0)
    peak = float(np.max(np.abs(allx))) * k
    limited = peak > limit
    k_wanted = k
    if limited:
        k *= limit / peak
    notes = []
    streams = [dict(rate=s["rate"], nsamples=s["nsamples"], data=s["data"]) for s in m["streams"]]
    snr = []
    for i, y in sorted(cut.items()):
        if wanted is not None and i not in wanted:
            continue
        target = np.clip(y * k, -1.0, 1.0)
        pcm = [int(v) for v in np.clip(np.round(target * 32767.0), -32768, 32767)]
        data = adpcm.encode_frames(pcm)
        assert len(data) == adpcm.stream_bytes_for(len(pcm)) == len(streams[i]["data"])
        back = np.array(adpcm.decode_frames(data, len(pcm)), dtype=np.float64)
        ref = np.array(pcm, dtype=np.float64)
        err = float(np.sum((ref - back) ** 2)) or 1e-9
        sig = float(np.sum(ref ** 2)) or 1e-9
        snr.append(10 * math.log10(sig / err))
        streams[i]["data"] = data
    for p in per:
        p["gain_db"] = _db(k)
    model = dict(m, streams=streams)
    if title is not None:
        t = title.encode("latin1", "replace")
        if not 0 < len(t) < 200:
            raise RetoneError("the title must be 1 to 199 characters")
        model["meta"] = [(mid, t if mid == 1 else v) for mid, v in m["meta"]]
    if new_guid:
        import os
        model["guid"] = os.urandom(16)
    out = pji.build_pjig(model)
    if len(out) > GUITAR_SLOT_BYTES:
        raise RetoneError("the instrument is %d bytes, %d over the guitar's instrument slot (%d)" % (len(out), len(out) - GUITAR_SLOT_BYTES, GUITAR_SLOT_BYTES))
    back = pji.pjig_model(out)
    if [(e[0], e[1], e[2]) for e in back["entries"]] != [(e[0], e[1], e[2]) for e in m["entries"]] or len(back["streams"]) != len(m["streams"]):
        raise RetoneError("internal check failed: the rebuilt note table differs from the original")
    report = dict(gain_db=_db(k), gain_mode=str(gain), limited=limited, bytes=len(out), slot_bytes=GUITAR_SLOT_BYTES, original_bytes=len(d),
                  min_adpcm_snr_db=min(snr) if snr else None, streams=per,
                  warnings=[])
    hot = [p["index"] for p in per if p["tail_db"] > p["peak_db"] + _db(k) - 40 and p["tail_db"] > -60]
    if hot:
        report["warnings"].append("these sounds were still ringing at the end of their original length and were cut with a fade of %g ms: %s" % (fade_ms, ", ".join(map(str, hot))))
    if limited:
        report["warnings"].append("the loudest sound would have clipped, so every sound was turned down together by %.1f dB" % (_db(k_wanted) - _db(k)))
    if snr and min(snr) < 15:
        report["warnings"].append("some sounds are noisy after the unit's 4-bit encoding (lowest signal-to-noise %.1f dB); very distorted tones do this" % min(snr))
    return out, report


def build_from_dir(d, folder, title=None, new_guid=False, gain="none", limit=0.98):
    """The plain input/output route: replace chosen sounds with WAV files, one file per sound, and leave everything else exactly as it was.
    Files are named like `extract` names them (`jamcaster_stream07.wav`, or just `stream07.wav`), or start with the number (`s07_anything.wav`); any sound without a file, and the
    two metronome clicks, are kept as they are. A file may be any rate and length (it is brought to 9375 Hz, mono); the note table,
    which sound each key plays and its pitch ratio are untouched. gain: "none" (levels as given, the default), "match" (one gain for all the
    replaced sounds so that together they are as loud, by RMS, as the originals they replace) or a number of decibels; either way one gain for
    everything, lowered further if anything would clip. Returns (new .pji bytes, report)."""
    import os
    import re
    np, signal = _np()
    m = _model(d)
    found = {}
    for name in sorted(os.listdir(folder)):
        mm = re.search(r"stream(\d+)\.wav$", name, re.I) or re.match(r"s(\d+)[_.\-]", name, re.I)
        if mm:
            i = int(mm.group(1))
            if i in found:
                raise RetoneError("two files for sound %d: %s and %s" % (i, found[i], name))
            found[i] = name
    if not found:
        raise RetoneError("no files named like stream07.wav in %s" % folder)
    bad = [i for i in found if i >= len(m["streams"])]
    if bad:
        raise RetoneError("this instrument has sounds 0 to %d; there is no sound %s" % (len(m["streams"]) - 1, bad[0]))
    clicks = {c[0] for c in m["clicks"]}
    ignored = sorted(clicks & set(found))          # a folder straight from `extract` holds the two clicks too; they are always kept
    found = {i: n for i, n in found.items() if i not in clicks}
    if not found:
        raise RetoneError("the only files are the metronome clicks, which are always kept as they are")
    streams = [dict(s) for s in m["streams"]]
    ys = {}
    for i, name in sorted(found.items()):
        x, rate = read_wav(os.path.join(folder, name))
        if len(x) < 64:
            raise RetoneError("%s is too short to be a sound" % name)
        g = math.gcd(9375, rate)
        y = x if rate == 9375 else signal.resample_poly(x, 9375 // g, rate // g)
        n0 = m["streams"][i]["nsamples"]
        if y is not x and 0 < abs(len(y) - n0) <= 8:       # a sample or two off from resampling: keep the original length exactly
            y = y[:n0] if len(y) > n0 else np.concatenate([y, np.zeros(n0 - len(y))])
        ys[i] = y
    allnew = np.concatenate([ys[i] for i in sorted(ys)])
    allold = np.concatenate([_pcm(np, m["streams"][i]) for i in sorted(ys)])
    rms_new, rms_old = float(np.sqrt(np.mean(allnew ** 2))), float(np.sqrt(np.mean(allold ** 2)))
    if rms_new < 1e-5:
        raise RetoneError("the files are silent (nothing louder than -100 dB)")
    k = rms_old / rms_new if gain == "match" else 1.0 if gain == "none" else 10 ** (float(gain) / 20.0)
    k_wanted = k
    peak = float(np.max(np.abs(allnew))) * k
    limited = peak > limit and gain != "none"
    if limited:
        k *= limit / peak
    per = []
    for i, name in sorted(found.items()):
        y = ys[i] * k
        over = int(np.sum(np.abs(y) > 1.0))
        pcm = [int(v) for v in np.clip(np.round(y * 32767.0), -32768, 32767)]
        data = adpcm.encode_frames(pcm)
        back = np.array(adpcm.decode_frames(data, len(pcm)), dtype=np.float64)
        ref = np.array(pcm, dtype=np.float64)
        snr = 10 * math.log10((float(np.sum(ref ** 2)) or 1e-9) / (float(np.sum((ref - back) ** 2)) or 1e-9))
        per.append(dict(index=i, file=name, seconds=len(pcm) / 9375.0, was_seconds=m["streams"][i]["nsamples"] / 9375.0, clipped=over,
                        peak_db=_db(float(np.max(np.abs(y)))), rms_db=_db(float(np.sqrt(np.mean(y ** 2)))),
                        was_rms_db=_db(float(np.sqrt(np.mean(_pcm(np, m["streams"][i]) ** 2)))), adpcm_snr_db=snr))
        streams[i] = dict(rate=9375, nsamples=len(pcm), data=data)
    model = dict(m, streams=streams)
    if title is not None:
        t = title.encode("latin1", "replace")
        if not 0 < len(t) < 200:
            raise RetoneError("the title must be 1 to 199 characters")
        model["meta"] = [(mid, t if mid == 1 else v) for mid, v in m["meta"]]
    if new_guid:
        import os as _os
        model["guid"] = _os.urandom(16)
    out = pji.build_pjig(model)
    if len(out) > GUITAR_SLOT_BYTES:
        raise RetoneError("the instrument is %d bytes, %d over the guitar's instrument slot (%d); shorten some sounds" % (len(out), len(out) - GUITAR_SLOT_BYTES, GUITAR_SLOT_BYTES))
    back = pji.pjig_model(out)
    if back["entries"] != m["entries"] or back["clicks"] != m["clicks"] or len(back["streams"]) != len(m["streams"]):
        raise RetoneError("internal check failed: the rebuilt note table differs from the original")
    warnings = ["sound %d is a metronome click: its file was ignored and the original kept" % i for i in ignored]
    warnings += ["%s: %d samples were beyond full scale and were clipped" % (p["file"], p["clipped"]) for p in per if p["clipped"]]
    warnings += ["%s is %.1f s long, %.1f s longer than the sound it replaces; the file grew to %d bytes of %d" % (p["file"], p["seconds"], p["seconds"] - p["was_seconds"], len(out), GUITAR_SLOT_BYTES)
                 for p in per if p["seconds"] > p["was_seconds"] + 0.5]
    if limited:
        warnings.append("the loudest sound would have clipped, so every sound was turned down together by %.1f dB" % (_db(k_wanted) - _db(k)))
    return out, dict(bytes=len(out), slot_bytes=GUITAR_SLOT_BYTES, original_bytes=len(d), replaced=per, kept=[i for i in range(len(m["streams"])) if i not in found],
                     gain_db=_db(k), gain_mode=str(gain), limited=limited, warnings=warnings)
