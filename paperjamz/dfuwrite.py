"""Writing to a Paper Jamz Pro unit over DFU.  NOT YET RUN AGAINST REAL HARDWARE.

What the original does (traced in the Mac plug-in's ``Device::writeBlock_`` and ``USBClassDFU::dnload``, see
docs/WRITE_PATH.md): the data goes out in 4096-byte blocks as DFU_DNLOAD (request type 0x21, request 1, wValue = block
number = address >> 12, wIndex 0), each short block padded with 0xFF; after every block it reads GETSTATUS and treats
anything but status 0 as the error "DFU status is not ok!"; after the last block it sends a zero-length DNLOAD (next
block number) and reads GETSTATUS again.  There is no separate erase request.

Safety rules built into this module, because a bad write can leave a unit unbootable:

* only whole-block addresses inside the regions named in a Layout (songs, instruments), never boot, the unit's ID,
  or the three firmware banks;
* a full-flash backup file must be named, must cover the whole region, and its SHA-256 is printed first;
* the CLI needs --really-write and the exact confirmation phrase typed at the prompt;
* every block is read back and compared after the write (``verify``).

``python -m paperjamz.dfuwrite plan ...`` writes nothing and needs no device.
"""
import argparse
import hashlib
import sys
import time

from . import dfuprobe
from .dfuprobe import BLOCK, ProbeError

DNLOAD = 1
CONFIRM = "WRITE MY UNIT"


class WriteError(Exception):
    pass


class Layout:
    """Where things live on one unit.  Observed on one guitar (firmware older than 1.02) by reading its flash; other units
    and firmware versions may differ, and the original app derives these from the unit's own info block or firmware index."""

    def __init__(self, song_slots, instruments, slot_size=0x230000, name="guitar-observed"):
        self.name, self.slot_size = name, slot_size
        self.regions = {"instruments": instruments}
        for i, a in enumerate(song_slots):
            self.regions["song%d" % i] = (a, a + slot_size)

    def region_for(self, addr, size):
        for n, (a, b) in self.regions.items():
            if a <= addr and addr + size <= b:
                return n
        return None


GUITAR_OBSERVED = Layout(song_slots=[0x170000, 0x3A0000, 0x5D0000], instruments=(0x50000, 0x170000))


