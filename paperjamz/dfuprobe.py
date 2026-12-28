"""Read-only probe for Paper Jamz Pro devices (USB DFU 1.1).

Everything here is copied from what the original 1.8 application does (see docs/DEVICE.md):

* vendor 0x1A88, product 0x000A microphone / 0x000B guitar / 0x000C drums;
* class requests with wIndex 0: GETSTATE (0xA1/5, 1 byte), GETSTATUS (0xA1/3, 6 bytes),
  UPLOAD (0xA1/2, wValue = block number, 4096 bytes), DETACH (0x21/0), CLRSTATUS (0x21/4), ABORT (0x21/6);
* block number = address >> 12;
* mode changes poll the state every 100 ms for up to 5 s and re-find the device each time, because it re-enumerates.

There is deliberately NO download (DFU_DNLOAD, 0x21/1) code in this module, and the transfer layer refuses
to send it.  Nothing here has been run against real hardware yet; the first run is the experiment.

Stages (each needs the one before it):

    python -m paperjamz.dfuprobe                      passive: descriptors, state and status.  No mode change.
    python -m paperjamz.dfuprobe --enter-dfu --info   switches the unit into DFU mode (what the app does for every
                                                      sync), reads the info block at 0x40000, switches back.
    python -m paperjamz.dfuprobe --enter-dfu --read 0x40000 0x1000 --out info.bin
    python -m paperjamz.dfuprobe --enter-dfu --dump flash.bin

Needs `pip install pyusb libusb-package`.  Close the original application first.
"""
import argparse
import hashlib
import re
import sys
import time
import zlib

VID = 0x1A88
PIDS = {0x000A: "microphone", 0x000B: "guitar", 0x000C: "drums"}
BLOCK = 0x1000
INFO_ADDR = 0x40000
INFO_TAG = b"PJPU"

DETACH, DNLOAD, UPLOAD, GETSTATUS, CLRSTATUS, GETSTATE, ABORT = 0, 1, 2, 3, 4, 5, 6
STATE_NAMES = {0: "appIDLE", 1: "appDETACH", 2: "dfuIDLE", 3: "dfuDNLOAD-SYNC", 4: "dfuDNBUSY",
               5: "dfuDNLOAD-IDLE", 6: "dfuMANIFEST-SYNC", 7: "dfuMANIFEST", 8: "dfuMANIFEST-WAIT-RESET",
               9: "dfuUPLOAD-IDLE", 10: "dfuERROR"}
# requests this module will send with no data stage (host to device).  DNLOAD is not in the list.
_SAFE_OUT = (DETACH, CLRSTATUS, ABORT)


class ProbeError(Exception):
    pass


# ---------------------------------------------------------------- transport


class Transport:
    """Minimal control-transfer interface; tests supply a fake one."""

    def control_in(self, request, value, length):  # pragma: no cover - interface
        raise NotImplementedError

    def control_out(self, request, value=0):  # pragma: no cover - interface
        raise NotImplementedError

    def close(self):
        """Release the device.  WinUSB lets only one handle use an interface, so every opener must close."""


class Dfu:
    """The few DFU requests the app uses, with no way to write."""

    def __init__(self, transport):
        self.t = transport

    def close(self):
        try:
            self.t.close()
        except Exception:
            pass

    def getstate(self):
        data = self.t.control_in(GETSTATE, 0, 1)
        if len(data) != 1:
            raise ProbeError("GETSTATE returned %d bytes" % len(data))
        return data[0]

    def getstatus(self):
        d = bytes(self.t.control_in(GETSTATUS, 0, 6))
        if len(d) != 6:
            raise ProbeError("GETSTATUS returned %d bytes" % len(d))
        # The DFU spec says the 3-byte poll timeout is little endian; the original app assembles it big endian.
        # Both are kept so the first real reply settles which one the device means.
        return {"status": d[0], "poll_le": int.from_bytes(d[1:4], "little"),
                "poll_be": int.from_bytes(d[1:4], "big"), "state": d[4], "string": d[5], "raw": d}

    def upload(self, block):
        if not 0 <= block <= 0xFFFF:
            raise ProbeError("block number %d does not fit in 16 bits" % block)
        data = bytes(self.t.control_in(UPLOAD, block, BLOCK))
        if len(data) != BLOCK:
            raise ProbeError("UPLOAD of block %d returned %d bytes, expected %d" % (block, len(data), BLOCK))
        return data

    def out(self, request):
        if request not in _SAFE_OUT:
            raise ProbeError("refusing to send DFU request %d (only detach, clrstatus, abort are allowed)" % request)
        self.t.control_out(request, 0)

    def detach(self):
        self.out(DETACH)

    def clrstatus(self):
        self.out(CLRSTATUS)

    def abort(self):
        self.out(ABORT)


