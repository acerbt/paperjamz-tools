"""All equal stored-word pairs (i<j) inside the padding region of guitar bank 3 (words 5125..16379, same key at every offset):
which index relations (i^j, j-i) do they have?  Exact answer to 'which address bits does the key ignore'."""
import numpy as np, collections
from fwload import load_images
w = np.frombuffer(load_images()["pjf_g_b3"], "<u4"); LO, HI = 5125, 16380
idx = collections.defaultdict(list)
for i in range(LO, HI): idx[int(w[i])].append(i)
pairs = [(a, b) for v in idx.values() if len(v) > 1 for k, a in enumerate(v) for b in v[k + 1:]]
print("words", HI - LO, "distinct", len(idx), "equal pairs", len(pairs))
x = collections.Counter(a ^ b for a, b in pairs); d = collections.Counter(b - a for a, b in pairs)
print("top i^j :", [(hex(k), n) for k, n in x.most_common(12)])
print("top j-i :", [(k, n) for k, n in d.most_common(12)])
bits = collections.Counter()
for a, b in pairs:
    bits[bin(a ^ b).count("1")] += 1
print("popcount of i^j:", sorted(bits.items()))
# in-page: do equal pairs have equal low 9 bits? (i & 511)
print("share with i&511 == j&511:", np.mean([(a & 511) == (b & 511) for a, b in pairs]).round(3))
print("share with i&1023 == j&1023:", np.mean([(a & 1023) == (b & 1023) for a, b in pairs]).round(3))
print("share with same i%8:", np.mean([(a % 8) == (b % 8) for a, b in pairs]).round(3))
# per-bit: for equal pairs, which bits of i differ?
b = np.zeros(14, int)
for a, c in pairs:
    for k in range(14): b[k] += ((a ^ c) >> k) & 1
print("count of pairs differing in index bit k:", b.tolist())
