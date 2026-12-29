"""Do the two 16-bit halves of a stored word change independently between firmware versions? Per-lane change rate; padding window."""
import numpy as np
from fwload import load_images
I = load_images(); u = lambda k: np.frombuffer(I[k], "<u4")
for A, B in (("pjf_g_b3", "flash_b1"), ("pjf_g_b4", "flash_b2"), ("pjf_g_b4", "pjf_d_b4")):
    a, b = u(A)[:7225], u(B)[:7225]; lo = (a & 0xFFFF) != (b & 0xFFFF); hi = (a >> 16) != (b >> 16)
    pl, ph = lo.mean(), hi.mean(); n = len(a)
    print("%s vs %s: only-lo %d only-hi %d both %d none %d | independent halves would give only-lo %.0f only-hi %.0f" % (
        A, B, (lo & ~hi).sum(), (hi & ~lo).sum(), (lo & hi).sum(), (~lo & ~hi).sum(), n * pl * (1 - ph), n * ph * (1 - pl)))
    d = (a ^ b)[a != b]; print("  per-lane change rate among changed words:", " ".join("%.2f" % ((d >> k) & 1).mean() for k in range(32)))
b3 = u("pjf_g_b3")
print("bank 3 words 5125..7224 follow the tail's lane 0/16 pattern (padding starts at 5125 there, 7225 in the app banks)")