# ---------------------------------------------------------------- state machine (from Device::changeMode_)


def change_mode(open_device, target, timeout_ms=5000, step_ms=100, log=None, sleep=time.sleep):
    """Drive the unit to appIDLE (target 0) or dfuIDLE (target 2) the way the original app does.

    `open_device()` must return a fresh Transport for the unit (it is called again after every reset).
    Returns the Dfu object once the target state is reached."""
    if target not in (0, 2):
        raise ProbeError("target must be 0 (appIDLE) or 2 (dfuIDLE)")
    log = log or (lambda s: None)
    dfu = None
    waited = 0
    while waited < timeout_ms:
        try:
            if dfu is None:
                dfu = Dfu(open_device())
            state = dfu.getstate()
            log("state %d (%s)" % (state, STATE_NAMES.get(state, "?")))
            if state == 0:
                if target == 0:
                    return dfu
                log("appIDLE: sending DFU_DETACH")
                dfu.detach()
            elif state == 2:
                if target == 2:
                    return dfu
                log("dfuIDLE: sending DFU_DETACH to go back to normal mode")
                dfu.detach()
            elif state == 10:
                log("dfuERROR: sending DFU_CLRSTATUS")
                dfu.clrstatus()
            elif state in (3, 5, 6, 7, 9):
                log("state %d: sending DFU_ABORT" % state)
                dfu.abort()
            # states 1, 4 and 8 mean "wait"
        except (ProbeError, OSError) as e:
            # after DETACH the device resets itself, so the next transfer is expected to fail
            log("device not answering (%s); looking for it again" % e)
            if dfu is not None:
                dfu.close()
            dfu = None
        sleep(step_ms / 1000.0)
        waited += step_ms
    raise ProbeError("Timeout waiting for device to get to %s." % ("dfuIDLE" if target == 2 else "appIDLE"))


# ---------------------------------------------------------------- reading


def read_blocks(dfu, first_block, count, progress=None):
    """Yield (block_number, bytes) for `count` 4 KiB blocks.  Raises ProbeError on any non-zero DFU status."""
    for i in range(count):
        b = first_block + i
        data = dfu.upload(b)
        st = dfu.getstatus()
        if st["status"] != 0:
            raise ProbeError("DFU status is not ok! (block %d, status %d)" % (b, st["status"]))
        if progress:
            progress(b, i + 1, count)
        yield b, data


def read_bytes(dfu, addr, size, progress=None):
    """Read `size` bytes at device address `addr` (block aligned reads underneath)."""
    if size <= 0:
        return b""
    first = addr >> 12
    last = (addr + size - 1) >> 12
    out = bytearray()
    for _, data in read_blocks(dfu, first, last - first + 1, progress):
        out += data
    skip = addr - (first << 12)
    return bytes(out[skip:skip + size])


# ---------------------------------------------------------------- info block


def crc_ok(block):
    """True if the last 4 bytes (little endian) equal the standard CRC-32 of everything before them.
    The app does exactly this check (blockValid_); that it is the *standard* polynomial is still unconfirmed."""
    if len(block) < 8:
        return False
    return (zlib.crc32(block[:-4]) & 0xFFFFFFFF) == int.from_bytes(block[-4:], "little")


def parse_info(block):
    """Describe the 0x1000-byte info block at 0x40000.  Only the tag and the two u16 fields are known."""
    strings = [m.group().decode("ascii") for m in re.finditer(rb"[\x20-\x7e]{3,}", block[:-4])]
    return {
        "tag": block[:4],
        "tag_ok": block[:4] == INFO_TAG,
        "u16_a": int.from_bytes(block[4:6], "little"),
        "u16_b": int.from_bytes(block[6:8], "little"),
        "crc_ok": crc_ok(block),
        "crc_stored": int.from_bytes(block[-4:], "little"),
        "crc_computed": zlib.crc32(block[:-4]) & 0xFFFFFFFF,
        "strings": strings[:40],
        "erased": all(x == 0xFF for x in block),
    }


