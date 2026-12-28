"""Tiny WAV helpers (16-bit mono PCM) so the core has no dependencies."""
import struct
import wave


def write_wav(path, samples, rate):
    """samples: iterable of ints (-32768..32767) or floats already in that range."""
    data = struct.pack("<%dh" % len(samples), *[max(-32768, min(32767, int(round(x)))) for x in samples])
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes(data)


def wav_bytes(samples, rate):
    """Return a complete WAV file as bytes (used for in-memory preview playback)."""
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes(struct.pack("<%dh" % len(samples), *[max(-32768, min(32767, int(x))) for x in samples]))
    return buf.getvalue()
