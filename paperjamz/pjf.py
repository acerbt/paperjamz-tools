"""Read-only parser for the Paper Jamz Pro firmware container (.pjf, magic "PJFF").

Layout (little-endian), confirmed on the three firmware images in firmware-3.zip (drums, microphone, guitar):

    0x00  "PJFF"
    0x04  u32  format version (1)
    0x08  u32  section count N
    0x0C  u32  header length H  (the encrypted payload starts here)
    0x10  N metadata-block offsets, each followed by a separator word (index << 16 | H) except the last
    ...   N metadata blocks:  u32 field count (7), then 7 pairs (u32 tag, u32 offset); tag & 0xFFFF is the field
          number. Each field is a u32 length followed by that many bytes.
    H     payload: N sections of 0x10000 bytes each, in the order of the blocks.

Fields (number: meaning): 0 section size (0x10000); 1 constant 0x2144DF1C in every file seen; 2 bank id (3, 4 or 5);
3 device code ("A" microphone, "B" guitar, "C" drums, padded as "000A"); 4 firmware version text; 5 build time
(YYYYMMDD_HHMMSSz, UTC by assumption); 6 start offset, always (bank id - 2) * 0x10000 in the files seen.

Nothing here decrypts or checks the payload: it is high entropy and its cipher is not known. [verified: header; unknown: payload]
"""
import struct
import sys
import zlib

DEVICES = {"A": "microphone", "B": "guitar", "C": "drums"}
SECTION_SIZE = 0x10000


class PjfError(ValueError):
    pass


def parse(data):
    if data[:4] != b"PJFF":
        raise PjfError("not a PJFF firmware file")
    version, count, header_len = struct.unpack_from("<III", data, 4)
    if not 1 <= count <= 16 or header_len > len(data):
        raise PjfError("implausible header")
    offsets = [struct.unpack_from("<I", data, 0x10 + 8 * i)[0] for i in range(count)]
    sections = []
    for index, off in enumerate(offsets):
        n = struct.unpack_from("<I", data, off)[0]
        fields = {}
        for i in range(n):
            tag, vo = struct.unpack_from("<II", data, off + 4 + 8 * i)
            ln = struct.unpack_from("<I", data, vo)[0]
            fields[tag & 0xFFFF] = data[vo + 4: vo + 4 + ln]
        u32 = lambda k: int.from_bytes(fields[k], "little") if k in fields else None
        text = lambda k: fields[k].decode("ascii", "replace") if k in fields else None
        code = (text(3) or "").lstrip("0")
        sections.append({
            "index": index, "size_field": u32(0), "magic": u32(1), "bank": u32(2),
            "device_code": code, "device": DEVICES.get(code, "unknown"), "version": text(4),
            "built": text(5), "start": u32(6),
            "payload_offset": header_len + index * SECTION_SIZE})
    payload = len(data) - header_len
    return {"version": version, "sections": sections, "header_length": header_len, "payload_length": payload,
            "payload_ok": payload == count * SECTION_SIZE}


def section_crcs(data, info):
    """For each section: True if its last 4 bytes (little endian) are the standard CRC-32 of the 65532 bytes
    before them.  Verified on all three shipped firmware files (the CRC covers the stored, scrambled bytes)."""
    out = []
    for s in info["sections"]:
        sec = data[s["payload_offset"]:s["payload_offset"] + SECTION_SIZE]
        ok = len(sec) == SECTION_SIZE and (zlib.crc32(sec[:-4]) & 0xFFFFFFFF) == int.from_bytes(sec[-4:], "little")
        out.append(ok)
    return out


def describe(info):
    first = info["sections"][0]
    lines = ["PJFF v%d for %s, firmware %s, built %s, %d section(s), payload %d bytes%s" % (
        info["version"], first["device"], first["version"], first["built"], len(info["sections"]),
        info["payload_length"], "" if info["payload_ok"] else " (NOT sections x 64 KiB)")]
    for s in info["sections"]:
        lines.append("  section %d: bank %s, start 0x%X, size field 0x%X, payload at 0x%X" % (
            s["index"], s["bank"], s["start"] or 0, s["size_field"] or 0, s["payload_offset"]))
    return "\n".join(lines)


if __name__ == "__main__":
    for path in sys.argv[1:]:
        with open(path, "rb") as f:
            print(path)
            print(describe(parse(f.read())))
