"""A virtual Paper Jamz Pro unit, for testing everything that talks to a unit without one.

What it is: a model of the unit as the host sees it (USB DFU requests over an 8 MiB NOR flash) plus a model of what the unit
does with the flash when it starts up (which slots hold songs and instruments, which it would refuse, what an interrupted
write looks like).  It plugs in wherever the repo takes a ``dfuprobe.Transport``: ``dfuprobe.Dfu``, ``dfuwrite.write_region``
and the rest run against it unchanged.

What it is not: an emulation of the unit's processor or firmware.  Those are unknown and the firmware is obfuscated, so
nothing here executes firmware.  The model is only as faithful as what has been observed on real units; every place where it
encodes a guess says so (**[observed]** / **[inferred]** in the comments), and ``docs/EMULATION.md`` says how to grow it
by comparing it with a real unit.  A test that passes here shows our tools agree with our model of the unit, not with the unit.

It contains no WowWee data.  The images it builds are synthetic (tones, a made-up instrument, a made-up "factory fill").  A real
dump can be loaded with ``VirtualUnit.from_image`` for your own use; never commit one.
"""
import dataclasses
import struct
import zlib

from . import adpcm, dfuprobe, pji, pjs
from .dfuprobe import BLOCK, ProbeError

FLASH_SIZE = 0x800000
FILL_PERIOD = 0x20000                      # [observed] the factory fill repeats every 128 KiB of flash address
INFO_ADDR = dfuprobe.INFO_ADDR
PLACEHOLDER_TITLES = ("Interrupted Sync!", "Interrupted write")   # the original's placeholder, and ours (app/core/placeholder.js)

# DFU states
APP_IDLE, DFU_IDLE, DNLOAD_SYNC, DNBUSY, DNLOAD_IDLE, MANIFEST_SYNC, MANIFEST, WAIT_RESET, UPLOAD_IDLE, ERROR = 0, 2, 3, 4, 5, 6, 7, 8, 9, 10
DETACH, DNLOAD, UPLOAD, GETSTATUS, CLRSTATUS, GETSTATE, ABORT = 0, 1, 2, 3, 4, 5, 6
STATUS_OK, STATUS_PROG, STATUS_STALLED = 0, 3, 0x0F


@dataclasses.dataclass(frozen=True)
class Kind:
    name: str
    pid: int
    instrument_sig: bytes | None
    song_sig: bytes
    instruments: tuple          # ((address, size), ...)
    songs: tuple                # song slot start addresses
    slot_size: int
    verified: str               # what of this layout was seen on a real unit


_SONGS = (0x170000, 0x3A0000, 0x5D0000)
KINDS = {
    "guitar": Kind("guitar", 0x000B, b"PJIG", b"PJSG", ((0x50000, 0x120000),), _SONGS, 0x230000,
                   "observed in full flash dumps of two guitars"),
    "drums": Kind("drums", 0x000C, b"PJID", b"PJSD", ((0x50000, 0x60000), (0xB0000, 0x60000), (0x110000, 0x60000)), _SONGS, 0x230000,
                  "observed in a full flash dump of one drum set (three kits, the same song slots)"),
    # [inferred] from the product table in docs/DEVICE.md; 0x50000 + 3 * 0x290000 = 0x800000 fits the 8 MiB flash exactly
    "mic": Kind("microphone", 0x000A, None, b"PJSM", (), (0x50000, 0x2E0000, 0x570000), 0x290000,
                "inferred only: no microphone dump has been read"),
}


class VirtualUsbError(ProbeError):
    """What a host would see as a USB failure: the device went away, is in use, or stalled a request."""


def factory_fill(addr, n):
    """SYNTHETIC stand-in for the unwritten-flash pattern real units carry: deterministic, not 0xFF, and repeating every 128 KiB
    of flash address, like the observed one (which is not reproduced here)."""
    out = bytearray(n)
    for i in range(n):
        x = ((addr + i) % FILL_PERIOD) * 2654435761 & 0xFFFFFFFF
        out[i] = ((x >> 13) ^ (x >> 5) ^ x) & 0xFF
    return bytes(out)


def _tone(n, hz, amp, rate=9375):
    import math
    return [int(amp * math.sin(2 * math.pi * hz * i / rate)) for i in range(n)]


def synthetic_instrument(sig=b"PJIG", title="Synthetic"):
    """A small valid instrument of the right family: one note row of sounds plus the two clicks (guitar), or two kit pieces (drums)."""
    if sig == b"PJIG":
        snd = [dict(rate=9375, nsamples=n, data=adpcm.encode_frames(_tone(n, 220 * (k + 1), 8000))) for k, n in enumerate((4000, 5000, 3000))]
        snd += [dict(rate=9375, nsamples=600, data=adpcm.encode_frames(_tone(600, 1800, 9000))) for _ in range(2)]
        m = dict(guid=bytes(range(16)), title=title, meta=[(0x10000, b"\0\0\0\0"), (1, title.encode("latin1"))], lo=40, hi=40,
                 entries=[(i % 3, 65536, 0x1000) for i in range(12)], click_word0=65536, clicks=[(3, 65536, 4096), (4, 65536, 4096)],
                 streams=snd, version=65537)
        return pji.build_pjig(m)
    raise NotImplementedError("a synthetic drum kit is not built yet; load a kit file with VirtualUnit.set_instrument")


