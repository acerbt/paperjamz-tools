"""Non-circular support for a class-pair key difference DK(a,b): the number of DISTINCT (word in a, word in b) pairs, over all words,
that give the same XOR.  A true DK is produced by every plaintext value present in both classes; a spurious XOR value is produced by
one pair (chance of two distinct pairs agreeing is about 1e-3 per class pair).  Words are pooled over every image by offset."""
import numpy as np, collections, itertools, sys
from keytable import *
obs = observations(names=['pjf_g_b3']); obs = {i: v for i, v in obs.items() if i >= 5125}; cw = class_words(obs)
words = {c: np.array(sorted(d), dtype=np.uint64) for c, d in cw.items()}
hits = {}
for a, b in itertools.combinations(sorted(words), 2):
    x = (words[a][:, None] ^ words[b][None, :]).ravel()
    u, cnt = np.unique(x, return_counts=True)
    m = cnt.max()
    hits[(a, b)] = (int(m), int(u[cnt.argmax()]), int((cnt >= 2).sum()))
h = collections.Counter(v[0] for v in hits.values())
print("class pairs", len(hits), "| max number of distinct word pairs sharing one XOR value (histogram):", sorted(h.items()))
strong = {k: v for k, v in hits.items() if v[0] >= 3}
print("pairs with >= 3 distinct pairs on one XOR:", len(strong))
n = np.mean([len(words[a]) * len(words[b]) for a, b in hits]); print("mean word pairs per class pair %.0f -> expected pairs-of-pairs agreeing by chance per class pair %.4f, over all %.0f" % (n, n * n / 2 / 2**30, len(hits) * n * n / 2 / 2**30))
