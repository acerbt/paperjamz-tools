"""Drum unit whole-flash backup vs pjsd.pjf: is each firmware bank byte-identical to the package payload?  Read-only.
usage: python t19_drum_dump_vs_pjf.py BACKUP.bin pjsd.pjf   (prints no identification data)"""
import sys, os, zlib, struct
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from paperjamz import pjf
b = open(sys.argv[1], "rb").read(); d = open(sys.argv[2], "rb").read(); i = pjf.parse(d)
print("backup size", hex(len(b)))
for off in (0x10000, 0x20000, 0x30000):
    seg = b[off:off + 0x10000]; print(hex(off), "crc ok:", zlib.crc32(seg[:-4]) & 0xffffffff == struct.unpack("<I", seg[-4:])[0])
for s in i["sections"]:
    p = d[s["payload_offset"]:s["payload_offset"] + 0x10000]; a = s["start"]
    print("pjf bank", s["bank"], s["version"], s["built"], "-> flash", hex(a), "byte-identical:", b[a:a + 0x10000] == p)
blk = b[0x40000:0x50000]; nz = [k for k in range(len(blk)) if blk[k] != 0xff]
print("info block 0x40000: non-FF bytes", len(nz), "tag", blk[:4], "| contains pjf version/build strings:", all(x in blk for x in (i["sections"][0]["version"].encode(), i["sections"][0]["built"].encode())))