def synthetic_song(sig, title="Synthetic song", seconds=4.0):
    n = int(seconds * 18750)
    data = adpcm.encode_frames([int(6000 * __import__("math").sin(2 * 3.14159265 * 440 * i / 18750)) for i in range(n)])
    return pjs.build(pjs.make_song(sig.decode(), title, "Nobody", bytes(range(16)), [dict(rate=18750, nsamples=n, data=data)], [(0, 0, 0, 0, 0)]))


@dataclasses.dataclass
class Slot:
    index: int
    address: int
    size: int
    state: str          # song / instrument / blank / interrupted / wrong-device / corrupt / unrecognised
    title: str = ""
    detail: str = ""

    def usable(self):
        return self.state in ("song", "instrument")


@dataclasses.dataclass
class BootReport:
    kind: str
    info: dict | None
    instruments: list
    songs: list
    problems: list

    def describe(self):
        out = ["%s: info block %s" % (self.kind, "absent or blank" if not self.info or self.info["erased"] else "present (crc %s)" % ("ok" if self.info["crc_ok"] else "BAD"))]
        for s in self.instruments:
            out.append("  instrument %d @0x%X: %s %s %s" % (s.index, s.address, s.state, s.title, s.detail))
        for s in self.songs:
            out.append("  song %d @0x%X: %s %s %s" % (s.index, s.address, s.state, s.title, s.detail))
        return out + ["  PROBLEM: " + p for p in self.problems]


