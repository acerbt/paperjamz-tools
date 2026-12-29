"""Hypothesis H_A: the key depends on only 7 word-index bits (0,1,2,3,7,8,13), i.e. <=128 key states, and the 'tail' is real data.
Checks: (1) all equal-word pairs share the class; (2) number of distinct words per class; (3) within-class XOR / subtraction lane skew
(an XOR- or add-keyed cipher would show the plaintext's structure in within-class differences)."""
import numpy as np, itertools, collections
from fwload import load_images
w = np.frombuffer(load_images()["pjf_g_b3"], "<u4"); LO, HI = 5125, 16380
KB = (0, 1, 2, 3, 7, 8, 13)
kappa = lambda i: sum(((i >> b) & 1) << n for n, b in enumerate(KB))
cls = collections.defaultdict(list)
for i in range(LO, HI): cls[kappa(i)].append(int(w[i]))
print("classes", len(cls), "words per class min/median/max", min(map(len, cls.values())), int(np.median([len(v) for v in cls.values()])), max(map(len, cls.values())))
eqin = sum(len(v) - len(set(v)) for v in cls.values()); alld = len(set(int(x) for x in w[LO:HI]))
print("duplicate words inside classes:", eqin, "| total duplicates in region:", (HI - LO) - alld, "(all duplicates are within a class if equal)")
x = []; s = []
for v in cls.values():
    a = np.array(v, dtype=np.uint64)
    for p in range(len(a)):
        x.append(a[p] ^ a[p + 1:]); s.append((a[p + 1:] - a[p]) & np.uint64(0xFFFFFFFF))
x = np.concatenate(x); s = np.concatenate(s)
lane = lambda z: " ".join("%.3f" % (((z >> np.uint64(k)) & np.uint64(1)).mean()) for k in range(32))
print("within-class pairs:", len(x))
print("XOR lanes:", lane(x)); print("SUB lanes:", lane(s))
# same-class pairs vs all pairs: distance in popcount
pc = lambda z: np.array([bin(int(q)).count("1") for q in z[:200000]])
print("mean popcount of within-class XOR: %.3f (random 15 after lanes 0,16 are zero)" % pc(x).mean())
# distribution of the top lanes: do large plaintext values (small magnitude) exist?  entropy of top byte per class
