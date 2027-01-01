"""Round 9: the factory fill in unwritten song flash (read-only; prints statistics only, never bytes).
Usage: PJ_FW_DIR=<folder with your backups> python t20_factory_fill.py
Uses every 8 MiB *backup*.bin in the folder.  Nothing is written, and no dump content is printed."""
import collections, glob, math, os
import numpy as np

D = os.environ.get("PJ_FW_DIR", "/mnt/user-data/uploads")
TAIL = 0x7C0000                       # last 256 KiB of flash = the end of the third song slot (0x5D0000 + 0x230000 = 0x800000)


def ent(b):
    c = collections.Counter(b); n = len(b)
    return -sum(v / n * math.log2(v / n) for v in c.values())


def load():
    out = {}
    for f in sorted(glob.glob(os.path.join(D, "*backup*.bin"))):
        d = open(f, "rb").read()
        if len(d) == 0x800000: out[os.path.basename(f)[:8]] = d
    return out


def mode_count(x):
    s = np.sort(x); ch = np.flatnonzero(np.diff(s)) + 1
    return int(np.diff(np.concatenate(([0], ch, [len(s)]))).max())


def alignment_scan(bank, fill, op):
    """Best mode frequency of (bank OP fill shifted) over all 32768 word alignments, plus the median (the baseline)."""
    base = np.arange(len(bank)); r = []
    for off in range(32768):
        f = fill[(base + off) & 32767]
        r.append(mode_count(bank ^ f if op == "xor" else (bank - f).astype(np.uint32)))
    r = np.array(r); return int(r.max()), int(np.argmax(r)), int(np.median(r))


def main():
    dumps = load()
    if not dumps: raise SystemExit("no 8 MiB backup*.bin files in " + D)
    print("dumps:", len(dumps))
    tails = {k: d[TAIL:] for k, d in dumps.items()}
    ref = next(iter(tails.values()))
    print("last 256 KiB identical in every dump (guitars and drums):", all(t == ref for t in tails.values()))
    t = np.frombuffer(ref, dtype="<u4"); idx = np.arange(len(t))
    print("byte entropy per 4 KiB: %.2f to %.2f;  distinct words %d of %d" % (
        min(ent(ref[i:i + 4096]) for i in range(0, len(ref), 4096)), max(ent(ref[i:i + 4096]) for i in range(0, len(ref), 4096)), len(set(t.tolist())), len(t)))
    rng = np.random.default_rng(1); ctrl = t.copy(); rng.shuffle(ctrl)
    print("P(word equals the word with index bit b flipped), real / shuffled control:")
    print("  " + "  ".join("%d:%.4f/%.4f" % (b, float(np.mean(t == t[idx ^ (1 << b)])), float(np.mean(ctrl == ctrl[idx ^ (1 << b)]))) for b in range(16)))
    fill = t[:32768].copy()
    print("the two 128 KiB halves are equal:", bool(np.array_equal(fill, t[32768:])))

    # alignment test against a firmware bank, with a positive control (synthetic, known answer) and a shuffled control
    bank_dump = next((d for d in dumps.values() if d[0x50000:0x50004] == b"PJIG"), None)
    if bank_dump is None: return
    bank = np.frombuffer(bank_dump[0x10000:0x20000], dtype="<u4").copy()[:16384]
    r = np.random.default_rng(11); P = r.integers(0, 2**32, 16384, dtype=np.uint64).astype(np.uint32); P[-1500:] = 0
    base = np.arange(16384)
    synth = P ^ fill[(base + 777) & 32767]
    for op in ("xor", "sub"):
        print("[%s] positive control (1500 pad words, offset 777): best %d at %d, median %d" % ((op,) + alignment_scan(synth if op == "xor" else (P + fill[(base + 777) & 32767]).astype(np.uint32), fill, op)))
        print("[%s] bank 1 against the fill:                      best %d at %d, median %d" % ((op,) + alignment_scan(bank, fill, op)))
        print("[%s] bank 1 against the shuffled fill (control):    best %d at %d, median %d" % ((op,) + alignment_scan(bank, ctrl[:32768], op)))


if __name__ == "__main__": main()
