"""Candidate decoders built from the padding window: words 5125..7224 are padding in guitar bank 3 and code in the app banks.
D = f(app_word, pad_word) removes a position key IF the transform is  y = K*(x op c) + b_i  style with b_i position-only.
Then we search for a constant odd multiplier K^-1 bit by bit (lane j of D*Kinv depends only on Kinv bits <= j) and score the
plaintext-like skew of each lane. A null (shuffled words) shows what a lucky score looks like."""
import numpy as np, itertools
from fwload import load_images
I = load_images(); u = lambda k: np.frombuffer(I[k], "<u4").astype(np.uint64)
S, E = 5125, 7225; M32 = (1 << 32) - 1
pad = u("pjf_g_b3")[S:E]
sets = {"app1.02": u("pjf_g_b4")[S:E], "appOld": u("flash_b2")[S:E], "drum": u("pjf_d_b4")[S:E]}
def skew(x, j): p = ((x >> np.uint64(j)) & np.uint64(1)).mean(); return abs(p - 0.5)
def search(Ds, bits, width=48):
    """Ds: list of arrays of ints (mod 2^bits). returns best (score, Kinv)."""
    mask = np.uint64((1 << bits) - 1)
    beam = [(0.0, 1)]
    for j in range(1, bits):
        cand = []
        for sc, k in beam:
            for b in (0, 1):
                k2 = k | (b << j); s = sc
                for D in Ds: s += skew(((D * np.uint64(k2)) & mask), j)
                cand.append((s, k2))
        cand.sort(reverse=True); beam = cand[:width]
    return beam[0]
rng = np.random.default_rng(1)
def run(name, make, bits):
    Ds = [make(a, pad) for a in sets.values()]
    best = search(Ds, bits)
    null = [search([rng.integers(0, 1 << bits, len(D), dtype=np.uint64) for D in Ds], bits)[0] for _ in range(3)]
    print("%-34s best score %.3f Kinv=%#x | null scores %s" % (name, best[0], best[1], " ".join("%.3f" % n for n in null)))
M16 = np.uint64(0xFFFF)
run("32: y - pad", lambda a, p: (a - p) & np.uint64(M32), 32)
run("32: y ^ pad", lambda a, p: a ^ p, 32)
run("lo16: y - pad", lambda a, p: ((a & M16) - (p & M16)) & M16, 16)
run("hi16: y - pad", lambda a, p: (((a >> np.uint64(16)) & M16) - ((p >> np.uint64(16)) & M16)) & M16, 16)
run("lo16: y ^ pad", lambda a, p: (a ^ p) & M16, 16)
run("hi16: y ^ pad", lambda a, p: ((a ^ p) >> np.uint64(16)) & M16, 16)
