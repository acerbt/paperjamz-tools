"""Round 10: unconventional readings of the stored firmware, each with a positive and a negative control.  Read-only, statistics only.
 A. audio-frame hypothesis: is the stored data laid out as 256-byte ADPCM frames (int16 predictor, step index byte <= 88)?
 B. text islands under any byte-local transform (per byte lane: XOR or add of a constant), windowed.
 C. the one unmixed bit-plane (bit 0 of each word): key taken from the constant tail, then skew and short-lag correlation,
    compared with the same statistic on code compiled for known targets if tools/fw/archref/*.bin exist (made by make_archref.sh).
Usage: PJ_FW_DIR=... python t21_weird_decodings.py"""
import glob, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(__file__)); sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import fwload
from paperjamz import adpcm
rng = np.random.default_rng(7)
I = fwload.load_images()
if "flash_boot" in I: I["flash_boot"] = I["flash_boot"][:0x8000]      # 0x8000 up is a small plain record and blank space
NAMES = [k for k in ("flash_boot", "flash_b1", "flash_b2", "flash_b3", "pjf_g_b4", "pjf_g_b5", "pjf_d_b4", "pjf_m_b4") if k in I]

def hdr_score(b, fs=256):
    a = np.frombuffer(b, np.uint8)
    return max((a[al + 2::fs] <= 88).mean() for al in range(fs) if len(a[al + 2::fs]))
print("A. frame headers (share of 256-byte frames whose step-index byte <= 88; best of 256 alignments)")
pcm = [int(9000 * np.sin(i * 0.03) + 2000 * np.sin(i * 0.31)) for i in range(60000)]
print("   positive control (real ADPCM stream): %.2f" % hdr_score(adpcm.encode_frames(pcm)))
for k in NAMES:
    b = I[k]; sh = bytes(rng.permutation(np.frombuffer(b, np.uint8)))
    print("   %-11s %.2f   shuffled control %.2f" % (k, hdr_score(b), hdr_score(sh)))

def text_best(b, win=1024):
    a = np.frombuffer(b[:len(b) // 4 * 4], np.uint8).reshape(-1, 4)
    best = (0, None)
    for w0 in range(0, len(a) - win + 1, win // 2):
        blk = a[w0:w0 + win]
        for lane in range(4):
            col = blk[:, lane].astype(np.int16)
            if len(np.unique(col)) < 8: continue             # blank or constant areas would pass as any constant
            for c in range(256):
                for op in (0, 1):
                    v = (col ^ c) if op == 0 else ((col + c) & 255)
                    f = ((v >= 0x20) & (v < 0x7F)).mean()
                    if f > best[0]: best = (f, (w0, lane, c, op))
    return best
print("B. text islands: best printable share of a 1024-byte window per byte lane over 512 byte-local transforms (random is about 0.37-0.45)")
txt = (b"The quick brown fox jumps over the lazy dog while the firmware reads the flash and writes the status. " * 40)[:4096]
planted = bytearray(rng.integers(0, 256, 16384, dtype=np.uint8).tobytes())
pa = np.frombuffer(bytes(planted), np.uint8).reshape(-1, 4).copy()
t = np.frombuffer(txt, np.uint8)[:1024]; pa[1024:2048, 2] = (t ^ 0x5A)
print("   positive control (text planted in one byte lane, XOR 0x5A): %.2f at %s" % text_best(pa.tobytes()))
for k in NAMES[:5]:
    b = I[k]; sh = bytes(rng.permutation(np.frombuffer(b, np.uint8)))
    print("   %-11s %.2f   shuffled control %.2f" % (k, text_best(b)[0], text_best(sh)[0]))

print("C. bit 0 of each 32-bit word, key removed using the constant tail (assumes the tail is all zeros; all ones would flip the value)")
def plane(b):
    w = np.frombuffer(b, "<u4"); key = (w[9000:len(w) - 1] & 1).reshape(-1, 8)[: (len(w) - 1 - 9000) // 8] if False else None
    tail = w[9000:len(w) - 1]; ph = np.arange(9000, len(w) - 1) % 8
    k = np.array([int(np.round(((tail & 1)[ph == p]).mean())) for p in range(8)], np.uint32)
    return k, w
def stats(bits):
    bits = bits.astype(np.int8); p = bits.mean(); x = 2.0 * bits - 1
    return max(p, 1 - p), [abs((x[:-l] * x[l:]).mean() - (2 * p - 1) ** 2) for l in (1, 2, 4, 8)]
for k in ("pjf_g_b4", "pjf_g_b5", "pjf_d_b4", "pjf_m_b4"):
    if k not in I: continue
    kk, w = plane(I[k]); idx = np.arange(1024, 5000)
    bits = (w[1024:5000] & 1) ^ kk[idx % 8]
    s, ac = stats(bits)
    sh = stats(rng.permutation(bits))
    print("   %-9s skew %.3f  |autocorr| lag1,2,4,8: %s   shuffled control: skew %.3f" % (k, s, " ".join("%.3f" % v for v in ac), sh[0]))
ref = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "archref", "*.bin")))
for f in ref:
    w = np.frombuffer(open(f, "rb").read()[:len(open(f, "rb").read()) // 4 * 4], "<u4")
    s, ac = stats(w & 1)
    print("   reference %-22s skew %.3f  |autocorr| lag1,2,4,8: %s" % (os.path.basename(f), s, " ".join("%.3f" % v for v in ac)))
