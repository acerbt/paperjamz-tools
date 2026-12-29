"""pjf bank payloads vs physical flash (offline, read-only).  Env PJ_UP overrides the uploads dir; file names are matched by suffix."""
import os, glob, zlib, struct, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from paperjamz import pjf
U = os.environ.get("PJ_UP", "/mnt/user-data/uploads")
def one(suffix): return sorted(glob.glob(os.path.join(U, "*" + suffix)))
def secs(path):
    d = open(path, "rb").read(); i = pjf.parse(d)
    return i, {s["bank"]: (s, np.frombuffer(d[s["payload_offset"]:s["payload_offset"] + 65536], "<u4")) for s in i["sections"]}
pj = {}
for p in one("pjsg.pjf"):
    i, s = secs(p); v = next(iter(s.values()))[0]["version"]; pj[v] = s
print("guitar .pjf versions:", {v: {b: (hex(x[0]["start"]), x[0]["built"]) for b, x in s.items()} for v, s in pj.items()})
fl = {os.path.basename(p)[-24:]: open(p, "rb").read() for p in one(".bin") if os.path.getsize(p) == 8 << 20}
ref = next(iter(fl.values()))
print("8 MiB backups:", len(fl), "| identical 0..0x40000 across them:", all(b[:0x40000] == ref[:0x40000] for b in fl.values()))
F = {b: np.frombuffer(ref[(b - 2) * 0x10000:(b - 1) * 0x10000], "<u4") for b in (3, 4, 5)}
print("\n(1) CRC-32 over stored bytes, last 4 bytes of each 64 KiB bank (pjf payloads and flash):")
for v, s in pj.items():
    for b, (h, w) in s.items():
        raw = w.tobytes(); print("  pjf v%s bank%d  start=%s  crc_ok=%s" % (v, b, hex(h["start"]), zlib.crc32(raw[:-4]) & 0xffffffff == struct.unpack("<I", raw[-4:])[0]))
for b in (3, 4, 5):
    raw = F[b].tobytes(); print("  flash %s  crc_ok=%s" % (hex((b - 2) * 0x10000), zlib.crc32(raw[:-4]) & 0xffffffff == struct.unpack("<I", raw[-4:])[0]))
print("\n(2) bank placement by data: share of words equal at the same offset, pjf bank (rows) vs flash slot (cols 0x10000/0x20000/0x30000)")
for v, s in pj.items():
    for b, (h, w) in s.items():
        print("  v%s b%d: " % (v, b), " ".join("%5.1f%%" % (100 * (F[k] == w).mean()) for k in (3, 4, 5)))
v1, v2 = sorted(pj)[0], sorted(pj)[-1]
print("\n(3) words unchanged between pjf v%s and v%s that the unit's flash also holds unchanged:" % (v1, v2))
for b in (4, 5):
    a, c, f = pj[v1][b][1], pj[v2][b][1], F[b]; same = a == c
    print("  bank%d: v1==v2 at %d words; flash equals them at %d (%.1f%%); distinct such stored values %d" % (b, same.sum(), (f[same] == a[same]).sum(), 100 * (f[same] == a[same]).mean(), len(set(a[same].tolist()))))
print("\n(4) tail words after the first changed word that stayed unchanged between v%s and v%s (no state carried forward):" % (v1, v2))
a, c = pj[v1][5][1][:16380], pj[v2][5][1][:16380]; d = np.nonzero(a != c)[0]; fd = int(d.min()); last = int(d.max())
print("  first changed word %d, last %d; unchanged words after the first change: %d of %d" % (fd, last, int((a[fd:] == c[fd:]).sum()), 16380 - fd))
print("\n(5) boot region 0..0x7FFF: same lane-0/16 period-8 pattern?  equal to 0x20000 slot at same offset: %d of 8192 words; to 0x10000: %d; to 0x30000: %d" % tuple(int((np.frombuffer(ref[:0x8000], "<u4") == np.frombuffer(ref[o:o + 0x8000], "<u4")).sum()) for o in (0x20000, 0x10000, 0x30000)))
print("  plain page at 0x8000:", ref[0x8000:0x8010].hex(), "+ 0x8100:", ref[0x8100:0x8104].hex(), "| crc32 of 0..0x7FFB == last4? ", zlib.crc32(ref[:0x7ffc]) & 0xffffffff == struct.unpack("<I", ref[0x7ffc:0x8000])[0])