def describe_info(info):
    lines = ["tag %r (%s)" % (info["tag"], "PJPU as expected" if info["tag_ok"] else "NOT PJPU"),
             "u16 fields after the tag: %d, %d (the app expects 1 and 0)" % (info["u16_a"], info["u16_b"]),
             "trailing CRC-32: stored %08x, computed %08x -> %s" % (
                 info["crc_stored"], info["crc_computed"], "match" if info["crc_ok"] else "no match")]
    if info["erased"]:
        lines.append("block is all 0xFF (erased)")
    for s in info["strings"]:
        lines.append("text: " + s)
    return lines


def parse_dfu_functional(extra):
    """Parse a DFU functional descriptor (type 0x21) out of an interface's extra descriptor bytes."""
    extra = bytes(extra)
    i = 0
    while i + 2 <= len(extra):
        ln, typ = extra[i], extra[i + 1]
        if ln < 2:
            break
        if typ == 0x21 and ln >= 9 and i + ln <= len(extra):
            return {"attributes": extra[i + 2],
                    "detach_timeout": int.from_bytes(extra[i + 3:i + 5], "little"),
                    "transfer_size": int.from_bytes(extra[i + 5:i + 7], "little"),
                    "dfu_version": int.from_bytes(extra[i + 7:i + 9], "little")}
        i += ln
    return None


def regions(blocks):
    """Runs of consecutive blocks that are not all 0xFF, as (first_block, last_block) pairs."""
    used = sorted(b for b, d in blocks.items() if any(x != 0xFF for x in d))
    runs = []
    for b in used:
        if runs and b == runs[-1][1] + 1:
            runs[-1][1] = b
        else:
            runs.append([b, b])
    return [tuple(r) for r in runs]


def chunk_crcs(blob, size=0x10000):
    """For each non-erased `size`-byte chunk of a dump: (address, crc_ok).  The app checks firmware banks this way."""
    out = []
    for off in range(0, len(blob) - size + 1, size):
        chunk = blob[off:off + size]
        if any(x != 0xFF for x in chunk):
            out.append((off, crc_ok(chunk)))
    return out


def summarize_extent(blocks):
    """Given {block_number: bytes}, return the highest block that is not all 0xFF (or None)."""
    used = [b for b, d in blocks.items() if any(x != 0xFF for x in d)]
    return max(used) if used else None


# ---------------------------------------------------------------- real hardware (pyusb)


def _usb():
    try:
        import usb.core  # noqa
        import usb.util  # noqa
    except ImportError:
        raise SystemExit("pyusb is missing.  Run:  pip install pyusb libusb-package")
    backend = None
    try:
        import libusb_package
        backend = libusb_package.get_libusb1_backend()
    except ImportError:
        pass
    return usb, backend


class UsbTransport(Transport):
    """pyusb control transfers.  The interface is claimed only if a transfer is refused without it, because on
    Windows libusb may already have claimed it when the device was opened, and a second claim is refused."""

    def __init__(self, dev, index=0, timeout=2000):
        self.dev, self.index, self.timeout = dev, index, timeout
        self.claim_error = None
        self.claimed = False

    def _claim(self):
        if self.claimed:
            return
        try:
            import usb.util
            usb.util.claim_interface(self.dev, self.index)
            self.claimed = True
        except Exception as e:
            self.claim_error = e

    def close(self):
        try:
            import usb.util
            if self.claimed:
                usb.util.release_interface(self.dev, self.index)
        except Exception:
            pass
        try:
            import usb.util
            usb.util.dispose_resources(self.dev)
        except Exception:
            pass
        self.claimed = False

    def _why(self, e):
        text = str(e)
        if self.claim_error is not None:
            text += " [claiming interface %d failed: %s]" % (self.index, self.claim_error)
        if getattr(e, "errno", None) == 13 or "ccess" in text:
            text += (" -- usually another program has the device open (check Task Manager and "
                     "`tasklist /m winusb.dll`), or this program opened it twice")
        return text

    def _do(self, fn):
        try:
            return fn()
        except Exception as first:
            if not self.claimed:
                self._claim()
                if self.claimed:
                    try:
                        return fn()
                    except Exception as e:
                        raise ProbeError(self._why(e))
            raise ProbeError(self._why(first))

    def control_in(self, request, value, length):
        return bytes(self._do(lambda: self.dev.ctrl_transfer(0xA1, request, value, self.index, length,
                                                             self.timeout)))

    def control_out(self, request, value=0):
        self._do(lambda: self.dev.ctrl_transfer(0x21, request, value, self.index, None, self.timeout))


