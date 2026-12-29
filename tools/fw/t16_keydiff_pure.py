"""D(i) = stored_bankX(i) XOR stored_bankY(i) where both banks hold the SAME plaintext (lanes 0/16 of D are 0 at every word: proof).
Under stored = plain XOR K, D(i) = K_X(i) XOR K_Y(i) exactly: a plaintext-free view of the key.  Structure tests on D."""
import numpy as np, collections, sys
from fwload import load_images
I = load_images(); u = lambda k: np.frombuffer(I[k][:0x10000], "<u4")
pairs = {"pjf_g 4->5": ("pjf_g_b4", "pjf_g_b5"), "pjf_d 4->5": ("pjf_d_b4", "pjf_d_b5"), "old flash 0x20000->0x30000": ("flash_b2", "flash_b3")}
Ds = {}
for nm, (a, b) in pairs.items():
    A, B = u(a), u(b); n = 16380
    D = (A[:n] ^ B[:n]).astype(np.uint64); Ds[nm] = D
    print("%-28s lanes0/16 of D all zero: %s | distinct D %d of %d | zero D words %d" % (nm, bool(((D & np.uint64(0x10001)) == 0).all()), len(set(D.tolist())), n, int((D == 0).sum())))
# are the D streams of different pairs related?
names = list(Ds)
for i in range(len(names)):
    for j in range(i + 1, len(names)):
        x = Ds[names[i]] ^ Ds[names[j]]; print("D[%s] ^ D[%s]: zero words %d of %d, popcount mean %.2f" % (names[i], names[j], int((x == 0).sum()), len(x), np.mean([bin(int(v)).count("1") for v in x[:4000]])))
D = Ds["pjf_g 4->5"]
print("\nfor D of pjf_g 4->5: for each single index-bit flip b, share of i with D(i)==D(i^2^b), and mean popcount of D(i)^D(i^2^b)")
for b in range(14):
    i = np.arange(16380); j = i ^ (1 << b); ok = j < 16380
    x = D[i[ok]] ^ D[j[ok]]
    print(" bit %2d: equal %.4f  popcount mean %.2f   share popcount<=4: %.4f" % (b, (x == 0).mean(), np.mean([bin(int(v)).count("1") for v in x[:3000]]), np.mean([bin(int(v)).count("1") <= 4 for v in x[:3000]])))
