"""paperjamz.pji - parse / build WowWee Paper Jamz Pro .pji instruments (reverse-engineered).

PJIG (guitar-type): u32 sig,ver, 3 section offsets. PJID (drum kit): 4 section offsets.
  section0: 16-byte GUID + table(count,(id,off)*) + [len][bytes] title
  section1: u16 note_lo, u16 note_hi, then 12-byte entries (stream_abs_offset, pitch_ratio_16.16, flags)
            guitar: (hi-lo+1) notes x 12 columns   drum kit: 23 notes x 2 columns
            pitch ratio = 2^(semitones/12) * 65536 ; flags 0x1000, | 0x10000 on palm-mute note columns (marks a palm-muted note)
  section2: trailer ([u32] + extra entries) up to first audio stream
  streams : 20-byte sub-header (2, rate, nsamples, nbytes, 507) + 256-byte IMA-ADPCM frames, same as .pjs
"""
import struct

from .adpcm import SPF

def parse(d):
    sig = d[:4].decode()
    n = 3 if sig == "PJIG" else 4
    offs = list(struct.unpack_from("<%dI" % n, d, 8))
    guid = d[offs[0]:offs[0] + 16]
    # title: first length-prefixed value after the table (table at +16)
    cnt = struct.unpack_from("<I", d, offs[0] + 16)[0]
    pairs = [struct.unpack_from("<2I", d, offs[0] + 20 + 8 * i) for i in range(cnt)]
    title = ""
    for mid, moff in pairs:          # id 1 is the title; pointers are absolute file offsets (kits point at a copy in sec3)
        if mid == 1 and 0 < moff < len(d) - 4:
            ln = struct.unpack_from("<I", d, moff)[0]
            if 0 < ln < 200:
                title = d[moff + 4:moff + 4 + ln].decode("latin1")
    lo, hi = struct.unpack_from("<2H", d, offs[1])
    ncols = 12 if sig == "PJIG" else 2
    nent = (hi - lo + 1) * ncols
    ents = [struct.unpack_from("<3I", d, offs[1] + 4 + 12 * i) for i in range(nent)]
    # streams
    streams, i = [], 0
    while True:
        i = d.find(b"\x02\x00\x00\x00", i)
        if i < 0 or i + 20 > len(d):
            break
        rate, ns, nb, spf = struct.unpack_from("<4I", d, i + 4)
        if spf == 507 and 1000 < rate <= 48000 and 0 < nb <= len(d) - i:
            streams.append(dict(off=i, rate=rate, nsamples=ns, data=d[i + 20:i + 16 + nb])); i += 20
        else:
            i += 1
    by_off = {s["off"]: k for k, s in enumerate(streams)}
    tw = struct.unpack_from("<7I", d, offs[2])        # trailer: 0x10000, then (stream, ratio, flags) for each click
    clicks = (by_off.get(tw[1]), by_off.get(tw[4]))   # table order: (ON-style, OFF-style); the second is the shorter one
    return dict(sig=sig, offs=offs, guid=guid, title=title, lo=lo, hi=hi, ncols=ncols,
                entries=ents, streams=streams, by_off=by_off, clicks=clicks)

def entry(ins, note, col):
    e = ins["entries"][(note - ins["lo"]) * ins["ncols"] + col]
    return ins["by_off"][e[0]], e[1] / 65536.0, e[2]


# ---------------------------------------------------------------- builder (PJIG)
def pjig_model(d):
    """Parse a PJIG file into the minimal semantic model build_pjig() needs."""
    ins = parse(d)
    assert ins["sig"] == "PJIG"
    o2 = ins["offs"][2]
    tw = struct.unpack_from("<7I", d, o2)
    clicks = [(ins["by_off"][tw[1]], tw[2], tw[3]), (ins["by_off"][tw[4]], tw[5], tw[6])]
    ents = [(ins["by_off"][a], b, c) for a, b, c in ins["entries"]]
    o0 = ins["offs"][0]
    cnt = struct.unpack_from("<I", d, o0 + 16)[0]
    meta = []
    for i in range(cnt):
        mid, off = struct.unpack_from("<2I", d, o0 + 20 + 8 * i)
        ln = struct.unpack_from("<I", d, off)[0]
        meta.append((mid, d[off + 4:off + 4 + ln]))
    return dict(guid=ins["guid"], title=ins["title"], meta=meta, lo=ins["lo"], hi=ins["hi"],
                entries=ents, click_word0=tw[0], clicks=clicks,
                streams=[dict(rate=s["rate"], nsamples=s["nsamples"], data=s["data"]) for s in ins["streams"]],
                version=struct.unpack_from("<I", d, 4)[0])


