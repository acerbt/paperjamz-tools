"""Load every available scrambled firmware image as numpy arrays (read-only). Images are aligned so index 0 = start of image.
Usage: from fwload import load_images; imgs = load_images()  -> {name: bytes}
Looks in the folder given by PJ_FW_DIR (default /mnt/user-data/uploads) for *.pjf and the newest-numbered backups; nothing is written."""
import glob, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from paperjamz import pjf
D = os.environ.get("PJ_FW_DIR", "/mnt/user-data/uploads")
def load_images():
    imgs = {}
    for f in sorted(glob.glob(os.path.join(D, "*.pjf"))):
        b = open(f, "rb").read(); info = pjf.parse(b); tag = {"guitar": "g", "drums": "d", "microphone": "m"}[info["sections"][0]["device"]]
        for s in info["sections"]:
            imgs["pjf_%s_b%d" % (tag, s["bank"])] = b[s["payload_offset"]:s["payload_offset"] + 0x10000]
    bk = sorted(glob.glob(os.path.join(D, "*101303.bin")))
    if bk:
        b = open(bk[0], "rb").read()
        for n, a in (("flash_b1", 0x10000), ("flash_b2", 0x20000), ("flash_b3", 0x30000)): imgs[n] = b[a:a + 0x10000]
        imgs["flash_boot"] = b[0:0x9000]
    return imgs
if __name__ == "__main__":
    for k, v in load_images().items(): print(k, len(v))