def find_devices():
    usb, backend = _usb()
    return list(usb.core.find(find_all=True, idVendor=VID, backend=backend) or [])


def describe_device(dev):
    """Lines describing a device's descriptors (the device is released again afterwards)."""
    import usb.util
    try:
        return _describe_device(dev)
    finally:
        try:
            usb.util.dispose_resources(dev)
        except Exception:
            pass


def _describe_device(dev):
    """Lines describing a device's descriptors, including the DFU functional descriptor if present."""
    import usb.util
    lines = ["VID %04x PID %04x (%s)  bcdDevice %04x" % (dev.idVendor, dev.idProduct,
                                                       PIDS.get(dev.idProduct, "unknown product"), dev.bcdDevice)]
    for label, idx in (("manufacturer", dev.iManufacturer), ("product", dev.iProduct), ("serial", dev.iSerialNumber)):
        try:
            if idx:
                lines.append("%s: %s" % (label, usb.util.get_string(dev, idx)))
        except Exception:
            lines.append("%s: (could not read)" % label)
    for cfg in dev:
        lines.append("configuration %d, %d interface(s)" % (cfg.bConfigurationValue, cfg.bNumInterfaces))
        for intf in cfg:
            lines.append("  interface %d alt %d: class %02x subclass %02x protocol %02x, %d endpoint(s)" % (
                intf.bInterfaceNumber, intf.bAlternateSetting, intf.bInterfaceClass, intf.bInterfaceSubClass,
                intf.bInterfaceProtocol, intf.bNumEndpoints))
            f = parse_dfu_functional(bytes(intf.extra_descriptors or b""))
            if f:
                lines.append("    DFU functional descriptor: attributes %02x, detach timeout %d ms, "
                             "transfer size %d, DFU version %04x" % (f["attributes"], f["detach_timeout"],
                                                                     f["transfer_size"], f["dfu_version"]))
    return lines


# ---------------------------------------------------------------- command line


