"""IMA ADPCM frame codec used by Paper Jamz Pro .pjs / .pji audio (reverse-engineered).

A stream is a sequence of 256-byte frames:  int16 LE predictor (also the frame's first
output sample), uint8 step index, 253 data bytes = 506 nibbles (low nibble first).
Each frame therefore carries 507 samples and is fully self-contained (seekable).
The final frame is short; its length is a fixed function of the sample count
(see stream_bytes_for).
"""
import struct

STEP = [7,8,9,10,11,12,13,14,16,17,19,21,23,25,28,31,34,37,41,45,50,55,60,66,73,80,88,97,107,118,130,143,157,173,190,209,230,253,279,307,337,371,408,449,494,544,598,658,724,796,876,963,1060,1166,1282,1411,1552,1707,1878,2066,2272,2499,2749,3024,3327,3660,4026,4428,4871,5358,5894,6484,7132,7845,8630,9493,10442,11487,12635,13899,15289,16818,18500,20350,22385,24623,27086,29794,32767]
IDX = [-1,-1,-1,-1,2,4,6,8,-1,-1,-1,-1,2,4,6,8]
FRAME, HDR, SPF = 256, 3, 507


def decode_frames(data, nsamples):
    pcm = []
    for off in range(0, len(data), FRAME):
        fr = data[off:off + FRAME]
        if len(fr) < HDR:
            break
        pred = struct.unpack_from("<h", fr, 0)[0]
        si = min(fr[2], 88)
        pcm.append(pred)
        for b in fr[HDR:]:
            for code in (b & 15, b >> 4):
                step = STEP[si]
                diff = step >> 3
                if code & 1: diff += step >> 2
                if code & 2: diff += step >> 1
                if code & 4: diff += step
                if code & 8: diff = -diff
                pred = max(-32768, min(32767, pred + diff))
                pcm.append(pred)
                si = max(0, min(88, si + IDX[code]))
    return pcm[:nsamples]


def stream_bytes_for(nsamples):
    full, r = divmod(nsamples, SPF)
    n = full * FRAME
    if r:
        n += HDR + (r - 1 + 1) // 2  # (r-1) nibbles -> bytes
    return n


def encode_frames(pcm, si0=0):
    """Encode int16 samples -> frame stream.  First sample of every frame is stored raw."""
    out = bytearray()
    si = si0
    for fs in range(0, len(pcm), SPF):
        blk = pcm[fs:fs + SPF]
        pred = blk[0]
        out += struct.pack("<hB", pred, si)
        codes = []
        for s in blk[1:]:
            step = STEP[si]
            diff = s - pred
            code = 0
            if diff < 0:
                code = 8; diff = -diff
            vp = step >> 3
            if diff >= step:
                code |= 4; diff -= step; vp += step
            st = step >> 1
            if diff >= st:
                code |= 2; diff -= st; vp += st
            st >>= 1
            if diff >= st:
                code |= 1; vp += st
            pred = max(-32768, min(32767, pred - vp if code & 8 else pred + vp))
            si = max(0, min(88, si + IDX[code]))
            codes.append(code)
        if len(codes) & 1:
            codes.append(0)
        for i in range(0, len(codes), 2):
            out.append(codes[i] | (codes[i + 1] << 4))
        # a full frame always has 506 nibbles -> 253 bytes
    return bytes(out)