class VirtualUnit:
    """One virtual unit.  ``open()`` gives a transport, like WinUSB's single handle.

    Faults (all off by default), for write and recovery tests:
      fail_block      that block's status comes back as an error (a program failure)
      corrupt_block   that block is stored with one bit wrong
      busy_polls      how many times each block reports "busy" before it is done
      manifest        "idle" returns to dfuIDLE after the closing block; "stuck" stays in manifest-sync
      bad_read_block  UPLOAD of that block returns a bad status
      absent_opens    the next n open() calls fail as if the unit were between enumerations
      cut_power_after the unit loses power after programming that many blocks of the next download: the block in progress is
                      left erased (0xFF), the unit falls back to the application state and re-enumerates
    """

    def __init__(self, kind="guitar", image=None, erase_size=0x1000, **faults):
        self.kind = KINDS[kind] if isinstance(kind, str) else kind
        self.flash = bytearray(image) if image is not None else bytearray(FLASH_SIZE)
        if len(self.flash) != FLASH_SIZE:
            raise ValueError("a unit's flash is %d bytes, got %d" % (FLASH_SIZE, len(self.flash)))
        self.erase_size = erase_size
        self.state, self.status, self.gen, self.open_count = APP_IDLE, STATUS_OK, 0, 0
        self.log, self.erased, self.programmed, self.last_block, self.blocks_this_download = [], set(), set(), None, 0
        self.fail_block = self.corrupt_block = self.bad_read_block = self.cut_power_after = None
        self.busy_polls, self.manifest, self.absent_opens, self._busy = 0, "idle", 0, 0
        self.single_handle = True
        for k, v in faults.items():
            if not hasattr(self, k):
                raise TypeError("no such fault: " + k)
            setattr(self, k, v)

    # ---- construction
    @classmethod
    def factory(cls, kind="guitar", songs=(0, 1, 2), instruments=True, info=False, **faults):
        """A synthetic unit: the unwritten flash holds the synthetic fill (not 0xFF), the info block is blank unless ``info`` (as on
        the guitars that were read), and ``songs`` lists which song slots hold a synthetic song."""
        k = KINDS[kind]
        flash = bytearray(FLASH_SIZE)
        for a in range(0, FLASH_SIZE, FILL_PERIOD):
            flash[a:a + FILL_PERIOD] = factory_fill(a, FILL_PERIOD)
        flash[0x9000:0xC000] = b"\xff" * 0x3000                    # [observed] erased gaps in the low area
        flash[0xD000:0x10000] = b"\xff" * 0x3000
        flash[0x40000:0x50000] = b"\xff" * 0x10000
        u = cls(k, flash, **faults)
        if info:
            u.flash[INFO_ADDR:INFO_ADDR + BLOCK] = make_info_block(k.name)
        if instruments and k.instrument_sig == b"PJIG":
            u.set_instrument(0, synthetic_instrument())
        for i in songs:
            if i < len(k.songs):
                u.set_song(i, synthetic_song(k.song_sig, "Synthetic %d" % (i + 1)))
        return u

    @classmethod
    def from_image(cls, kind, image, **faults):
        """Start from a real flash image of your own (never commit one)."""
        return cls(kind, bytes(image), **faults)

    def image(self):
        return bytes(self.flash)

    # ---- direct content (bypasses DFU, for setting up a scenario)
    def set_song(self, slot, data):
        a = self.kind.songs[slot]
        if len(data) > self.kind.slot_size:
            raise ValueError("song is larger than a slot")
        self.flash[a:a + len(data)] = data

    def set_instrument(self, slot, data):
        a, size = self.kind.instruments[slot]
        if len(data) > size:
            raise ValueError("instrument is larger than its slot (0x%X)" % size)
        self.flash[a:a + size] = b"\xff" * size
        self.flash[a:a + len(data)] = data

    # ---- what the unit makes of its flash
    def boot(self):
        k, f = self.kind, self.flash
        info = dfuprobe.parse_info(bytes(f[INFO_ADDR:INFO_ADDR + BLOCK]))
        problems = []
        if info["tag_ok"] and not info["crc_ok"]:
            problems.append("info block has the PJPU tag but a bad CRC")
        ins = [self._classify(i, a, size, k.instrument_sig, True) for i, (a, size) in enumerate(k.instruments)]
        songs = [self._classify(i, a, k.slot_size, k.song_sig, False) for i, a in enumerate(k.songs)]
        for s in ins + songs:
            if s.state == "interrupted":
                problems.append("%s %d holds an interrupted write" % ("instrument" if s in ins else "song", s.index))
        return BootReport(k.name, info, ins, songs, problems)

    def _classify(self, index, addr, size, sig, is_instrument):
        head = bytes(self.flash[addr:addr + BLOCK])
        if head == b"\xff" * BLOCK:
            return Slot(index, addr, size, "blank")
        tag = head[:4]
        others = {x for kk in KINDS.values() for x in (kk.instrument_sig, kk.song_sig) if x} - {sig}
        if tag in others:
            return Slot(index, addr, size, "wrong-device", detail="holds %s, this unit takes %s" % (tag.decode("ascii"), sig.decode("ascii")))
        if tag != sig:
            return Slot(index, addr, size, "unrecognised")
        try:
            blob = bytes(self.flash[addr:addr + size])
            title = pji.parse(blob)["title"] if is_instrument else _song_title(pjs.parse(blob))
        except Exception as e:                                       # a torn or damaged file
            return Slot(index, addr, size, "corrupt", detail=type(e).__name__)
        if title in PLACEHOLDER_TITLES:
            return Slot(index, addr, size, "interrupted", title)
        return Slot(index, addr, size, "instrument" if is_instrument else "song", title)

    # ---- USB
    def open(self):
        if self.absent_opens:
            self.absent_opens -= 1
            raise VirtualUsbError("device not present")
        if self.open_count and self.single_handle:
            raise VirtualUsbError("The unit is in use by another program. Close the original Paper Jamz Pro program and try again.")
        return _Handle(self)

    def _program(self, block, data):
        addr = block * BLOCK
        if addr + len(data) > FLASH_SIZE:
            raise VirtualUsbError("stall")
        unit = addr // self.erase_size
        if unit not in self.erased:                                   # NOR flash: erase on first touch in a download, then AND in data
            self.flash[unit * self.erase_size:(unit + 1) * self.erase_size] = b"\xff" * self.erase_size
            self.erased.add(unit)
        if block in self.programmed:
            self.flash[addr:addr + len(data)] = data                  # a block sent twice in one download is simply rewritten
        else:
            for i, b in enumerate(data):
                self.flash[addr + i] &= b
        self.programmed.add(block)
        if self.corrupt_block == block:
            self.flash[addr + 7] ^= 1

    def _lose_power(self):
        self.state, self.status = APP_IDLE, STATUS_OK
        self.gen += 1
        self.erased.clear(); self.programmed.clear()


