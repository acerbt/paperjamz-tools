"""A small FLAC encoder for mono 16-bit audio (lossless), so song audio can be exported without any FLAC library.

Method: fixed predictors of order 0-4, Rice-coded residuals in 1-16 partitions, a CONSTANT subframe for silence and a
VERBATIM subframe when nothing else is smaller. Streams are tagged with a Vorbis comment (title, artist and so on).

With numpy installed the work is vectorised (under a second per song stream). Without it the same algorithm runs in
plain Python and produces the identical bytes, about 8 times slower (several minutes for all of the game's songs).
"""
import hashlib
import struct

try:
    import numpy as np
except ImportError:          # the plain-Python path is used
    np = None

BLOCK = 4096
MAX_PART_ORDER = 4
MAX_K = 14                   # Rice parameter limit for the 4-bit method; 15 is the escape code


def _crc8(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


_T16 = []
for _i in range(256):
    _c = _i << 8
    for _ in range(8):
        _c = ((_c << 1) ^ 0x8005) & 0xFFFF if _c & 0x8000 else (_c << 1) & 0xFFFF
    _T16.append(_c)


def _crc16(data):
    crc = 0
    for b in data:
        crc = ((crc << 8) & 0xFFFF) ^ _T16[(crc >> 8) ^ b]
    return crc


def _utf8_number(n):
    """FLAC's UTF-8-style coding of the frame number (as UTF-8 does, but allowing values up to 36 bits)."""
    if n < 0x80:
        return bytes([n])
    cont = 1
    for bound in (0x800, 0x10000, 0x200000, 0x4000000, 0x80000000):
        if n >= bound:
            cont += 1                                   # continuation bytes needed
    lead = (0xFF00 >> (cont + 1)) & 0xFF
    out = [lead | (n >> (6 * cont))]
    for i in range(cont - 1, -1, -1):
        out.append(0x80 | ((n >> (6 * i)) & 0x3F))
    return bytes(out)


class _Bits:
    """Bit accumulator on a Python int: put(value, nbits)."""

    def __init__(self):
        self.v = 0
        self.n = 0

    def put(self, value, nbits):
        if nbits:
            self.v = (self.v << nbits) | (value & ((1 << nbits) - 1))
            self.n += nbits

    def put_bits(self, v, n):
        self.v = (self.v << n) | v
        self.n += n

    def bytes(self):
        pad = (-self.n) % 8
        return (self.v << pad).to_bytes((self.n + pad) // 8, "big")


# ---- residual coding: both implementations return the same numbers -------------------------------------------------

def _choose_py(res, order):
    """(partition_order, [k per partition], total_bits) for a residual list."""
    n_total = len(res) + order
    u = [(r << 1) ^ (r >> 63) if r < 0 else r << 1 for r in res]
    best = None
    for po in range(MAX_PART_ORDER + 1):
        if n_total % (1 << po) or (n_total >> po) <= order:
            continue
        size = n_total >> po
        ks, bits, pos = [], 4 + 2, 0
        for p in range(1 << po):
            cnt = size - order if p == 0 else size
            part = u[pos:pos + cnt]
            pos += cnt
            s = sum(part)
            k0 = 0
            while cnt and (cnt << (k0 + 1)) <= s + cnt and k0 < MAX_K:
                k0 += 1
            bk = None
            for k in range(max(0, k0 - 1), min(MAX_K, k0 + 1) + 1):
                b = sum(x >> k for x in part) + cnt * (k + 1)
                if bk is None or b < bk[0]:
                    bk = (b, k)
            ks.append(bk[1])
            bits += 4 + bk[0]
        if best is None or bits < best[2]:
            best = (po, ks, bits)
    return best


def _write_py(bw, res, order, po, ks):
    n_total = len(res) + order
    size = n_total >> po
    pos = 0
    for p, k in enumerate(ks):
        cnt = size - order if p == 0 else size
        bw.put(k, 4)
        for r in res[pos:pos + cnt]:
            u = (r << 1) ^ (r >> 63) if r < 0 else r << 1
            q = u >> k
            bw.put_bits(1, q + 1)                       # q zeros then a one
            bw.put(u, k)
        pos += cnt


def _choose_np(res, order):
    n_total = len(res) + order
    u = np.where(res < 0, ((-res) << 1) - 1, res << 1).astype(np.int64)
    best = None
    for po in range(MAX_PART_ORDER + 1):
        if n_total % (1 << po) or (n_total >> po) <= order:
            continue
        size = n_total >> po
        bounds = [0] + [size * i - order for i in range(1, (1 << po) + 1)]
        ks, bits = [], 4 + 2
        for p in range(1 << po):
            part = u[bounds[p]:bounds[p + 1]]
            cnt = len(part)
            s = int(part.sum())
            k0 = 0
            while cnt and (cnt << (k0 + 1)) <= s + cnt and k0 < MAX_K:
                k0 += 1
            bk = None
            for k in range(max(0, k0 - 1), min(MAX_K, k0 + 1) + 1):
                b = int((part >> k).sum()) + cnt * (k + 1)
                if bk is None or b < bk[0]:
                    bk = (b, k)
            ks.append(bk[1])
            bits += 4 + bk[0]
        if best is None or bits < best[2]:
            best = (po, ks, bits)
    return best


def _write_np(bw, res, order, po, ks):
    n_total = len(res) + order
    size = n_total >> po
    u = np.where(res < 0, ((-res) << 1) - 1, res << 1).astype(np.int64)
    pos = 0
    for p, k in enumerate(ks):
        cnt = size - order if p == 0 else size
        part = u[pos:pos + cnt]
        pos += cnt
        bw.put(k, 4)
        q = part >> k
        lens = q + 1 + k
        ends = np.cumsum(lens)
        starts = ends - lens
        total = int(ends[-1]) if cnt else 0
        bits = np.zeros(total, dtype=np.uint8)
        bits[starts + q] = 1
        for m in range(k):                              # remainder bits, most significant first
            bits[starts + q + 1 + m] = (part >> (k - 1 - m)) & 1
        pad = (-total) % 8
        packed = np.packbits(bits).tobytes()
        bw.put_bits(int.from_bytes(packed, "big") >> pad, total)


def _residuals(block, order):
    """Fixed-predictor residuals of orders 0..4: {order: list/array of block[order:] residuals}."""
    if np is not None:
        x = np.asarray(block, dtype=np.int64)
        return {o: np.diff(x, o) if o else x for o in range(5)}
    out, cur = {}, list(block)
    out[0] = cur
    for o in range(1, 5):
        cur = [cur[i] - cur[i - 1] for i in range(1, len(cur))]
        out[o] = cur
    return out


def _frame(block, number):
    n = len(block)
    first = int(block[0])
    if all(v == first for v in block):
        best = ("const", 8 + 16)
    else:
        best = ("verbatim", 8 + 16 * n)
        res = _residuals(block, 4)
        choose = _choose_np if np is not None else _choose_py
        mag = {}
        for o in range(min(5, n)):
            mag[o] = int(np.abs(res[o]).sum()) if np is not None else sum(abs(v) for v in res[o])
        for o in sorted(mag, key=mag.get)[:2]:                       # the two predictors with the smallest residuals
            ch = choose(res[o], o)
            if ch is not None and 8 + 16 * o + 2 + ch[2] < best[1]:
                best = ("fixed", 8 + 16 * o + 2 + ch[2], o, ch)
    # --- header
    hdr = bytearray([0xFF, 0xF8])
    if n == BLOCK:
        bs_code, extra = 12, b""
    elif n <= 256:
        bs_code, extra = 6, bytes([n - 1])
    else:
        bs_code, extra = 7, struct.pack(">H", n - 1)
    hdr.append((bs_code << 4) | 0)                  # sample rate: taken from STREAMINFO
    hdr.append((0 << 4) | (4 << 1))                 # mono, 16 bits
    hdr += _utf8_number(number) + extra
    hdr.append(_crc8(hdr))
    bw = _Bits()
    if best[0] == "const":
        bw.put(0, 8)
        bw.put(first, 16)
    elif best[0] == "verbatim":
        bw.put(1 << 1, 8)
        for v in block:
            bw.put(int(v), 16)
    else:
        _, _, o, (po, ks, _) = best
        bw.put((8 + o) << 1, 8)
        for v in block[:o]:
            bw.put(int(v), 16)
        bw.put(0, 2)                                # Rice, 4-bit parameters
        bw.put(po, 4)
        (_write_np if np is not None else _write_py)(bw, res[o], o, po, ks)
    body = bytes(hdr) + bw.bytes()
    return body + struct.pack(">H", _crc16(body))


def _vorbis_comment(tags):
    vendor = b"paperjamz-tools"
    items = []
    for k, v in (tags or {}).items():
        if v:
            items.append(("%s=%s" % (k.upper(), v)).encode("utf-8"))
    out = struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(items))
    for it in items:
        out += struct.pack("<I", len(it)) + it
    return out


def encode(samples, rate, tags=None):
    """Mono 16-bit samples (ints) at `rate` Hz -> a complete .flac file as bytes."""
    n = len(samples)
    if np is not None:
        arr = np.clip(np.asarray(samples, dtype=np.int64), -32768, 32767)
        pcm = arr.astype("<i2").tobytes()
    else:
        arr = [max(-32768, min(32767, int(v))) for v in samples]
        pcm = struct.pack("<%dh" % n, *arr)
    md5 = hashlib.md5(pcm).digest()
    info = struct.pack(">HHII", BLOCK, BLOCK if n >= BLOCK else max(n, 16), 0, 0)[:10]
    packed = (int(rate) << 44) | (0 << 41) | (15 << 36) | n                    # rate:20, channels-1:3, bps-1:5, samples:36
    streaminfo = info + packed.to_bytes(8, "big") + md5
    comment = _vorbis_comment(tags)
    out = bytearray(b"fLaC")
    out += bytes([0x00]) + len(streaminfo).to_bytes(3, "big") + streaminfo
    out += bytes([0x84]) + len(comment).to_bytes(3, "big") + comment           # last metadata block: VORBIS_COMMENT
    for i, pos in enumerate(range(0, n, BLOCK)):
        out += _frame(arr[pos:pos + BLOCK], i)
    return bytes(out)


def write_flac(path, samples, rate, tags=None):
    with open(path, "wb") as f:
        f.write(encode(samples, rate, tags))
