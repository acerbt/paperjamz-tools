"""Treat each stored word as lane0 + 15 bits (lanes 1..15) | lane16 + 15 bits (lanes 17..31).
Between versions: do the two 15-bit halves change together? Per-half popcount of stored differences (a round that leaves one half
untouched would show tiny popcounts in the other half)."""
import numpy as np
from math import comb
from fwload import load_images
I = load_images(); u = lambda k: np.frombuffer(I[k], "<u4")
def halves(a, b):
    d = a ^ b; return (d >> 1) & 0x7FFF, (d >> 17) & 0x7FFF
pc = lambda x: np.array([bin(int(v)).count("1") for v in x])
for A, B, lim in (("pjf_g_b3", "flash_b1", 5123), ("pjf_g_b4", "flash_b2", 7225), ("pjf_g_b4", "pjf_d_b4", 7225)):
    a, b = u(A)[:lim], u(B)[:lim]; m = a != b; l, h = halves(a[m], b[m])
    print(A, B, "changed", m.sum(), "| only-low15 changed:", int(((l != 0) & (h == 0)).sum()), "only-high15:", int(((h != 0) & (l == 0)).sum()), "both:", int(((l != 0) & (h != 0)).sum()))
    pl, ph = pc(l), pc(h)
    hist = np.bincount(pl, minlength=16); exp = np.array([comb(15, k) / 2**15 for k in range(16)]) * len(pl)
    print("  low15 diff popcount  observed:", hist.tolist()); print("  binomial(15,.5) expected:", [round(x) for x in exp])
    print("  P(popcount<=3) low %.4f high %.4f (binomial %.4f); corr(popcount low, high) %.3f" % ((pl <= 3).mean(), (ph <= 3).mean(), sum(comb(15, k) for k in range(4)) / 2**15, np.corrcoef(pl, ph)[0, 1]))
    # carry/borrow test: is stored low half difference small as a number? (additive structure)
    ds = (a[m] & 0xFFFF).astype(int) - (b[m] & 0xFFFF).astype(int)
    print("  share |low16 numeric diff| < 256: %.4f (uniform %.4f)" % ((np.abs(ds) < 256).mean(), 511 / 65536))
