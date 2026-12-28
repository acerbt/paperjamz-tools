"""paperjamz.pjs - parse / build WowWee Paper Jamz Pro .pjs song containers (reverse-engineered).

Container (all little-endian u32):
  0x00  sig 'PJSG'|'PJSD'|'PJSM'
  0x04  version (0x00010001)
  0x08  off_meta, off_streams, off_events   (absolute offsets)
  meta    : 16-byte GUID, then table: count, (id, abs_offset)*count, then values [len][bytes] packed UNALIGNED; the section end is padded to 4
            ids seen: 1 title, 2 artist, 0x1000 duration (s, u32), 0x10000 total file size (u32)
  streams : table: count, (id, abs_offset)*count, then entries of 4 words
            (kind, stream_abs_offset, end_time_18750Hz, block) ; kind 2 entries carry 3 extra words
  events  : table: count, (id, abs_offset)*count, then value [n][n * 8-byte records]
            record = (time u32 @18750Hz timebase, 4 status bytes). Meta FF 51 03 tt spans 2 records.
  audio stream: 20-byte sub-header (2, rate, nsamples, nbytes, 507) + data
            nbytes = len(data)+4 ; data = 256-byte IMA-ADPCM frames (int16 pred, u8 index, 253 bytes)
            non-final streams are padded to a 4-byte boundary.
"""
import struct

from .adpcm import SPF

U32 = struct.Struct("<I")
def pad4(n):
    return (-n) & 3


