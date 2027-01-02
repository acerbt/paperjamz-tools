"""Round 12: how the factory fill's words relate across positions.  Read-only, statistics only.
 1. halves: are the low and high 16-bit halves independent?  (equal-pair counts; control: high halves shuffled against low halves)
 2. pages: split the 15-bit word index into x (bits 0-8), y (bits 9-12), z (bits 13-14); equality of whole words between pages that share x.
Usage: PJ_FW_FILE=<8 MiB backup> python t24_fill_page_structure.py"""
import glob, os
import numpy as np
F = os.environ.get("PJ_FW_FILE") or sorted(glob.glob(os.path.join(os.environ.get("PJ_FW_DIR", "/mnt/user-data/uploads"), "*101303.bin")))[0]
d = open(F, "rb").read(); w = np.frombuffer(d[0x7C0000:0x7E0000], "<u4")
lo = (w & 0xFFFF).astype(np.uint64); hi = (w >> 16).astype(np.uint64)
def pairs(a):
    _, c = np.unique(a, return_counts=True); return int((c * (c - 1) // 2).sum())
N = 32768 * 32767 // 2; pl, ph, pw = pairs(lo), pairs(hi), pairs(w)
rng = np.random.default_rng(0)
ctl = [pairs((lo << 16) | rng.permutation(hi)) for _ in range(5)]
print("1. equal pairs: low halves %d, high halves %d, whole words %d; expected for independent halves %.2f; control (shuffled) %s" % (pl, ph, pw, pl * ph / N, ctl))
print("   P(high halves equal | low halves equal) = %.3f against P(high equal) = %.5f" % (pw / pl, ph / N))
p = w.reshape(4, 16, 512)
M = np.array([[np.mean([(p[z, a] == p[z, b]).mean() for z in range(4)]) if a != b else 0 for b in range(16)] for a in range(16)])
print("2. equality between pages sharing x (percent), averaged over z:")
for a in range(16): print("   y%2d " % a + " ".join("%3d" % round(100 * M[a, b]) if a != b else "  ." for b in range(16)))
print("   equality between different z at the same y and x: %.4f (random would be 0.00002)" % np.mean([(p[a, y] == p[b, y]).mean() for a in range(4) for b in range(4) if a != b for y in range(16)]))
import collections
sizes = collections.Counter(); pr = collections.Counter(); eqg = 0
for z in range(4):
    for x in range(512):
        cls = collections.defaultdict(list)
        for y, v in enumerate(p[z, :, x]): cls[int(v)].append(y)
        multi = [c for c in cls.values() if len(c) > 1]; eqg += bool(multi)
        for c in multi:
            sizes[len(c)] += 1
            if len(c) == 2: pr[c[0] ^ c[1]] += 1
print("3. for each (x, z) the 16 words over y: groups with an equality %d of 2048; equal-class sizes %s; size-2 classes by XOR of the two y: %s" % (eqg, dict(sizes), pr.most_common(6)))