class _Handle(dfuprobe.Transport):
    def __init__(self, unit):
        self.u, self.gen = unit, unit.gen
        unit.open_count += 1

    def close(self):
        self.u.open_count = max(0, self.u.open_count - 1)

    def _alive(self):
        if self.gen != self.u.gen:
            raise VirtualUsbError("device went away")

    def control_in(self, request, value, length):
        self._alive()
        u = self.u
        u.log.append(("in", request, value, length))
        if request == GETSTATE:
            return bytes([u.state])
        if request == GETSTATUS:
            poll = b"\x00\x00\x00"
            if u.state in (DNLOAD_SYNC, DNBUSY):
                if u._busy > 0:
                    u._busy -= 1; u.state = DNBUSY
                    return bytes([u.status]) + (10).to_bytes(3, "big") + bytes([u.state, 0])
                if u.fail_block is not None and u.fail_block == u.last_block:
                    u.status, u.state = STATUS_PROG, ERROR
                else:
                    u.state = DNLOAD_IDLE
                poll = (1000).to_bytes(3, "big")                  # [observed] the poll timeout is big endian
            elif u.state == MANIFEST_SYNC and u.manifest == "idle":
                u.state = DFU_IDLE
            return bytes([u.status]) + poll + bytes([u.state, 0])
        if request == UPLOAD:
            if u.state not in (DFU_IDLE, UPLOAD_IDLE):
                raise VirtualUsbError("stall")
            a = value * BLOCK
            if a + length > FLASH_SIZE:
                raise VirtualUsbError("stall")
            u.state = UPLOAD_IDLE
            u.status = 5 if u.bad_read_block == value else STATUS_OK
            return bytes(u.flash[a:a + length])
        raise VirtualUsbError("stall")

    def control_out(self, request, value=0):
        self._alive()
        u = self.u
        u.log.append(("out", request, value, 0))
        if request == DETACH and u.state in (APP_IDLE, DFU_IDLE):
            was_app = u.state == APP_IDLE
            u.state = DFU_IDLE if was_app else APP_IDLE
            u.gen += 1                                               # the unit re-enumerates: every handle goes stale
            u.erased.clear(); u.programmed.clear()
        elif request == CLRSTATUS and u.state == ERROR:
            u.state, u.status = DFU_IDLE, STATUS_OK
        elif request == ABORT and u.state in (DNLOAD_SYNC, DNLOAD_IDLE, MANIFEST_SYNC, MANIFEST, UPLOAD_IDLE):
            u.state = DFU_IDLE
            u.erased.clear(); u.programmed.clear()

    def control_out_data(self, request, value, data):
        self._alive()
        u = self.u
        u.log.append(("out", request, value, len(data)))
        if request != DNLOAD:
            raise VirtualUsbError("stall")
        if len(data) > BLOCK:
            raise VirtualUsbError("stall")
        if not data:                                                 # zero-length DNLOAD: end of the transfer
            if u.state != DNLOAD_IDLE:
                raise VirtualUsbError("stall")
            u.state = MANIFEST_SYNC
            u.erased.clear(); u.programmed.clear(); u.blocks_this_download = 0
            return
        if u.state not in (DFU_IDLE, DNLOAD_IDLE):
            raise VirtualUsbError("stall")
        if u.state == DFU_IDLE:
            u.erased.clear(); u.programmed.clear(); u.blocks_this_download = 0
        if u.cut_power_after is not None and u.blocks_this_download >= u.cut_power_after:
            addr = value * BLOCK                                      # power fails during this block: erased, not yet programmed
            unit = addr // u.erase_size
            u.flash[unit * u.erase_size:(unit + 1) * u.erase_size] = b"\xff" * u.erase_size
            u.cut_power_after = None
            u._lose_power()
            raise VirtualUsbError("device went away")
        u.last_block = value
        u._busy = u.busy_polls
        if u.fail_block != value:
            u._program(value, data)
        u.blocks_this_download += 1
        u.state = DNLOAD_SYNC


def _song_title(song):
    for mid, val in song.get("meta", []):
        if mid == 1:
            return bytes(val).decode("latin1")
    return ""


def make_info_block(name="guitar", firmware="1.02"):
    """A synthetic info block: the PJPU tag, version 1, strings, and the trailing CRC-32 (layout from docs/DEVICE.md)."""
    b = bytearray(BLOCK)
    b[0:4] = dfuprobe.INFO_TAG
    struct.pack_into("<HH", b, 4, 1, 0)
    text = ("Paper Jamz Pro " + name).encode("ascii")
    b[16:16 + len(text)] = text
    fw = firmware.encode("ascii")
    b[48:48 + len(fw)] = fw
    struct.pack_into("<I", b, BLOCK - 4, zlib.crc32(bytes(b[:-4])) & 0xFFFFFFFF)
    return bytes(b)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Make a synthetic virtual unit image, or describe what a unit would make of an image.")
    ap.add_argument("--kind", default="guitar", choices=sorted(KINDS))
    ap.add_argument("--make", metavar="FILE", help="write a synthetic flash image here (never committed; it is 8 MiB)")
    ap.add_argument("--describe", metavar="FILE", help="what the virtual unit makes of this 8 MiB image")
    a = ap.parse_args(argv)
    if a.make:
        open(a.make, "xb").write(VirtualUnit.factory(a.kind).image())
        print("wrote", a.make)
    if a.describe:
        print("\n".join(VirtualUnit.from_image(a.kind, open(a.describe, "rb").read()).boot().describe()))


if __name__ == "__main__":
    main()
