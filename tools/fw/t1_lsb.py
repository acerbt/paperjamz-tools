"""Per-class (word index mod 8) share of 1s in bit0 / bit16, per image and per region (shared tail vs code part)."""
import numpy as np
from fwload import load_images
imgs = load_images()
SPLIT = 0x70E4 // 4
def words(b): return np.frombuffer(b[:len(b)//4*4], "<u4")
print("bit0 share of ones by class (word idx mod 8); code=[0,0x70E4) tail=[0x70E4,end-4)")
for name, b in imgs.items():
    w = words(b); n = len(w) - 1
    for lab, lo, hi in (("code", 0, SPLIT), ("tail", SPLIT, n)):
        if hi <= lo: continue
        idx = np.arange(lo, hi); seg = w[lo:hi]
        row = []
        for bit in (0, 16):
            row.append(" ".join("%.2f" % ((seg[idx % 8 == c] >> bit) & 1).mean() for c in range(8)))
        print("%-10s %s  b0: %s | b16: %s" % (name, lab, row[0], row[1]))
