"""Tests for the read-only DFU probe, against a simulated unit (no hardware, no proprietary data)."""
import hashlib
import zlib

import pytest

from paperjamz import dfuprobe as P


def make_image():
    img = bytearray(b"\xff" * 0x80000)
    # block 1: recognisable pattern; block 2: all zero
    img[0x1000:0x2000] = bytes(i & 0xFF for i in range(0x1000))
    img[0x2000:0x3000] = bytes(0x1000)
    info = bytearray(0x1000)
    info[0:4] = b"PJPU"
    info[4:6] = (1).to_bytes(2, "little")
    info[6:8] = (0).to_bytes(2, "little")
    info[16:16 + 22] = b"Paper Jamz Pro Guitar\0"
    info[48:48 + 5] = b"1.02\0"
    info[-4:] = (zlib.crc32(bytes(info[:-4])) & 0xFFFFFFFF).to_bytes(4, "little")
    img[0x40000:0x41000] = info
    return img


class FakeUnit:
    def __init__(self, state=0, bad_block=None, missing_opens=0):
        self.image = make_image()
        self.state = state
        self.gen = 0
        self.log = []
        self.bad_block = bad_block
        self.status = 0
        self.missing_opens = missing_opens

    def open(self):
        if self.missing_opens:
            self.missing_opens -= 1
            raise P.ProbeError("device not present")
        return FakeTransport(self, self.gen)


class FakeTransport(P.Transport):
    def __init__(self, unit, gen):
        self.u, self.gen = unit, gen
        unit.open_count = getattr(unit, "open_count", 0) + 1

    def close(self):
        self.u.open_count -= 1

    def _alive(self):
        if self.gen != self.u.gen:
            raise P.ProbeError("device went away")

    def control_in(self, request, value, length):
        self._alive()
        u = self.u
        u.log.append((0xA1, request, value, 0, length))
        if request == P.GETSTATE:
            return bytes([u.state])
        if request == P.GETSTATUS:
            return bytes([u.status, 0, 0, 0, u.state, 0])
        if request == P.UPLOAD:
            if u.state not in (2, 9):
                raise P.ProbeError("stall")
            addr = value << 12
            if addr + length > len(u.image):
                raise P.ProbeError("stall")
            u.state = 9
            u.status = 5 if u.bad_block == value else 0
            return bytes(u.image[addr:addr + length])
        raise P.ProbeError("stall")

    def control_out(self, request, value=0):
        self._alive()
        u = self.u
        u.log.append((0x21, request, value, 0, 0))
        if request == P.DETACH and u.state in (0, 2):
            u.state = 2 if u.state == 0 else 0
            u.gen += 1  # the unit resets and re-enumerates
        elif request == P.CLRSTATUS and u.state == 10:
            u.state, u.status = 2, 0
        elif request == P.ABORT and u.state in (3, 5, 6, 7, 9):
            u.state = 2


def no_sleep(_):
    pass


def test_request_bytes_match_the_original_app():
    u = FakeUnit(state=2)
    d = P.Dfu(u.open())
    assert d.getstate() == 2
    d.getstatus()
    d.upload(0x40)
    assert u.log == [(0xA1, 5, 0, 0, 1), (0xA1, 3, 0, 0, 6), (0xA1, 2, 0x40, 0, 4096)]


def test_enter_dfu_and_come_back():
    u = FakeUnit(state=0)
    d = P.change_mode(u.open, 2, sleep=no_sleep)
    assert u.state == 2 and d.getstate() == 2
    assert (0x21, P.DETACH, 0, 0, 0) in u.log
    P.change_mode(u.open, 0, sleep=no_sleep)
    assert u.state == 0


def test_error_and_transfer_states_are_cleared_like_the_app_does():
    u = FakeUnit(state=10)
    P.change_mode(u.open, 2, sleep=no_sleep)
    assert (0x21, P.CLRSTATUS, 0, 0, 0) in u.log
    u2 = FakeUnit(state=9)
    P.change_mode(u2.open, 2, sleep=no_sleep)
    assert (0x21, P.ABORT, 0, 0, 0) in u2.log


def test_waits_while_the_device_is_missing_after_detach():
    u = FakeUnit(state=0, missing_opens=0)
    calls = {"n": 0}
    real = u.open

    def flaky():
        calls["n"] += 1
        if calls["n"] == 2:  # first reopen after the reset fails once
            raise P.ProbeError("device not present")
        return real()

    P.change_mode(flaky, 2, sleep=no_sleep)
    assert u.state == 2


def test_timeout_when_device_never_gets_there():
    class Stuck(FakeUnit):
        pass

    u = Stuck(state=1)  # appDETACH: the app just waits
    with pytest.raises(P.ProbeError, match="Timeout waiting for device to get to dfuIDLE"):
        P.change_mode(u.open, 2, timeout_ms=500, sleep=no_sleep)


