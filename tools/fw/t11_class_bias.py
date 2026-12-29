"""Per key class (7 index bits 0,1,2,3,7,8,13), per lane: share of ones over all unique (offset, stored word) samples in the
non-padding code parts of every image.  If stored = plain XOR K[class] and plain lanes are skewed, shares split into p and 1-p
(bimodal, variance far above binomial).  Reports a z/chi-square per lane against the binomial expectation."""
import numpy as np, collections
from fwload import load_images
I = load_images(); KB = (0, 1, 2, 3, 7, 8, 13)
def kappa(i): return sum(((i >> b) & 1) << n for n, b in enumerate(KB))
samples = {}                       # (offset) -> set of words seen
code = {"pjf_g_b4": 7225, "pjf_d_b4": 7225, "flash_b2": 7225, "pjf_g_b3": 5123, "flash_b1": 5123, "pjf_m_b4": 5500, "flash_boot": 700}
for nm, lim in code.items():
    w = np.frombuffer(I[nm][:len(I[nm]) // 4 * 4], "<u4")
    for i in range(min(lim, len(w))): samples.setdefault(i, set()).add(int(w[i]))
n = np.zeros(128); ones = np.zeros((128, 32))
for i, s in samples.items():
    k = kappa(i)
    for v in s: n[k] += 1; ones[k] += [(v >> b) & 1 for b in range(32)]
print("samples", int(n.sum()), "per class min/median/max", int(n.min()), int(np.median(n)), int(n.max()))
keep = n > 0
print('classes with samples:', int(keep.sum()))
print("lane: chi-square/df of per-class shares around the lane mean (1.0 = no class structure)")
out = []
for b in range(32):
    m = ones[keep, b].sum() / n[keep].sum(); chi = (((ones[keep, b] - n[keep] * m) ** 2) / (n[keep] * m * (1 - m))).sum() / (keep.sum() - 1)
    out.append(chi)
print(" ".join("%d:%.2f" % (b, c) for b, c in enumerate(out)))
# restrict to class structure by only the low 3 bits (period 8) vs the full 7 bits: how much extra variance do bits 3,7,8,13 add?
for name, f in (("i%8 only", lambda k: k & 7), ("7 bits", lambda k: k)):
    pass
tot = collections.defaultdict(lambda: [0, np.zeros(32)])
for k in range(128): tot[k & 7][0] += n[k]; tot[k & 7][1] += ones[k]
print("chi-square/df with only i%8 as class:", " ".join("%d:%.2f" % (b, sum(((o[b] - c * (sum(t[1][b] for t in tot.values()) / sum(t[0] for t in tot.values()))) ** 2) / (c * (sum(t[1][b] for t in tot.values()) / sum(t[0] for t in tot.values())) * (1 - sum(t[1][b] for t in tot.values()) / sum(t[0] for t in tot.values()))) for c, o in tot.values()) / 7) for b in range(32)))
