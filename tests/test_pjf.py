import glob
import os
import struct

import pytest

from paperjamz import pjf


def build(device="C", version="1.00", banks=(4, 5)):
    """A synthetic PJFF in the confirmed layout (random-looking payload stands in for the real, encrypted one)."""
    count = len(banks)
    meta_start = 0x10 + 8 * count - 4
    block_len = 4 + 7 * 8 + 80
    header_len = meta_start + count * block_len
    out = bytearray(header_len)
    out[0:4] = b"PJFF"
    struct.pack_into("<III", out, 4, 1, count, header_len)
    for i in range(count):
        base = meta_start + i * block_len
        struct.pack_into("<I", out, 0x10 + 8 * i, base)
        if i < count - 1:
            struct.pack_into("<I", out, 0x14 + 8 * i, ((i + 1) << 16) | header_len)
        struct.pack_into("<I", out, base, 7)
        vals = {0: struct.pack("<I", 0x10000), 1: struct.pack("<I", 0x2144DF1C), 2: struct.pack("<I", banks[i]),
                3: ("000" + device).encode(), 4: version.encode(), 5: b"20110410_045136z",
                6: struct.pack("<I", (banks[i] - 2) * 0x10000)}
        vo = base + 4 + 7 * 8
        for n in range(7):
            struct.pack_into("<II", out, base + 4 + 8 * n, 0x20000 | n, vo)
            struct.pack_into("<I", out, vo, len(vals[n]))
            out[vo + 4: vo + 4 + len(vals[n])] = vals[n]
            vo += 4 + len(vals[n])
    return bytes(out) + os.urandom(0x10000 * count)


def test_synthetic_container_parses():
    info = pjf.parse(build("B", "1.02", (3, 4, 5)))
    assert info["payload_ok"] and len(info["sections"]) == 3
    s = info["sections"][2]
    assert (s["device"], s["version"], s["bank"], s["start"]) == ("guitar", "1.02", 5, 0x30000)
    assert s["built"] == "20110410_045136z" and s["magic"] == 0x2144DF1C
    assert "guitar, firmware 1.02" in pjf.describe(info)


def test_rejects_other_files():
    with pytest.raises(pjf.PjfError):
        pjf.parse(b"RIFF....")


@pytest.mark.skipif(not os.environ.get("PJ_FIRMWARE"), reason="set PJ_FIRMWARE to a folder with the .pjf files")
def test_real_firmware_files():
    files = glob.glob(os.path.join(os.environ["PJ_FIRMWARE"], "*.pjf"))
    assert files
    for path in files:
        info = pjf.parse(open(path, "rb").read())
        assert info["payload_ok"]
        for s in info["sections"]:
            assert s["start"] == (s["bank"] - 2) * 0x10000 and s["size_field"] == 0x10000 and s["device"] != "unknown"


def test_section_crcs_on_real_files():
    import glob, os, pytest
    d = os.environ.get("PJ_FIRMWARE")
    if not d:
        pytest.skip("PJ_FIRMWARE not set")
    from paperjamz import pjf
    files = glob.glob(os.path.join(d, "*.pjf"))
    assert files
    for f in files:
        data = open(f, "rb").read()
        assert all(pjf.section_crcs(data, pjf.parse(data)))
