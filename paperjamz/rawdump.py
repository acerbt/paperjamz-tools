"""Dump the ORIGINAL bytes of every component of a Paper Jamz file or flash image, nothing converted.

``dump`` on a .pjs or .pji splits the file into pieces that tile it exactly (header, metadata, tables, events, every
audio stream's 20-byte sub-header and its raw IMA-ADPCM frames, anything left over) and writes each piece as its own
file, in file order, plus ``manifest.json`` (offsets, lengths, SHA-256, and what each piece is).  Joining the pieces in
order gives the original file back; that is checked before anything is reported as done.

``dump --flash`` carves a whole-flash image of a unit into its regions the same way.  The block at 0xC000 holds the unit's
own identifier and is NEVER written out.
"""
import hashlib
import json
import os
import struct

from .adpcm import SPF

SONG_SIGS = (b"PJSG", b"PJSD", b"PJSM")
INST_SIGS = (b"PJIG", b"PJID")


class DumpError(Exception):
    pass


def scan_streams(d):
    """-> [(offset_of_20_byte_subheader, rate, nsamples, nbytes)] for every IMA stream header found."""
    out, i = [], 0
    while True:
        i = d.find(b"\x02\x00\x00\x00", i)
        if i < 0 or i + 20 > len(d):
            return out
        rate, ns, nb, spf = struct.unpack_from("<4I", d, i + 4)
        if spf == SPF and 1000 < rate <= 48000 and 4 < nb and i + 16 + nb <= len(d):
            out.append((i, rate, ns, nb))
            i += 16 + nb
        else:
            i += 1


def pieces(d):
    """-> [(offset, length, label, info dict)] tiling the whole file."""
    sig = bytes(d[:4])
    if sig in SONG_SIGS:
        n, names = 3, ["meta", "streams", "events"]
    elif sig in INST_SIGS:
        n = 3 if sig == b"PJIG" else 4
        names = ["section%d" % i for i in range(n)]
    else:
        raise DumpError("not a Paper Jamz song or instrument (starts with %r)" % sig)
    hlen = 8 + 4 * n
    if len(d) < hlen:
        raise DumpError("file is shorter than its own header")
    offs = struct.unpack_from("<%dI" % n, d, 8)
    cuts = sorted({o for o in offs if hlen <= o <= len(d)} | {hlen, len(d)})
    secname = {o: nm for o, nm in zip(offs, names)}
    streams = scan_streams(d)
    marks = []                                   # (start, end, label, info)
    for k, (o, rate, ns, nb) in enumerate(streams):
        marks.append((o, o + 20, "stream%d_header" % k, dict(rate=rate, nsamples=ns, nbytes=nb)))
        marks.append((o + 20, o + 16 + nb, "stream%d_adpcm" % k, dict(rate=rate, nsamples=ns, frames=(nb - 4) // 256)))
    marks.sort()
    out = [(0, hlen, "header", dict(signature=sig.decode("ascii"), section_offsets=list(offs)))]
    pos = hlen
    for s, e, lab, info in marks:
        if s < pos:
            raise DumpError("overlapping streams at 0x%X" % s)
        if s > pos:
            out.append((pos, s - pos, None, {}))
        out.append((s, e - s, lab, info))
        pos = e
    if pos < len(d):
        out.append((pos, len(d) - pos, None, {}))
    # name the unlabelled gaps after the section they start in
    named, gap = [], {}
    for o, ln, lab, info in out:
        if lab is None:
            sect = max([c for c in cuts if c <= o] or [hlen])
            base = secname.get(sect, "data")
            gap[base] = gap.get(base, 0) + 1
            lab = base if gap[base] == 1 else "%s_%d" % (base, gap[base])
        named.append((o, ln, lab, info))
    return named


def dump_file(path, outdir):
    """Write the pieces of one file. -> manifest dict."""
    d = open(path, "rb").read()
    ps = pieces(d)
    if b"".join(d[o:o + ln] for o, ln, _, _ in ps) != d:
        raise DumpError("internal check failed: pieces do not tile the file")
    base = os.path.splitext(os.path.basename(path))[0]
    folder = os.path.join(outdir, base)
    os.makedirs(folder, exist_ok=True)
    items = []
    for i, (o, ln, lab, info) in enumerate(ps):
        fn = "%02d_%s.bin" % (i, lab)
        open(os.path.join(folder, fn), "wb").write(d[o:o + ln])
        items.append(dict(file=fn, offset=o, length=ln, label=lab, sha256=hashlib.sha256(d[o:o + ln]).hexdigest(), **info))
    man = dict(source=os.path.basename(path), size=len(d), sha256=hashlib.sha256(d).hexdigest(), pieces=items,
               note="Join the pieces in order to get the original file back.")
    open(os.path.join(folder, "manifest.json"), "w").write(json.dumps(man, indent=1))
    return man


def join_back(folder):
    """Re-join a dumped folder and check it against its manifest. -> bytes."""
    man = json.load(open(os.path.join(folder, "manifest.json")))
    blob = b"".join(open(os.path.join(folder, p["file"]), "rb").read() for p in man["pieces"])
    if hashlib.sha256(blob).hexdigest() != man["sha256"]:
        raise DumpError("the pieces no longer add up to the original file")
    return blob


# ---------------------------------------------------------------- whole-flash images
ID_BLOCK = (0xC000, 0xD000)          # the unit's own identifier: never written out
FLASH_REGIONS = [("boot_tag", 0x8000, 0x9000), ("firmware_bank0", 0x10000, 0x20000), ("firmware_bank1", 0x20000, 0x30000),
                 ("firmware_bank2", 0x30000, 0x40000), ("device_info", 0x40000, 0x41000),
                 ("instruments", 0x50000, 0x170000)]
SLOT_BASES, SLOT_SIZE = (0x170000, 0x3A0000), 0x230000


def _trim(b):
    return b.rstrip(b"\xff")


def dump_flash(path, outdir):
    """Carve a flash image into raw regions. -> manifest dict. Observed layout of one guitar; see docs/DEVICE.md."""
    d = open(path, "rb").read()
    os.makedirs(outdir, exist_ok=True)
    items, notes = [], []

    def put(name, lo, hi, trim=False):
        if lo >= len(d):
            notes.append("%s: the image ends before 0x%X" % (name, lo))
            return None
        part = d[lo:min(hi, len(d))]
        if len(d) < hi:
            notes.append("%s: only the first %d of %d bytes are in the image" % (name, len(part), hi - lo))
        if trim:
            part = _trim(part)
        if not part or all(c == 0xFF for c in part):
            notes.append("%s: empty (all 0xFF)" % name)
            return None
        fn = name + ".bin"
        open(os.path.join(outdir, fn), "wb").write(part)
        items.append(dict(file=fn, offset=lo, length=len(part), sha256=hashlib.sha256(part).hexdigest()))
        return part

    for name, lo, hi in FLASH_REGIONS:
        put(name, lo, hi, trim=(name == "instruments"))
    for i, base in enumerate(SLOT_BASES):
        part = put("song_slot%d" % i, base, base + SLOT_SIZE, trim=True)
        if part is not None and part[:4] not in SONG_SIGS:
            notes.append("song_slot%d does not start with a song signature" % i)
    notes.append("0x%X-0x%X (the unit's identifier) was deliberately not written" % ID_BLOCK)
    man = dict(source=os.path.basename(path), size=len(d), sha256=hashlib.sha256(d).hexdigest(), regions=items, notes=notes)
    open(os.path.join(outdir, "manifest.json"), "w").write(json.dumps(man, indent=1))
    return man
