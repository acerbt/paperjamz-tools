"""Round 11: structure of the keystream oracles (the constant-plaintext areas).  Read-only, statistics only.
Oracles: (1) the 128 KiB factory fill in unwritten song flash (last 256 KiB of an 8 MiB dump, two equal copies), (2) the constant tail of a firmware bank.
Prints: per-output-bit sensitivity to each word-index bit (fill), algebraic normal form degree and monomial count per output bit
(with a random control and an arithmetic positive control), the period-8 patterns of bits 0 and 16 in fill and tail, and a successor test
(does an equal word predict an equal next word, as a sequential generator would?).   Usage: PJ_FW_FILE=<8 MiB backup> python t23_keystream_structure.py"""
import glob, os, collections
import numpy as np
F = os.environ.get("PJ_FW_FILE") or sorted(glob.glob(os.path.join(os.environ.get("PJ_FW_DIR", "/mnt/user-data/uploads"), "*101303.bin")))[0]
d = open(F, "rb").read(); assert len(d) == 0x800000
w = np.frombuffer(d[0x7C0000:0x7E0000], "<u4"); assert d[0x7C0000:0x7E0000] == d[0x7E0000:0x800000]
i = np.arange(32768); n = 15
print("1. sensitivity: % by which P(output bit flips | word-index bit b flips) differs from 50%; only entries beyond +-3 points shown")
for b in range(n):
    x = w ^ w[i ^ (1 << b)]
    dev = {k: round(100 * (((x >> k) & 1).mean() - .5)) for k in range(32)}
    print("   index bit %2d: bits always flipping/never flipping %s; mean change over other bits %+.1f" % (
        b, sorted(k for k, v in dev.items() if abs(v) >= 45), np.mean([v for k, v in dev.items() if abs(v) < 45])))
print("   equal 32-bit words on flipping bit b:", {b: round(float((w == w[i ^ (1 << b)]).mean()), 4) for b in range(n) if (w == w[i ^ (1 << b)]).mean() > 0})
def anf(bits):
    a = bits.astype(np.uint8).copy()
    for b in range(n):
        a = a.reshape(-1, 2, 1 << b); a[:, 1, :] ^= a[:, 0, :]; a = a.reshape(-1)
    return a
pc = np.array([bin(x).count("1") for x in range(1 << n)])
def degs(arr): return [(int(pc[np.nonzero(a)[0]].max()), int(np.count_nonzero(a))) for a in (anf((arr >> k) & 1) for k in range(32))]
rnd = np.random.default_rng(0).integers(0, 2**32, 1 << n, dtype=np.uint32)
mul = ((np.arange(1 << n, dtype=np.uint64) * 0x9E3779B1) & 0xFFFFFFFF).astype(np.uint32)
dw, dr, dm = degs(w), degs(rnd), degs(mul)
print("2. algebraic normal form in the 15 index bits: (degree, monomials) per output bit")
print("   fill bit 0: %s   bit 16: %s   the other 30 bits: degree %d to %d, monomials %d to %d" % (
    dw[0], dw[16], min(x[0] for k, x in enumerate(dw) if k not in (0, 16)), max(x[0] for x in dw), min(x[1] for k, x in enumerate(dw) if k not in (0, 16)), max(x[1] for x in dw)))
print("   random control: degree %d to %d, monomials %d to %d;  arithmetic control (i*C): bit 0 %s, bit 5 %s" % (
    min(x[0] for x in dr), max(x[0] for x in dr), min(x[1] for x in dr), max(x[1] for x in dr), dm[0], dm[5]))
def monos(lane):
    s = [int(round(((w[np.arange(32768) % 8 == p] >> lane) & 1).mean())) for p in range(8)]
    a = np.array(s, np.uint8)
    for bb in range(3):
        a = a.reshape(-1, 2, 1 << bb); a[:, 1, :] ^= a[:, 0, :]; a = a.reshape(-1)
    return s, " ^ ".join("1" if m == 0 else "*".join("b%d" % j for j in range(3) if m >> j & 1) for m in range(8) if a[m])
print("3. bits 0 and 16 as functions of the three low word-index bits (pattern over word index mod 8, then the polynomial over GF(2)), constant plaintext assumed 0")
for lane in (0, 16): print("   fill bit %d: %s = %s" % ((lane,) + monos(lane)))
b1 = np.frombuffer(d[0x10000:0x20000], "<u4"); t = b1[9000:-1]; ph = np.arange(9000, len(b1) - 1) % 8
for lane in (0, 16): print("   bank tail bit %d: %s" % (lane, [int(round(((t[ph == p] >> lane) & 1).mean())) for p in range(8)]))
print("4. successor test: pairs of equal words whose next word is also equal (a sequential generator gives 100 percent, a function of the address about 0)")
def succ(arr):
    order = np.argsort(arr, kind="stable"); s = arr[order]; eq = np.nonzero(s[1:] == s[:-1])[0]
    a, b = order[eq], order[eq + 1]; ok = a < len(arr) - 1; ok &= b < len(arr) - 1
    return len(a), round(float((arr[a[ok] + 1] == arr[b[ok] + 1]).mean()), 3)
print("   fill words: %s;  random control: %s" % (succ(w), succ(np.random.default_rng(1).integers(0, 2**15, 32768).astype(np.uint32))))
x = collections.Counter()
order = np.argsort(w, kind="stable"); s = w[order]; eq = np.nonzero(s[1:] == s[:-1])[0]
for a, b in zip(order[eq], order[eq + 1]): x[int(a ^ b)] += 1
print("   index XOR of equal-word pairs, top:", x.most_common(6))
