"""Recover relative key differences between classes.  If stored = L(plain) XOR K[a] and the same plaintext word occurs at positions
of classes a and b, then stored_i XOR stored_j = L(0) XOR K[a] XOR K[b] = DK[a,b] (for L linear).  Per class pair we take the XOR value
repeated most often over all 88x88 cross pairs; random expectation is no repeats at all (7744 pairs in 2^30).
Then verify with triangle closure DK[a,b]^DK[b,c]^DK[a,c]==0, an independent check."""
import numpy as np, collections, itertools
from fwload import load_images
w = np.frombuffer(load_images()["pjf_g_b3"], "<u4").astype(np.uint64); LO, HI = 5125, 16380
KB = (0, 1, 2, 3, 7, 8, 13); kappa = lambda i: sum(((i >> b) & 1) << n for n, b in enumerate(KB))
cls = collections.defaultdict(list)
for i in range(LO, HI): cls[kappa(i)].append(w[i])
cls = {k: np.array(v, dtype=np.uint64) for k, v in cls.items()}
DK = {}; sup = {}
for a, b in itertools.combinations(sorted(cls), 2):
    x = (cls[a][:, None] ^ cls[b][None, :]).ravel()
    u, c = np.unique(x, return_counts=True); m = c.argmax()
    sup[(a, b)] = int(c[m]); DK[(a, b)] = int(u[m])
s = np.array(list(sup.values()))
print("class pairs", len(s), "| repeat count of the most frequent XOR: histogram", dict(collections.Counter(s.tolist())))
good = {k: v for k, v in sup.items() if v >= 3}
print("pairs with >=3 repeats:", len(good))
# triangle closure over pairs both supported
ok = tot = 0
def d(a, b): return DK[(a, b)] if a < b else DK[(b, a)]
for a, b, c in itertools.combinations(sorted(cls), 3):
    ps = [(a, b), (b, c), (a, c)]
    if all(sup[p] >= 3 for p in ps):
        tot += 1; ok += (d(a, b) ^ d(b, c) ^ d(a, c)) == 0
print("triangles with all three edges supported:", tot, "closing exactly:", ok)

# ---- build the key table relative to a pivot class and measure global consistency ----
def build(p):
    K = {p: 0}
    for c in cls:
        if c != p and sup[(min(p, c), max(p, c))] >= 3: K[c] = d(p, c)
    return K
best = None
for p in sorted(cls):
    K = build(p); ks = sorted(K); agree = n = 0
    for a, b in itertools.combinations(ks, 2):
        n += 1; agree += (K[a] ^ K[b]) == d(a, b)
    if best is None or agree / n > best[0]: best = (agree / n, p, len(K), K)
print("best pivot class %d: %d classes keyed, pairwise agreement with each pair's own most frequent XOR: %.3f" % (best[1], best[2], best[0]))
K = best[3]
# decoded tail words (up to one global XOR constant): x'_i = y_i ^ K[class]; how many are *exact repeats* of each other now, across ALL classes?
dec = {i: int(w[i]) ^ K[kappa(i)] for i in range(LO, HI) if kappa(i) in K}
cnt = collections.Counter(dec.values()); print("decoded words", len(dec), "distinct", len(cnt), "most common values:", [(hex(v), n) for v, n in cnt.most_common(8)])
np.save("/tmp/keytable_pivot.npy", np.array([K.get(k, -1) for k in range(128)], dtype=np.int64))