def test_read_info_block_and_crc():
    u = FakeUnit(state=2)
    d = P.Dfu(u.open())
    blk = P.read_bytes(d, P.INFO_ADDR, P.BLOCK)
    info = P.parse_info(blk)
    assert info["tag_ok"] and (info["u16_a"], info["u16_b"]) == (1, 0)
    assert info["crc_ok"]
    assert any("Paper Jamz Pro Guitar" in s for s in info["strings"])
    assert any("tag" in line for line in P.describe_info(info))
    # corrupt one byte -> CRC no longer matches
    bad = bytearray(blk)
    bad[100] ^= 1
    assert not P.parse_info(bytes(bad))["crc_ok"]


def test_unaligned_read_returns_exact_bytes():
    u = FakeUnit(state=2)
    d = P.Dfu(u.open())
    data = P.read_bytes(d, 0x1FF0, 0x20)  # spans blocks 1 and 2
    assert data == bytes(range(0xF0, 0x100)) + bytes(16)
    assert [e[2] for e in u.log if e[1] == P.UPLOAD] == [1, 2]


def test_nonzero_status_stops_the_read():
    u = FakeUnit(state=2, bad_block=3)
    d = P.Dfu(u.open())
    seen = []
    with pytest.raises(P.ProbeError, match="DFU status is not ok"):
        for b, _ in P.read_blocks(d, 1, 5):
            seen.append(b)
    assert seen == [1, 2]


def test_read_past_end_is_an_error_not_a_hang():
    u = FakeUnit(state=2)
    d = P.Dfu(u.open())
    with pytest.raises(P.ProbeError):
        P.read_bytes(d, 0x7F000, 0x2000)


def test_block_number_must_fit_in_16_bits():
    d = P.Dfu(FakeUnit(state=2).open())
    with pytest.raises(P.ProbeError):
        d.upload(0x10000)


def test_probe_cannot_write():
    """No DNLOAD anywhere: the class has no such method and the transport layer refuses it."""
    assert not hasattr(P.Dfu, "dnload") and not hasattr(P.Dfu, "download")
    d = P.Dfu(FakeUnit(state=2).open())
    with pytest.raises(P.ProbeError, match="refusing"):
        d.out(P.DNLOAD)
    u = FakeUnit(state=0)
    dfu = P.change_mode(u.open, 2, sleep=no_sleep)
    P.read_bytes(dfu, P.INFO_ADDR, P.BLOCK)
    P.change_mode(u.open, 0, sleep=no_sleep)
    assert all(not (e[0] == 0x21 and e[1] == P.DNLOAD) for e in u.log)
    assert {e[1] for e in u.log if e[0] == 0x21} <= {P.DETACH, P.CLRSTATUS, P.ABORT}


def test_parse_dfu_functional_descriptor():
    extra = bytes([9, 0x21, 0x0B, 0xE8, 0x03, 0x00, 0x10, 0x10, 0x01])
    assert P.parse_dfu_functional(extra) == {"attributes": 0x0B, "detach_timeout": 1000,
                                             "transfer_size": 0x1000, "dfu_version": 0x0110}
    assert P.parse_dfu_functional(b"") is None
    assert P.parse_dfu_functional(bytes([4, 0x24, 0, 0])) is None


def test_extent_summary():
    blocks = {0: b"\xff" * 4096, 1: b"\x00" * 4096, 2: b"\xff" * 4096}
    assert P.summarize_extent(blocks) == 1
    assert P.summarize_extent({0: b"\xff" * 4096}) is None


def test_reads_require_the_enter_dfu_flag(capsys):
    assert P.main(["--info"]) == 2
    assert "--enter-dfu" in capsys.readouterr().out


def test_status_poll_bytes_keep_both_readings():
    u = FakeUnit(state=2)
    t = u.open()
    t_status = P.Dfu(t).getstatus()
    assert t_status["status"] == 0 and t_status["state"] == 2 and len(t_status["raw"]) == 6
    # a 3-byte poll field 01 02 03 is read two ways; both are reported
    class T(P.Transport):
        def control_in(self, r, v, l):
            return bytes([0, 1, 2, 3, 2, 0])
    s = P.Dfu(T()).getstatus()
    assert s["poll_le"] == 0x030201 and s["poll_be"] == 0x010203


def test_every_transport_is_closed_before_the_next_open():
    """WinUSB allows one open handle per interface, so nothing may stay open across a reset."""
    u = FakeUnit(state=0)
    seen = []
    real = u.open

    def checked():
        seen.append(getattr(u, "open_count", 0))  # handles still open at the moment a new one is opened
        return real()

    d = P.change_mode(checked, 2, sleep=no_sleep)
    d.close()
    assert max(seen) == 0
    assert u.open_count == 0


def test_region_map_and_chunk_crcs():
    blocks = {i: b"\xff" * 4096 for i in range(32)}
    blocks[2] = b"\x01" * 4096
    blocks[3] = b"\x02" * 4096
    blocks[9] = b"\x03" * 4096
    assert P.regions(blocks) == [(2, 3), (9, 9)]
    chunk = bytearray(b"\x07" * 0x10000)
    chunk[-4:] = (zlib.crc32(bytes(chunk[:-4])) & 0xFFFFFFFF).to_bytes(4, "little")
    blob = b"\xff" * 0x10000 + bytes(chunk) + b"\x09" * 0x10000
    assert P.chunk_crcs(blob) == [(0x10000, True), (0x20000, False)]
