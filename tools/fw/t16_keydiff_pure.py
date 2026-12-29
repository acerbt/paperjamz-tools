"""Bank 4 vs bank 5 (same plaintext, different keys): is stored = plain XOR K[bank][class] enough?
If it were, D = bank4^bank5 would be identical across products wherever the plaintext is shared. Tests that, plus near-duplicate carry-over."""
import numpy as np, collections, itertools
from fwload import load_images
I = load_images(); u = lambda k: np.frombuffer(I[k][:0x10000], "<u4").astype(np.uint64)
n = 16380; G4, G5, D4, D5 = [u(k)[:n] for k in ("pjf_g_b4", "pjf_g_b5", "pjf_d_b4", "pjf_d_b5")]
Dg, Dd = G4 ^ G5, D4 ^ D5
print("lanes 0/16 of guitar bank4^bank5 nonzero at:", int(((Dg & np.uint64(0x10001)) != 0).sum()), "words")
print("positions guitar==drum in bank4/bank5:", int((G4 == D4).sum()), int((G5 == D5).sum()), "both:", int(((G4 == D4) & (G5 == D5)).sum()))
for lo, hi, lab in ((0, 200, "first 200"), (200, 1024, "200..1024"), (7225, n, "tail")):
    m = np.zeros(n, bool); m[lo:hi] = True; d = m & (G4 != D4)
    print(lab, "plaintext differs at", int(d.sum()), "| D_g==D_d at", int((Dg == Dd)[d].sum()))
KB = (0, 1, 2, 3, 7, 8, 13); kap = lambda i: sum(((i >> b) & 1) << k for k, b in enumerate(KB))
cls = collections.defaultdict(list)
for i in range(7225, n): cls[kap(i)].append(i)
res = collections.Counter()
for v in cls.values():
    for i, j in itertools.combinations(v, 2):
        c = bin(int(G4[i] ^ G4[j])).count("1")
        if 0 < c <= 5:
            res["near in bank4"] += 1
            res["bank5 also near" if bin(int(G5[i] ^ G5[j])).count("1") <= 5 else "bank5 far"] += 1
print(dict(res))
