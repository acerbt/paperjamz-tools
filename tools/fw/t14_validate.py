import numpy as np, collections, itertools, json, sys
from keytable import *
imgs = load_images()
# fit set: ONLY guitar bank 3 words >= 5125 (as before); validation set: every other image/position
fit_pos = set(range(5125, 16380))
obs_fit = observations(imgs, names=["pjf_g_b3"]); obs_fit = {i: s for i, s in obs_fit.items() if i in fit_pos}
cw = class_words(obs_fit)
modes = pair_modes(cw)
print("class pairs with a repeated-word XOR:", len(modes))
# global solution: maximum spanning forest over strong edges (support >= 3, strictly above the runner-up), K by traversal
import heapq
edges = {k: v for k, v in modes.items() if v[1] >= 3 and v[1] > v[2]}
adj = collections.defaultdict(list)
for (a_, b_), (v, c, s_) in edges.items(): adj[a_].append((c, b_, v)); adj[b_].append((c, a_, v))
def grow(root):
    K_ = {root: 0}; h = [(-c, root, nb, v) for c, nb, v in adj[root]]; heapq.heapify(h)
    while h:
        nc, a_, b_, v = heapq.heappop(h)
        if b_ in K_: continue
        K_[b_] = K_[a_] ^ v
        for c, nb, v2 in adj[b_]:
            if nb not in K_: heapq.heappush(h, (-c, b_, nb, v2))
    return K_
best = max((grow(r) for r in sorted(adj)), key=len); pivot = min(best)
K = grow(pivot) if len(grow(pivot)) == len(best) else best
print("classes with strong edges:", len(adj), " keyed by the spanning forest:", len(K), "missing:", sorted(set(range(NCLS)) - set(K)))
# validation 1: edge agreement per class (strong edges only)
agree = collections.Counter(); tot = collections.Counter()
for (a, b), (v, c, s) in modes.items():
    if a in K and b in K and c >= 3 and c > s:
        ok = (K[a] ^ K[b]) == v; tot[a] += 1; tot[b] += 1; agree[a] += ok; agree[b] += ok
print("per-class agreement with its strong pair edges: min %.2f median %.2f" % (min(agree[c] / tot[c] for c in K if tot[c]), np.median([agree[c] / tot[c] for c in K if tot[c]])))
P = None
# decoded pad word under this K: most common decoded word on the fit set
dec = collections.Counter()
for c, d_ in cw.items():
    if c in K:
        for v, p in d_.items(): dec[v ^ K[c]] += len(p)
P, nP = dec.most_common(1)[0]; print("decoded pad word %#010x seen %d times (fit set)" % (P, nP))
# validation 2: all other observations. A word is 'pad-like' if its lane0/16 match the pad class pattern; for those, is decoded == P?
rep = {}
obs_all = observations(imgs)
chk = collections.Counter(); where = collections.Counter()
for i, s in obs_all.items():
    if i in fit_pos: continue
    c = kappa(i)
    if c not in K: continue
    for v in s:
        x = v ^ K[c]
        # pad-like lanes: bit0 and bit16 of the decoded word equal those of P
        if ((x ^ P) & 0x10001) == 0:
            chk["lane0/16 match"] += 1
            if x == P: chk["exact pad word"] += 1; where[i // 1024] += 1
print("outside the fit set: words whose lanes 0/16 agree with pad:", chk["lane0/16 match"], " of which decode EXACTLY to the pad word:", chk["exact pad word"], "(by chance ~", round(chk["lane0/16 match"] / 2**30, 6), ")")
print("exact pad hits by 1024-word page (positions outside the fit set):", sorted(where.items()))
json.dump({"pivot": pivot, "keys_relative_to_pivot": {str(c): K[c] for c in sorted(K)}, "pad_decoded": P, "class_bits": list(CLASS_BITS)}, open("/tmp/keytable_v1.json", "w"))
