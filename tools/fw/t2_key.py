"""Treat the shared tail (word idx 7225..16382 of a bank) as a key stream K[i] (valid if its plaintext is constant fill).
Test GF(2)-affinity in the index bits and integer-additivity in index steps."""
import numpy as np, collections
from fwload import load_images
imgs = load_images(); w = np.frombuffer(imgs["pjf_d_b4"], "<u4"); LO, HI = 0x70E4//4, 16383
print("tail words", HI - LO, "distinct", len(set(w[LO:HI].tolist())))
K = w
def stat(fn, label):
    out = []
    for j in range(14):
        vals = collections.Counter()
        for i in range(LO, HI):
            i2 = i ^ (1 << j)
            if LO <= i2 < HI: vals[fn(i, i2)] += 1
        n = sum(vals.values()); top = vals.most_common(1)[0]
        out.append((j, n, top[1] / n, hex(top[0])))
    print(label); [print("  bit %2d pairs %5d top-share %.3f val %s" % o) for o in out]
stat(lambda i, i2: int(K[i]) ^ int(K[i2]), "xor delta for flipping index bit j (affine over GF(2) => share 1.0)")
stat(lambda i, i2: (int(K[i2]) - int(K[i])) & 0xFFFFFFFF if i2 > i else (int(K[i]) - int(K[i2])) & 0xFFFFFFFF, "sub delta")