def plan_blocks(addr, data):
    """-> [(block_number, 4096 bytes)], the last padded with 0xFF.  `addr` must be a multiple of 4096."""
    if addr % BLOCK:
        raise WriteError("address 0x%X is not a multiple of 0x1000" % addr)
    if not data:
        raise WriteError("nothing to write")
    first = addr >> 12
    out = []
    for i in range(0, len(data), BLOCK):
        chunk = bytes(data[i:i + BLOCK])
        out.append((first + i // BLOCK, chunk + b"\xff" * (BLOCK - len(chunk))))
    if out[-1][0] > 0xFFFF:
        raise WriteError("block number does not fit in 16 bits")
    return out


def describe_plan(addr, data, layout=GUITAR_OBSERVED):
    blocks = plan_blocks(addr, data)
    region = layout.region_for(addr, len(blocks) * BLOCK)
    lines = ["write %d bytes (%d blocks) at 0x%X, blocks %d..%d, then a zero-length DNLOAD as block %d"
             % (len(data), len(blocks), addr, blocks[0][0], blocks[-1][0], blocks[-1][0] + 1),
             "data SHA-256 %s" % hashlib.sha256(data).hexdigest(),
             "region: %s" % (region or "NOT INSIDE ANY ALLOWED REGION (%s)" % ", ".join(
                 "%s 0x%X-0x%X" % (n, a, b) if n != "instruments" else "instruments 0x%X-0x%X" % (a, b)
                 for n, (a, b) in layout.regions.items()))]
    return "\n".join(lines), blocks, region


def check_backup(path, addr, size):
    """The backup must be a whole-flash dump that includes the region about to be overwritten."""
    try:
        raw = open(path, "rb").read()
    except OSError as e:
        raise WriteError("cannot read the backup: %s" % e)
    if len(raw) < addr + size:
        raise WriteError("the backup is %d bytes and ends at 0x%X, before the end of what would be written (0x%X); make a full "
                         "dump first (dfuprobe --enter-dfu --dump flash.bin)" % (len(raw), len(raw), addr + size))
    if all(b == 0xFF for b in raw[:0x8000]):
        raise WriteError("the backup's boot area is empty (all 0xFF); it does not look like a real dump")
    return hashlib.sha256(raw).hexdigest(), raw


class DfuWriter:
    """DNLOAD on top of a transport that has ``control_in`` and ``control_out_data``."""

    def __init__(self, transport, sleep=time.sleep):
        self.t, self.sleep = transport, sleep
        self.dfu = dfuprobe.Dfu(transport)

    def dnload(self, block, data):
        if len(data) > BLOCK:
            raise WriteError("attempted to send more than %d bytes in one transfer" % BLOCK)
        if not 0 <= block <= 0xFFFF:
            raise WriteError("block number %d does not fit in 16 bits" % block)
        self.t.control_out_data(DNLOAD, block, bytes(data))

    def checked_status(self, what):
        st = self.dfu.getstatus()
        if st["status"] != 0:
            raise WriteError("DFU status is not ok after %s: status %d, state %d" % (what, st["status"], st["state"]))
        if st["poll_le"] and st["poll_le"] < 5000:
            self.sleep(st["poll_le"] / 1000.0)         # a real DFU device is not ready until its poll timeout has passed
        return st

    def write(self, blocks, progress=None):
        for n, (blk, data) in enumerate(blocks):
            self.dnload(blk, data)
            self.checked_status("block %d" % blk)
            if progress:
                progress(n + 1, len(blocks))
        self.dnload(blocks[-1][0] + 1, b"")            # zero-length DNLOAD: end of transfer
        self.checked_status("the final empty transfer")

    def verify(self, blocks, progress=None):
        bad = []
        for n, (blk, data) in enumerate(blocks):
            if self.dfu.upload(blk) != data:
                bad.append(blk)
            if progress:
                progress(n + 1, len(blocks))
        return bad


class UsbWriteTransport(dfuprobe.UsbTransport):
    def control_out_data(self, request, value, data):
        self._do(lambda: self.dev.ctrl_transfer(0x21, request, value, self.index, data if data else None, self.timeout))


class FakeTransport(dfuprobe.Transport):
    """A pretend unit for tests: a flash image, GETSTATUS that always says OK, and a log of every request."""

    def __init__(self, size=0x800000, status=0, fail_block=None):
        self.flash = bytearray(b"\xff" * size)
        self.log, self.status, self.fail_block, self.state = [], status, fail_block, 5

    def control_in(self, request, value, length):
        self.log.append(("in", request, value, length))
        if request == dfuprobe.GETSTATUS:
            bad = self.status or (self.fail_block is not None and self.state == 4 and self.fail_block == self.last)
            return bytes([2 if bad else 0, 0, 0, 0, self.state, 0])
        if request == dfuprobe.UPLOAD:
            a = value << 12
            return bytes(self.flash[a:a + length])
        if request == dfuprobe.GETSTATE:
            return bytes([self.state])
        raise AssertionError(request)

    def control_out_data(self, request, value, data):
        self.log.append(("out", request, value, len(data)))
        assert request == DNLOAD
        self.last = value
        if data:
            self.flash[value << 12:(value << 12) + len(data)] = data
        self.state = 5 if not data else 4


def write_region(transport, addr, data, layout=GUITAR_OBSERVED, backup=None, sleep=time.sleep, progress=None):
    """Plan, check, write and read back.  -> list of bad blocks (empty = verified)."""
    text, blocks, region = describe_plan(addr, data, layout)
    if region is None:
        raise WriteError(text)
    if backup is None:
        raise WriteError("a full-flash backup is required (backup=...)")
    lo, hi = layout.regions[region]                   # the unit's erase size is unknown, so the backup must cover the whole region
    check_backup(backup, lo, hi - lo)
    w = DfuWriter(transport, sleep)
    w.write(blocks, progress)
    return w.verify(blocks, progress)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="paperjamz.dfuwrite", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="show what a write would do; touches no device")
    p.add_argument("file"); p.add_argument("--addr", required=True)
    p = sub.add_parser("write", help="write a file to the unit (needs a backup and typed confirmation)")
    p.add_argument("file"); p.add_argument("--addr", required=True)
    p.add_argument("--backup", required=True, help="a full-flash dump made before this write")
    p.add_argument("--really-write", action="store_true")
    a = ap.parse_args(argv)
    try:
        addr = int(a.addr, 0)
        data = open(a.file, "rb").read()
        text, blocks, region = describe_plan(addr, data)
        print(text)
        if a.cmd == "plan":
            return 0 if region else 2
        if region is None:
            raise WriteError("refusing: outside the allowed regions")
        lo, hi = GUITAR_OBSERVED.regions[region]
        digest, _ = check_backup(a.backup, lo, hi - lo)
        print("backup %s  SHA-256 %s" % (a.backup, digest))
        if not a.really_write:
            print("dry run only; add --really-write to write")
            return 0
        if input('Type "%s" to continue: ' % CONFIRM).strip() != CONFIRM:
            print("not confirmed; nothing written")
            return 1

        raise WriteError("real-device writing is deliberately not wired up yet: it must first be exercised against the fake unit "
                         "and reviewed together (see docs/WRITE_PATH.md)")
    except (WriteError, ProbeError, OSError, ValueError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