def build_pjig(m):
    meta = list(m["meta"])
    pairs, vals, base = b"", b"", 0x14 + 16 + 4 + 8 * len(meta)
    for mid, v in meta:
        pairs += struct.pack("<2I", mid, base + len(vals))
        vals += struct.pack("<I", len(v)) + v
    sec0 = bytes(m["guid"]) + struct.pack("<I", len(meta)) + pairs + vals
    sec0 += b"\0" * ((-len(sec0)) & 3)
    off0 = 0x14
    off1 = off0 + len(sec0)
    n = len(m["entries"])
    off2 = off1 + 4 + 12 * n
    first_stream = off2 + 28
    # stream offsets
    offs, pos = [], first_stream
    blobs = []
    for s in m["streams"]:
        offs.append(pos)
        b = struct.pack("<5I", 2, s["rate"], s["nsamples"], len(s["data"]) + 4, SPF) + s["data"]
        if s is not m["streams"][-1]:
            b += b"\0" * ((-len(b)) & 3)
        blobs.append(b); pos += len(b)
    out = bytearray(b"PJIG" + struct.pack("<4I", m["version"], off0, off1, off2))
    out += sec0
    out += struct.pack("<2H", m["lo"], m["hi"])
    for si, ratio, fl in m["entries"]:
        out += struct.pack("<3I", offs[si], ratio, fl)
    out += struct.pack("<I", m["click_word0"])
    for si, ratio, fl in m["clicks"]:
        out += struct.pack("<3I", offs[si], ratio, fl)
    assert len(out) == first_stream, (len(out), first_stream)
    for b in blobs:
        out += b
    out = bytearray(out)
    for i, (mid, v) in enumerate(meta):                # id 0x10000 holds the total file size
        if mid == 0x10000:
            voff = 0x14 + 16 + 4 + 8 * len(meta) + sum(4 + len(x) for _, x in meta[:i]) + 4
            out[voff:voff + 4] = struct.pack("<I", len(out))
    return bytes(out)



# ---------------------------------------------------------------- drum kits (PJID)
def _events(d, off):
    n = struct.unpack_from("<I", d, off)[0]
    return [struct.unpack_from("<I4B", d, off + 4 + 8 * i) for i in range(n)], off + 4 + 8 * n


def pjid_model(d):
    """Parse a PJID drum kit into a model for build_pjid().

    sec3 = rhythm data: header [1, meta_copy_off, pattern_ticks, metronome_off, npat, pat_off*npat],
    a copy of GUID+title, a metronome track, then npat patterns.  Pattern =
    [main_off, nsub, (ticks, sub_off)*nsub] then main events then sub events (each [n][n*8]).
    """
    ins = parse(d)
    assert ins["sig"] == "PJID"
    o = ins["offs"]
    cnt = struct.unpack_from("<I", d, o[0] + 16)[0]
    meta = []
    for i in range(cnt):
        mid, moff = struct.unpack_from("<2I", d, o[0] + 20 + 8 * i)
        ln = struct.unpack_from("<I", d, moff)[0]
        meta.append((mid, d[moff + 4:moff + 4 + ln]))
    tw = struct.unpack_from("<7I", d, o[2])
    clicks = [(ins["by_off"][tw[1]], tw[2], tw[3]), (ins["by_off"][tw[4]], tw[5], tw[6])]
    ents = [(ins["by_off"][a], b, c) for a, b, c in ins["entries"]]
    w = struct.unpack_from("<5I", d, o[3])
    pat_ticks, met_off, npat = w[2], w[3], w[4]
    pat_offs = struct.unpack_from("<%dI" % npat, d, o[3] + 20)
    metronome, _ = _events(d, met_off)
    patterns = []
    for po in pat_offs:
        main_off, nsub = struct.unpack_from("<2I", d, po)
        subs_hdr = [struct.unpack_from("<2I", d, po + 8 + 8 * i) for i in range(nsub)]
        main, _ = _events(d, main_off)
        subs = [(ticks, _events(d, so)[0]) for ticks, so in subs_hdr]
        patterns.append(dict(main=main, subs=subs))
    return dict(guid=ins["guid"], title=dict(meta).get(1, b"").decode("latin1"), meta=meta,
                lo=ins["lo"], hi=ins["hi"], entries=ents,
                click_word0=tw[0], clicks=clicks, pat_ticks=pat_ticks, metronome=metronome,
                patterns=patterns, version=struct.unpack_from("<I", d, 4)[0],
                streams=[dict(rate=s["rate"], nsamples=s["nsamples"], data=s["data"]) for s in ins["streams"]])


