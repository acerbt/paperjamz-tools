import glob
import os

import pytest

from paperjamz import dfuprobe, dfuwrite, pjs, vunit
from paperjamz.vunit import VirtualUnit, VirtualUsbError, synthetic_song


def enter_dfu(unit):
    h = unit.open(); h.control_out(vunit.DETACH); h.close()
    return unit.open()


def write_song(unit, slot, data, tmp_path, order=None):
    """Write one song slot through the repo's own DFU writer, against the virtual unit."""
    bk = tmp_path / "backup.bin"
    bk.write_bytes(unit.image())
    h = enter_dfu(unit)
    blocks = dfuwrite.plan_blocks(unit.kind.songs[slot], data)
    if order:
        blocks = order(blocks)
    w = dfuwrite.DfuWriter(h, sleep=lambda s: None)
    w.write(blocks)
    return h, blocks, w


def test_a_factory_guitar_boots_with_one_instrument_and_three_songs():
    r = VirtualUnit.factory("guitar").boot()
    assert [s.state for s in r.instruments] == ["instrument"] and r.instruments[0].title == "Synthetic"
    assert [s.state for s in r.songs] == ["song"] * 3 and r.songs[1].title == "Synthetic 2"
    assert not r.problems and r.info["erased"]


def test_unwritten_flash_is_a_fixed_pattern_not_ff():
    u = VirtualUnit.factory("guitar", songs=(0,))
    slot_b = u.flash[0x3A0000:0x3A0000 + 0x1000]
    assert slot_b != b"\xff" * 0x1000 and len(set(slot_b)) > 100
    assert u.flash[0x3A0000:0x3A0000 + 0x1000] == u.flash[0x3C0000:0x3C0000 + 0x1000]        # repeats every 128 KiB
    assert [s.state for s in u.boot().songs] == ["song", "unrecognised", "unrecognised"]


def test_each_product_takes_only_its_own_signatures():
    g = VirtualUnit.factory("guitar")
    d = VirtualUnit.factory("drums", songs=())
    d.set_song(0, g.flash[g.kind.songs[0]:g.kind.songs[0] + 0x4000])                           # a guitar song on a drum set
    assert d.boot().songs[0].state == "wrong-device" and "PJSG" in d.boot().songs[0].detail
    assert [k for k in vunit.KINDS] == ["guitar", "drums", "mic"] and vunit.KINDS["drums"].instruments[1][0] == 0xB0000


def test_dfu_reads_follow_the_observed_mode_switch():
    u = VirtualUnit.factory("guitar")
    h = u.open()
    dfu = dfuprobe.Dfu(h)
    assert dfu.getstate() == vunit.APP_IDLE
    with pytest.raises(VirtualUsbError):
        dfu.upload(0)                                           # reading only works in DFU mode
    dfu.detach()
    with pytest.raises(VirtualUsbError):
        dfu.getstate()                                          # the unit re-enumerated: the old handle is dead
    h.close()
    d2 = dfuprobe.Dfu(u.open())
    assert d2.getstate() == vunit.DFU_IDLE
    assert d2.upload(0x50000 >> 12)[:4] == b"PJIG"
    st = d2.getstatus()
    assert st["status"] == 0 and st["poll_be"] in (0, 1000) and st["state"] == vunit.UPLOAD_IDLE


def test_only_one_program_may_hold_the_unit():
    u = VirtualUnit.factory("guitar")
    h = u.open()
    with pytest.raises(VirtualUsbError, match="in use"):
        u.open()
    h.close()
    u.open()


def test_write_region_round_trip_and_the_unit_sees_the_new_song(tmp_path):
    u = VirtualUnit.factory("guitar")
    new = synthetic_song(b"PJSG", "Brand new", 6.0)
    bk = tmp_path / "backup.bin"
    bk.write_bytes(u.image())
    bad = dfuwrite.write_region(enter_dfu(u), u.kind.songs[1], new, backup=str(bk), sleep=lambda s: None)
    assert bad == []
    r = u.boot()
    assert r.songs[1].title == "Brand new" and r.songs[0].title == "Synthetic 1" and r.songs[2].title == "Synthetic 3"
    # the unit erases only the blocks a download touches: what follows the new song is still the factory pattern
    after = u.kind.songs[1] + ((len(new) + 0xFFF) & ~0xFFF) + 0x10000
    assert u.flash[after:after + 0x1000] == vunit.factory_fill(after, 0x1000)


