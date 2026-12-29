"""Which lanes move together?  Within one image and one key class, word pairs whose stored words differ in <=6 bits are plaintext
pairs whose difference did not avalanche.  Report which lanes occur in those difference masks and how often lanes co-occur."""
import numpy as np, collections, itertools
from fwload import load_images
w = np.frombuffer(load_images()["pjf_g_b3"], "<u4"); LO, HI = 5125, 16380
KB = (0, 1, 2, 3, 7, 8, 13); kap = lambda i: sum(((i >> b) & 1) << n for n, b in enumerate(KB))
cls = collections.defaultdict(list)
for i in range(LO, HI): cls[kap(i)].append(int(w[i]))
lanes = collections.Counter(); masks = collections.Counter(); co = collections.Counter(); n = 0
for v in cls.values():
    for a, b in itertools.combinations(v, 2):
        d = a ^ b
        if 0 < bin(d).count("1") <= 6:
            n += 1; masks[d] += 1; ls = [k for k in range(32) if (d >> k) & 1]
            for k in ls: lanes[k] += 1
            for p in itertools.combinations(ls, 2): co[p] += 1
print("near pairs (1..6 bits):", n)
print("lane occurrence:", sorted(lanes.items()))
V = {k for k, c in lanes.items() if c >= 10}; print("lanes with >=10 occurrences:", sorted(V))
print("share of near pairs whose mask lies inside that lane set: %.3f" % (sum(c for m, c in masks.items() if all(((m >> k) & 1) == 0 or k in V for k in range(32))) / n))
print("most common masks:", [(hex(m), c) for m, c in masks.most_common(14)])
print("most common lane pairs:", co.most_common(12))
