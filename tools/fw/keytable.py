"""Key-table estimation shared by t14..t18.  Model: stored[i] = plain[i] XOR K[class(i)], class = word-index bits CLASS_BITS.
Observations are (offset, stored word) pairs pooled over every image (the key depends on the offset only), skipping the plain-text
parts of the boot image (offset >= 0x8000 bytes) and the CRC word at the end of each 64 KiB section."""
import numpy as np, collections, itertools
from fwload import load_images
CLASS_BITS = (0, 1, 2, 3, 7, 8, 13)
NCLS = 1 << len(CLASS_BITS)
def kappa(i): return sum(((i >> b) & 1) << n for n, b in enumerate(CLASS_BITS))
def observations(imgs=None, names=None):
    imgs = imgs or load_images(); obs = collections.defaultdict(set)
    for nm, b in imgs.items():
        if names and nm not in names: continue
        w = np.frombuffer(b[:len(b) // 4 * 4], "<u4"); lim = len(w) - 1
        if nm == "flash_boot": lim = 0x8000 // 4
        for i in range(lim): obs[i].add(int(w[i]))
    return obs
def class_words(obs, positions=None):
    cw = collections.defaultdict(lambda: collections.defaultdict(set))   # class -> word -> positions
    for i, s in obs.items():
        if positions and i not in positions: continue
        for v in s: cw[kappa(i)][v].add(i)
    return cw
def pair_modes(cw, min_count=2):
    """For class pairs: the XOR value produced most often by pairs of REPEATED words (count>=min_count) -> (value, support)."""
    rep = {c: [(v, len(p)) for v, p in d.items() if len(p) >= min_count] for c, d in cw.items()}
    out = {}
    for a, b in itertools.combinations(sorted(rep), 2):
        cnt = collections.Counter()
        for va, na in rep[a]:
            for vb, nb in rep[b]: cnt[va ^ vb] += na * nb
        if cnt:
            v, c = cnt.most_common(1)[0]; second = cnt.most_common(2)[-1][1] if len(cnt) > 1 else 0
            out[(a, b)] = (v, c, second)
    return out
