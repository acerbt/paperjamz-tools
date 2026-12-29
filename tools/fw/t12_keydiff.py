"""Under  stored = plain XOR K[class(i)]  the XOR of two stored words at (i, i+L) equals K[a]^K[b] XOR (plain_i ^ plain_{i+L}).
If neighbouring plaintext words are often near-identical, the same key difference d = K[a]^K[b] shows up repeatedly (with small
deviations) for all position pairs having the same class pair (a,b).  For each (class a, class b) find the d with the most pairs
within Hamming distance <= R, and test whether a null (shuffled class labels) gets the same support."""
import numpy as np, collections, sys
from fwload import load_images
w = np.frombuffer(load_images()["pjf_g_b3"], "<u4").astype(np.uint64); LO, HI = 5125, 16380
KB = (0, 1, 2, 3, 7, 8, 13); kappa = lambda i: sum(((i >> b) & 1) << n for n, b in enumerate(KB))
pc = lambda a: np.array([bin(int(v)).count("1") for v in a])
def run(L, R=4):
    pairs = collections.defaultdict(list)
    for i in range(LO, HI - L): pairs[(kappa(i), kappa(i + L))].append(int(w[i] ^ w[i + L]))
    best = []
    for key, xs in pairs.items():
        xs = np.array(xs, dtype=np.uint64); b = (0, None)
        for d in xs[:40]:
            sup = int((pc(xs ^ d) <= R).sum())
            if sup > b[0]: b = (sup, int(d))
        best.append((b[0], len(xs), key, b[1]))
    return best
for L in (1, 2, 3, 4, 8):
    best = run(L); sup = np.array([b[0] for b in best]); n = np.array([b[1] for b in best])
    print("lag %d: class pairs %d, mean pairs/class-pair %.0f, support (self counts 1): median %d, max %d, share with support>=3: %.2f" % (L, len(best), n.mean(), np.median(sup), sup.max(), (sup >= 3).mean()))