def _ev_bytes(evs):
    return struct.pack("<I", len(evs)) + b"".join(struct.pack("<I4B", *e) for e in evs)


def build_pjid(m):
    t = m["title"].encode("latin1")
    off0 = 0x18
    # sec3 location depends on sec0/sec1/sec2 sizes; sec0's title pointer refers into sec3
    meta = list(m["meta"])
    sec0_len = 16 + 4 + 8 * len(meta) + sum(4 + len(v) for _, v in meta)
    sec0_len += (-sec0_len) & 3
    off1 = off0 + sec0_len
    n = len(m["entries"])
    off2 = off1 + 4 + 12 * n
    off3 = off2 + 28
    # ---- sec3
    npat = len(m["patterns"])
    hdr_len = 20 + 4 * npat
    meta_off = off3 + hdr_len
    meta_copy = bytes(m["guid"]) + struct.pack("<3I", 1, 1, meta_off + 28) + struct.pack("<I", len(t)) + t
    meta_copy += b"\0" * ((-len(meta_copy)) & 3)
    met_off = meta_off + len(meta_copy)
    met = _ev_bytes(m["metronome"])
    pos = met_off + len(met)
    pat_offs, pat_blobs = [], []
    for p in m["patterns"]:
        nsub = len(p["subs"])
        hlen = 8 + 8 * nsub
        main_off = pos + hlen
        main = _ev_bytes(p["main"])
        sub_off = main_off + len(main)
        hdr = struct.pack("<2I", main_off, nsub)
        subs = b""
        for ticks, evs in p["subs"]:
            hdr += struct.pack("<2I", ticks, sub_off + len(subs))
            subs += _ev_bytes(evs)
        blob = hdr + main + subs
        pat_offs.append(pos); pat_blobs.append(blob); pos += len(blob)
    sec3 = struct.pack("<5I", 1, meta_off, m["pat_ticks"], met_off, npat) + struct.pack("<%dI" % npat, *pat_offs)
    sec3 += meta_copy + met + b"".join(pat_blobs)
    first_stream = off3 + len(sec3)
    offs, p2, blobs = [], first_stream, []
    for s in m["streams"]:
        offs.append(p2)
        b = struct.pack("<5I", 2, s["rate"], s["nsamples"], len(s["data"]) + 4, SPF) + s["data"]
        if s is not m["streams"][-1]:
            b += b"\0" * ((-len(b)) & 3)
        blobs.append(b); p2 += len(b)
    out = bytearray(b"PJID" + struct.pack("<5I", m["version"], off0, off1, off2, off3))
    pairs, vals, vbase = b"", b"", off0 + 16 + 4 + 8 * len(meta)
    for mid, v in meta:
        ptr = meta_off + 28 if mid == 1 else vbase + len(vals)     # the title pointer targets the sec3 copy
        pairs += struct.pack("<2I", mid, ptr)
        vals += struct.pack("<I", len(v)) + v
    out += bytes(m["guid"]) + struct.pack("<I", len(meta)) + pairs + vals
    out += b"\0" * (off1 - len(out))
    out += struct.pack("<2H", m["lo"], m["hi"])
    for si, ratio, fl in m["entries"]:
        out += struct.pack("<3I", offs[si], ratio, fl)
    out += struct.pack("<I", m["click_word0"])
    for si, ratio, fl in m["clicks"]:
        out += struct.pack("<3I", offs[si], ratio, fl)
    assert len(out) == off3, (len(out), off3)
    out += sec3
    assert len(out) == first_stream
    for b in blobs:
        out += b
    out = bytearray(out)
    vbase2 = off0 + 16 + 4 + 8 * len(meta)
    for i, (mid, v) in enumerate(meta):                  # id 0x10000 = total file size
        if mid == 0x10000:
            voff = vbase2 + sum(4 + len(x) for _, x in meta[:i]) + 4
            out[voff:voff + 4] = struct.pack("<I", len(out))
    return bytes(out)