def test_a_failed_block_stops_the_write_with_a_dfu_error(tmp_path):
    u = VirtualUnit.factory("guitar", fail_block=(0x3A0000 >> 12) + 2)
    bk = tmp_path / "backup.bin"
    bk.write_bytes(u.image())
    with pytest.raises(dfuwrite.WriteError, match="status"):
        dfuwrite.write_region(enter_dfu(u), u.kind.songs[1], synthetic_song(b"PJSG", "x", 6.0), backup=str(bk), sleep=lambda s: None)


def test_the_original_apps_write_order_leaves_an_interrupted_write_marked(tmp_path):
    """Placeholder first block, then the body, then the real first block last (as the original does, and app/core/writer.js).
    Losing power in the middle leaves a slot the unit can tell is unfinished."""
    u = VirtualUnit.factory("guitar", songs=(0, 1, 2), cut_power_after=4)
    new = synthetic_song(b"PJSG", "Real song", 6.0)
    placeholder = synthetic_song(b"PJSG", "Interrupted write", 0.01).ljust(0x1000, b"\xff")
    assert len(placeholder) == 0x1000
    blocks = dfuwrite.plan_blocks(u.kind.songs[1], new)
    order = [(blocks[0][0], placeholder)] + blocks[1:] + [blocks[0]]
    bk = tmp_path / "b.bin"
    bk.write_bytes(u.image())
    h = enter_dfu(u)
    w = dfuwrite.DfuWriter(h, sleep=lambda s: None)
    with pytest.raises(VirtualUsbError):
        w.write(order)
    r = u.boot()
    assert r.songs[1].state == "interrupted" and r.songs[1].title == "Interrupted write"
    assert r.songs[0].state == "song" and r.songs[2].state == "song"                       # the other slots are untouched
    assert any("interrupted write" in p for p in r.problems)
    assert u.state == vunit.APP_IDLE                                                        # power came back: the unit boots normally
    with pytest.raises(VirtualUsbError):
        h.control_in(dfuprobe.GETSTATE, 0, 1)                                               # and the host's handle is stale


def test_a_completed_write_order_replaces_the_placeholder(tmp_path):
    u = VirtualUnit.factory("guitar")
    new = synthetic_song(b"PJSG", "Real song", 6.0)
    placeholder = synthetic_song(b"PJSG", "Interrupted write", 0.01).ljust(0x1000, b"\xff")
    blocks = dfuwrite.plan_blocks(u.kind.songs[1], new)
    h = enter_dfu(u)
    dfuwrite.DfuWriter(h, sleep=lambda s: None).write([(blocks[0][0], placeholder)] + blocks[1:] + [blocks[0]])
    assert u.boot().songs[1].title == "Real song" and not u.boot().problems


def test_a_busy_unit_and_a_stuck_manifest_are_visible_to_the_host(tmp_path):
    u = VirtualUnit.factory("guitar", busy_polls=2, manifest="stuck")
    h = enter_dfu(u)
    dnl = dfuwrite.DfuWriter(h, sleep=lambda s: None)
    dnl.dnload((0x3A0000 >> 12), b"\x00" * 0x1000)
    seen = [dfuprobe.Dfu(h).getstatus()["state"] for _ in range(3)]
    assert seen == [vunit.DNBUSY, vunit.DNBUSY, vunit.DNLOAD_IDLE]
    dnl.dnload((0x3A0000 >> 12) + 1, b"")
    assert dfuprobe.Dfu(h).getstatus()["state"] == vunit.MANIFEST_SYNC
    assert dfuprobe.Dfu(h).getstatus()["state"] == vunit.MANIFEST_SYNC                      # it never returns to dfuIDLE


def test_an_image_of_the_wrong_size_is_refused():
    with pytest.raises(ValueError):
        VirtualUnit("guitar", image=b"\0" * 1000)


DUMPS = os.environ.get("PJ_FW_DIR", "")


@pytest.mark.skipif(not DUMPS, reason="set PJ_FW_DIR to a folder with your own full flash backups (they are never committed)")
def test_the_model_agrees_with_what_real_dumps_show():
    """A check of the model against reality: every 8 MiB backup classifies without problems the way it was observed."""
    files = [f for f in sorted(glob.glob(os.path.join(DUMPS, "*backup*.bin"))) if os.path.getsize(f) == vunit.FLASH_SIZE]
    assert files
    for f in files:
        d = open(f, "rb").read()
        kind = "drums" if d[0x50000:0x50004] == b"PJID" else "guitar"
        r = VirtualUnit.from_image(kind, d).boot()
        assert all(s.state in ("instrument",) for s in r.instruments), (os.path.basename(f), r.describe())
        assert all(s.state in ("song", "unrecognised") for s in r.songs), r.describe()
        assert not r.problems, r.describe()
