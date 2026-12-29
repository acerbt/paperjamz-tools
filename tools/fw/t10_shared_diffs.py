"""If E_k(x) = PHI(x) op K_class with one common word permutation PHI (op = XOR or +), then the set of within-class differences
{y_i op^-1 y_j} is the same set for every class (it only depends on plaintext data).  Count cross-class overlaps of those sets and
compare with the chance level for 30 random bits."""
import numpy as np, collections, itertools
from fwload import load_images
w = np.frombuffer(load_images()["pjf_g_b3"], "<u4").astype(np.uint64); LO, HI = 5125, 16380
KB = (0, 1, 2, 3, 7, 8, 13); kappa = lambda i: sum(((i >> b) & 1) << n for n, b in enumerate(KB))
cls = collections.defaultdict(list)
for i in range(LO, HI): cls[kappa(i)].append(w[i])
M = np.uint64(0xFFFFFFFF)
sets = {"xor": {}, "sub": {}}
for k, v in cls.items():
    a = np.array(v, dtype=np.uint64); xs = []; ss = []
    for p in range(len(a)):
        xs.append(a[p] ^ a[p + 1:]); ss.append((a[p + 1:] - a[p]) & M); ss.append((a[p] - a[p + 1:]) & M)
    sets["xor"][k] = np.unique(np.concatenate(xs)); sets["sub"][k] = np.unique(np.concatenate(ss))
for mode in ("xor", "sub"):
    tot = 0; mx = 0; n = 0; sizes = []
    keys = sorted(sets[mode]); allv = collections.Counter()
    for k in keys:
        s = sets[mode][k]; sizes.append(len(s)); allv.update(s.tolist())
    # values seen in >=2 classes
    multi = sum(1 for c in allv.values() if c >= 2); top = allv.most_common(3)
    N = sum(sizes); exp = (N * N / 2) / 2**30  # rough expected number of cross-class coincidences
    print("%s: %d classes, mean set size %.0f, values seen in >=2 classes: %d (chance ~%.0f), top counts %s" % (mode, len(keys), np.mean(sizes), multi, exp, top))