def _num(s):
    return int(s, 0)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="paperjamz.dfuprobe", description="Read-only Paper Jamz Pro DFU probe.")
    ap.add_argument("--enter-dfu", action="store_true",
                    help="switch the unit into DFU mode (as the original app does for each sync); needed for any read")
    ap.add_argument("--info", action="store_true", help="read and describe the info block at 0x40000")
    ap.add_argument("--read", nargs=2, metavar=("ADDR", "SIZE"), type=_num, help="read SIZE bytes at ADDR")
    ap.add_argument("--out", help="file for --read")
    ap.add_argument("--dump", metavar="FILE", help="read from address 0 up to --end into FILE")
    ap.add_argument("--end", type=_num, default=0x800000, help="end address for --dump (default 0x800000 = 8 MiB; stops early at the first read error)")
    ap.add_argument("--stay-dfu", action="store_true", help="do not switch back to normal mode afterwards")
    ap.add_argument("--index", type=int, default=0, help="which unit, if several are connected (default 0)")
    ap.add_argument("--timeout", type=int, default=5000, help="mode change timeout in ms (the app uses 5000)")
    a = ap.parse_args(argv)

    wants_read = a.info or a.read or a.dump
    if wants_read and not a.enter_dfu:
        print("Reading needs DFU mode.  Add --enter-dfu (the unit is switched to DFU mode and back, like a sync).")
        return 2

    usb, backend = _usb()
    devs = find_devices()
    if not devs:
        print("No device with vendor ID 1A88 found.  Is the unit plugged in and switched on?  Is the original "
              "application closed?")
        return 1
    if a.index >= len(devs):
        print("Only %d device(s) found." % len(devs))
        return 1
    dev = devs[a.index]
    pid = dev.idProduct
    for i, d in enumerate(devs):
        print("[%d]" % i)
        for line in describe_device(d):
            print("  " + line)
    del devs, dev  # drop every handle from the listing: WinUSB allows only one open handle per interface

    def opener():
        found = [d for d in (usb.core.find(find_all=True, idVendor=VID, backend=backend) or [])
                 if d.idProduct == pid]
        if not found:
            raise ProbeError("device not present")
        return UsbTransport(found[min(a.index, len(found) - 1)])

    # passive stage (closed again before anything else opens the unit)
    dfu = Dfu(opener())
    try:
        state = dfu.getstate()
        print("state: %d (%s)" % (state, STATE_NAMES.get(state, "?")))
        st = dfu.getstatus()
        print("status: %d, state %d, poll timeout %d ms (bytes %s; the unit sends this field big endian, "
              "unlike the DFU spec), string index %d" % (st["status"], st["state"], st["poll_be"],
                                                         st["raw"][1:4].hex(), st["string"]))
    except ProbeError as e:
        print("could not read state/status: %s" % e)
    finally:
        dfu.close()
    if not a.enter_dfu:
        print("Passive probe done.  Nothing was changed.")
        return 0

    print("Switching to DFU mode (DFU_DETACH, then waiting for the unit to come back)...")
    dfu = change_mode(opener, 2, a.timeout, log=lambda s: print("  " + s))
    rc = 0
    try:
        if a.info:
            blk = read_bytes(dfu, INFO_ADDR, BLOCK)
            print("info block at 0x%x:" % INFO_ADDR)
            for line in describe_info(parse_info(blk)):
                print("  " + line)
            if a.out and not a.read:
                open(a.out, "wb").write(blk)
        if a.read:
            addr, size = a.read
            data = read_bytes(dfu, addr, size, progress=lambda b, n, t: print("  block %d (%d/%d)" % (b, n, t)))
            if a.out:
                open(a.out, "wb").write(data)
                print("wrote %d bytes to %s, sha256 %s" % (len(data), a.out, hashlib.sha256(data).hexdigest()))
            else:
                print(data[:64].hex())
        if a.dump:
            end_block = (a.end + BLOCK - 1) >> 12
            blocks = {}
            err = None
            try:
                for b, d in read_blocks(dfu, 0, end_block,
                                        lambda b, n, t: print("\r  block %d of %d" % (n, t), end="")):
                    blocks[b] = d
            except ProbeError as e:
                err = e
            print()
            blob = b"".join(blocks[k] for k in sorted(blocks))
            open(a.dump, "wb").write(blob)
            top = summarize_extent(blocks)
            print("wrote %d bytes to %s, sha256 %s" % (len(blob), a.dump, hashlib.sha256(blob).hexdigest()))
            print("last block with data: %s" % ("none" if top is None else "%d (address 0x%x)" % (top, top << 12)))
            runs = regions(blocks)
            print("regions with data (not all 0xFF):")
            for a0, a1 in runs:
                print("  0x%06x - 0x%06x  (%d KiB)" % (a0 << 12, ((a1 + 1) << 12) - 1, (a1 - a0 + 1) * 4))
            if not runs:
                print("  none")
            for off, ok in chunk_crcs(blob):
                print("  64 KiB chunk at 0x%06x: trailing CRC-32 %s" % (off, "ok" if ok else "does not match"))
            if err:
                print("stopped early: %s" % err)
                rc = 3
    except ProbeError as e:
        print("error: %s" % e)
        rc = 3
    finally:
        if not a.stay_dfu:
            try:
                dfu.close()
                print("Switching back to normal mode...")
                change_mode(opener, 0, a.timeout, log=lambda s: print("  " + s))
            except ProbeError as e:
                print("Could not confirm the switch back (%s).  Unplug the unit and take the batteries out for a "
                      "few seconds to restart it." % e)
                rc = rc or 4
    return rc


if __name__ == "__main__":
    sys.exit(main())
