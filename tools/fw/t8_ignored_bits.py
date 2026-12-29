"""Exact test of which word-index bits the key ignores.  For every image and every index bit b: count word pairs (i, i^2^b) that are
equal. If the key depended on bit b, equal ciphertext at (i, i^2^b) is impossible unless the plaintext differs in a way that
collides (a keyed permutation is injective, so equal ciphertext under DIFFERENT keys would need a key-induced coincidence ~2^-30).
Reports pair counts, equal counts, and the equality rate expected by chance for random 30-bit words (~1e-9)."""
import numpy as np
from fwload import load_images
I = load_images(); u = lambda k: np.frombuffer(I[k][:len(I[k]) // 4 * 4], "<u4")
names = ["pjf_g_b3", "pjf_g_b4", "pjf_d_b4", "pjf_m_b4", "flash_b1", "flash_b2", "flash_boot"]
tot = np.zeros(14, int); eq = np.zeros(14, int)
for nm in names:
    w = u(nm); n = len(w); i = np.arange(n - 1)  # skip last word (CRC)
    row = []
    for b in range(14):
        j = i ^ (1 << b); ok = (j < n - 1) & (j > i); a, c = i[ok], j[ok]
        e = int((w[a] == w[c]).sum()); tot[b] += len(a); eq[b] += e; row.append(e)
    print("%-11s equal pairs by flipped index bit 0..13:" % nm, row)
print("TOTAL pairs :", tot.tolist()); print("TOTAL equal :", eq.tolist())
print("bits with any equal pair:", [b for b in range(14) if eq[b]], " bits with none:", [b for b in range(14) if not eq[b]])
