"""Does tail[i] (stored words, idx 7225..16382) equal G(i) xor/add a constant for a cheap generator G?
Scores a candidate by the most common value of (y ^ G) and (y - G) over the tail; random = 1 hit, a true match = ~all."""
import numpy as np, zlib, struct, collections, random
from fwload import load_images
y = np.frombuffer(load_images()["pjf_d_b4"], "<u4"); LO, HI = 7225, 16383
M = 0xFFFFFFFF
def score(G, label):
    xs = collections.Counter(); ad = collections.Counter(); n = 0
    for i in range(LO, HI):
        g = G(i) & M; yy = int(y[i]); xs[yy ^ g] += 1; ad[(yy - g) & M] += 1; n += 1
    bx = xs.most_common(1)[0][1]; ba = ad.most_common(1)[0][1]
    if max(bx, ba) > 4: print("HIT? %-28s xor %d add %d of %d" % (label, bx, ba, n))
    return max(bx, ba)
def fmix(h):
    h ^= h >> 16; h = (h * 0x85ebca6b) & M; h ^= h >> 13; h = (h * 0xc2b2ae35) & M; h ^= h >> 16; return h
def fnv(b):
    h = 0x811c9dc5
    for c in b: h = ((h ^ c) * 0x01000193) & M
    return h
def jenkins_mix(i):
    h = 0
    for c in struct.pack("<I", i): h = (h + c) & M; h = (h + (h << 10)) & M; h ^= h >> 6
    h = (h + (h << 3)) & M; h ^= h >> 11; return (h + (h << 15)) & M
cands = {}
for shift in (0, 1, 2):
    for tag, f in (("idx", lambda i, s=shift: i << s),):
        pass
for mul in (1, 2, 4):
    cands["crc32 LE i*%d" % mul] = lambda i, m=mul: zlib.crc32(struct.pack("<I", i * m))
    cands["crc32 BE i*%d" % mul] = lambda i, m=mul: zlib.crc32(struct.pack(">I", i * m))
    cands["fnv1a i*%d" % mul] = lambda i, m=mul: fnv(struct.pack("<I", i * m))
    cands["fmix i*%d" % mul] = lambda i, m=mul: fmix(i * m)
    cands["jenkins i*%d" % mul] = lambda i, m=mul: jenkins_mix(i * m)
    cands["i*0x9E3779B9 *%d" % mul] = lambda i, m=mul: (i * m * 0x9E3779B9)
    cands["i*i *%d" % mul] = lambda i, m=mul: (i * m) * (i * m)
for name, f in cands.items(): score(f, name)
# sequence generators started from i=0, indexed by position (unknown seed => test seeds 0..65535 for the cheap ones)
def lcg_seq(a, c, seed, n):
    x = seed; out = []
    for _ in range(n): x = (a * x + c) & M; out.append(x)
    return out
best = 0
for a, c in ((1664525, 1013904223), (214013, 2531011), (69069, 1), (1103515245, 12345), (22695477, 1), (134775813, 1)):
    for seed in range(0, 1 << 16):
        s = lcg_seq(a, c, seed, 20)
        # compare differences instead of seeding a full sweep: test first 20 tail words against all offsets cheaply
    # algebraic: if y[i+1]-c' = a*(y[i]-c') for some c' then y[i+2]-y[i+1] = a*(y[i+1]-y[i])
    yy = [int(v) for v in y[LO:LO + 400]]
    ok = 0
    for i in range(len(yy) - 3):
        d0 = (yy[i + 1] - yy[i]) & M; d1 = (yy[i + 2] - yy[i + 1]) & M
        if d0 & 1 and (d1 * pow(d0, -1, 1 << 32) & M) == a: ok += 1
    print("lcg a=%d consecutive-triple matches %d" % (a, ok))
# xorshift32 variants: y[i+1] = F(y[i]) ? check determinism as functions of previous word: duplicates of predecessor values
pred = collections.defaultdict(set)
for i in range(LO, HI - 1): pred[int(y[i])].add(int(y[i + 1]))
print("distinct predecessors with >1 successor:", sum(1 for v in pred.values() if len(v) > 1), "of", len(pred))
# Mersenne Twister with small integer seeds: look for y[LO..] as a window of its output
for seed in list(range(0, 4096)) + [0x5489, 0xdeadbeef, 0x2144DF1C]:
    r = random.Random(seed); stream = [r.getrandbits(32) for _ in range(400)]
    s = set(stream)
    if int(y[LO]) in s or int(y[LO + 1]) in s: print("MT window hit seed", seed)
print("done")