# ---------------------------------------------------------------- container
def parse(d):
    sig = d[:4].decode("ascii")
    ver, off_meta, off_streams, off_events = struct.unpack_from("<4I", d, 4)
    song = dict(sig=sig, version=ver)

    # metadata
    song["guid"] = d[off_meta:off_meta + 16]
    p = off_meta + 16
    n = U32.unpack_from(d, p)[0]
    pairs = [struct.unpack_from("<2I", d, p + 4 + 8 * i) for i in range(n)]
    meta = []
    for mid, off in pairs:
        ln = U32.unpack_from(d, off)[0]
        meta.append((mid, d[off + 4:off + 4 + ln]))
    song["meta"] = meta

    # streams table
    n = U32.unpack_from(d, off_streams)[0]
    pairs = [struct.unpack_from("<2I", d, off_streams + 4 + 8 * i) for i in range(n)]
    entries = []
    bounds = [off for _, off in pairs] + [off_events]
    for (sid, off), nxt in zip(pairs, bounds[1:]):
        words = list(struct.unpack_from("<%dI" % ((nxt - off) // 4), d, off))
        # words: kind, stream_offset, then tail (end_time, blk, [extra words for kind 2])
        entries.append(dict(id=sid, kind=words[0], off=words[1], tail=words[2:]))
    streams = []
    for e in entries:
        o = e["off"]
        two, rate, ns, nb, spf = struct.unpack_from("<5I", d, o)
        assert two == 2 and spf == SPF
        data = d[o + 20:o + 16 + nb]
        streams.append(dict(entry=e, rate=rate, nsamples=ns, data=data))
    song["streams"] = streams

    # events
    n = U32.unpack_from(d, off_events)[0]
    pairs = [struct.unpack_from("<2I", d, off_events + 4 + 8 * i) for i in range(n)]
    tracks = []
    for tid, off in pairs:
        cnt = U32.unpack_from(d, off)[0]
        recs = [struct.unpack_from("<I4B", d, off + 4 + 8 * i) for i in range(cnt)]
        tracks.append((tid, recs))
    song["events"] = tracks
    return song


def build(song):
    sig = song["sig"].encode("ascii")
    # --- meta section
    body = bytearray(song["guid"])
    meta = song["meta"]
    tab_len = 4 + 8 * len(meta)
    vals = bytearray()
    ptrs = []
    base_rel = 16 + tab_len  # relative to section start
    for mid, v in meta:
        ptrs.append((mid, base_rel + len(vals)))
        vals += U32.pack(len(v)) + v   # values are packed unaligned
    body += U32.pack(len(meta))
    sec_meta_rel = [(mid, rel) for mid, rel in ptrs]
    meta_blob = (lambda start: bytes(body) + b"".join(
        struct.pack("<2I", mid, start + rel) for mid, rel in sec_meta_rel) + bytes(vals))
    off_meta = 0x14
    meta_bytes = meta_blob(off_meta)
    meta_bytes += b"\0" * pad4(len(meta_bytes))   # only the end of the section is padded
    off_streams = off_meta + len(meta_bytes)
    # --- streams table (needs stream offsets -> two-pass)
    streams = song["streams"]
    tracks = song["events"]
    n_st = len(streams)
    st_len = 4 + 8 * n_st + sum(8 + 4 * len(s["entry"]["tail"]) for s in streams)
    off_events = off_streams + st_len
    ev_len = 4 + 8 * len(tracks) + sum(4 + 8 * len(r) for _, r in tracks)
    pos = off_events + ev_len
    soffs = []
    stream_blobs = []
    for i, s in enumerate(streams):
        soffs.append(pos)
        nb = len(s["data"]) + 4
        blob = struct.pack("<5I", 2, s["rate"], s["nsamples"], nb, SPF) + s["data"]
        if i != n_st - 1:
            blob += b"\0" * pad4(len(blob))
        stream_blobs.append(blob)
        pos += len(blob)
    st = bytearray(U32.pack(n_st))
    p = off_streams + 4 + 8 * n_st
    for s in streams:
        st += struct.pack("<2I", s["entry"]["id"], p)
        p += 8 + 4 * len(s["entry"]["tail"])
    for i, s in enumerate(streams):
        e = s["entry"]
        st += struct.pack("<%dI" % (2 + len(e["tail"])), e["kind"], soffs[i], *e["tail"])
    # --- events
    ev = bytearray(U32.pack(len(tracks)))
    p = off_events + 4 + 8 * len(tracks)
    for tid, recs in tracks:
        ev += struct.pack("<2I", tid, p)
        p += 4 + 8 * len(recs)
    for tid, recs in tracks:
        ev += U32.pack(len(recs))
        for r in recs:
            ev += struct.pack("<I4B", *r)
    hdr = sig + struct.pack("<4I", song["version"], off_meta, off_streams, off_events)
    out = bytearray(hdr + meta_bytes + bytes(st) + bytes(ev) + b"".join(stream_blobs))
    for i, (mid, v) in enumerate(meta):                  # id 0x10000 = total file size
        if mid == 0x10000:
            voff = off_meta + 16 + 4 + 8 * len(meta) + sum(4 + len(x) for _, x in meta[:i]) + 4
            out[voff:voff + 4] = struct.pack("<I", len(out))
    return bytes(out)


# ---------------------------------------------------------------- event helpers
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
EVENT_RATE = 18750          # event timebase (samples/second), regardless of audio rate


def note_name(n):
    return "%s%d" % (NOTE_NAMES[n % 12], n // 12 - 1)


def _by_time(song, track=0):
    out = {}
    for t, a, b, c, d in song["events"][track][1]:
        out.setdefault(t, []).append((a, b, c))
    return out


def tempo_bpm(song, track=0):
    """Tempo from the FF 51 03 meta (spans two 8-byte records), or None."""
    recs = song["events"][track][1]
    for i, (t, a, b, c, d) in enumerate(recs):
        if (a, b, c) == (0xFF, 0x51, 0x03) and i + 1 < len(recs):
            us = (d << 16) | (recs[i + 1][1] << 8) | recs[i + 1][2]
            return 60_000_000.0 / us
    return None


def chords_and_cues(song, track=0):
    """Guitar songs: ([(t_sec, root_midi, 'major'|'minor')], [strum cue times in s]).

    A chord is a group of channel-0 note-ons at one time (root first; interval 3 = minor).
    CC 85 (always value 0) marks the strum cues (every 2 beats in the songs seen)."""
    chords, cues = [], []
    by = _by_time(song, track)
    for t in sorted(by):
        ons = sorted(b for a, b, c in by[t] if a == 0x90 and c > 0)
        if ons:
            iv = ons[1] - ons[0] if len(ons) > 1 else 4
            chords.append((t / EVENT_RATE, ons[0], "minor" if iv == 3 else "major"))
        if any(a == 0xB0 and b == 0x55 for a, b, c in by[t]):
            cues.append(t / EVENT_RATE)
    return chords, cues


def key_changes(song, track=0, channel=1, settle=0.02):
    """Key data = the set of channel-1 notes currently 'on': a scale of any size (the guitar sets in the shipped songs
    have five notes, the microphone and drum sets seven). Returns [(t_sec, [midi notes])] at every point where the
    set changes. Changes closer together than `settle` seconds are one change (a scale written a note at a time
    is not reported as five different scales)."""
    by = _by_time(song, track)
    cur, out = set(), []
    for t in sorted(by):
        before = set(cur)
        for a, b, c in by[t]:
            if a == 0x90 | channel and c > 0:
                cur.add(b)
            elif a in (0x80 | channel, 0x90 | channel):
                cur.discard(b)
        if cur != before:
            ts = t / EVENT_RATE
            if out and ts - out[-1][0] < settle:
                out.pop()
            out.append((ts, sorted(cur)))
    return out


def note_spans(song, channel=0, track=0):
    """[(start_s, end_s, midi_note, velocity)] for one channel (e.g. the mic melody on channel 0)."""
    open_, out = {}, []
    for t, a, b, c, d in song["events"][track][1]:
        if a == 0x90 | channel and c > 0:
            open_[b] = (t, c)
        elif a in (0x80 | channel, 0x90 | channel) and b in open_:
            s, v = open_.pop(b)
            out.append((s / EVENT_RATE, t / EVENT_RATE, b, v))
    return sorted(out)


# ---------------------------------------------------------------- creating songs from scratch
def make_song(sig, title, artist, guid, streams, events, end_time=None):
    """Assemble a song dict that build() accepts.  UNTESTED ON HARDWARE.

    streams: list of dict(rate, nsamples, data) (data = adpcm.encode_frames bytes)
    events : list of (time@18750Hz, b0, b1, b2, b3) 8-byte records, time-sorted
    """
    import os
    n0 = streams[0]["nsamples"] * EVENT_RATE // streams[0]["rate"]
    end = end_time if end_time is not None else n0
    dur = end // EVENT_RATE
    meta = [(0x10000, b"\0\0\0\0"), (0x1000, struct.pack("<I", dur)),
            (1, title.encode("latin1")), (2, artist.encode("latin1"))]
    song = dict(sig=sig, version=0x10001, guid=guid or os.urandom(16), meta=meta, events=[(1, list(events))],
                streams=[dict(entry=dict(id=i + 1, kind=1, off=0, tail=[end, 0x1000]), rate=s["rate"],
                              nsamples=s["nsamples"], data=s["data"]) for i, s in enumerate(streams)])
    return song
