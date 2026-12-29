import pytest
from paperjamz import dfuwrite as w
from paperjamz.dfuprobe import GETSTATUS


def backup_file(tmp_path, size=0x800000):
    p = tmp_path / "b.bin"
    p.write_bytes(b"\x01" * 0x8000 + b"\xff" * (size - 0x8000))
    return str(p)


def test_plan_pads_and_numbers_blocks():
    b = w.plan_blocks(0x170000, b"A" * 5000)
    assert [x[0] for x in b] == [0x170, 0x171] and b[1][1][:904] == b"A" * 904 and b[1][1][904:] == b"\xff" * (4096 - 904)
    with pytest.raises(w.WriteError):
        w.plan_blocks(0x170010, b"x")
    with pytest.raises(w.WriteError):
        w.plan_blocks(0x170000, b"")


def test_write_and_verify_against_a_fake_unit(tmp_path):
    t = w.FakeTransport()
    data = bytes(range(256)) * 40
    assert w.write_region(t, 0x170000, data, backup=backup_file(tmp_path), sleep=lambda s: None) == []
    assert bytes(t.flash[0x170000:0x170000 + len(data)]) == data
    outs = [x for x in t.log if x[0] == "out"]
    assert [o[2] for o in outs] == [0x170, 0x171, 0x172, 0x173]       # 10240 bytes = 3 blocks, then the empty one
    assert outs[-1][3] == 0 and all(o[1] == 1 for o in outs)
    assert t.flash[0x170000 + len(data):0x170000 + 3 * 4096] == b"\xff" * (3 * 4096 - len(data))


def test_refuses_outside_regions_and_without_a_real_backup(tmp_path):
    t = w.FakeTransport()
    for addr in (0x0, 0x10000, 0x30000, 0x8000, 0x4F000, 0x800000):     # boot, ID, firmware banks, gaps, past the end of the flash
        with pytest.raises(w.WriteError):
            w.write_region(t, addr, b"x", backup=backup_file(tmp_path))
    with pytest.raises(w.WriteError, match="backup is required"):
        w.write_region(t, 0x170000, b"x")
    small = tmp_path / "s.bin"; small.write_bytes(b"\x01" * 0x400000)
    with pytest.raises(w.WriteError, match="ends at"):
        w.write_region(t, 0x3A0000, b"x", backup=str(small))   # 4 MiB dump ends inside slot B
    empty = tmp_path / "e.bin"; empty.write_bytes(b"\xff" * 0x800000)
    with pytest.raises(w.WriteError, match="boot area"):
        w.write_region(t, 0x170000, b"x", backup=str(empty))
    assert not any(x[0] == "out" for x in t.log)                       # nothing was sent in any refused case


def test_a_bad_status_stops_the_write(tmp_path):
    t = w.FakeTransport(status=2)
    with pytest.raises(w.WriteError, match="not ok"):
        w.write_region(t, 0x170000, b"x" * 9000, backup=backup_file(tmp_path), sleep=lambda s: None)
    assert len([x for x in t.log if x[0] == "out"]) == 1               # stopped after the first block


def test_verify_notices_a_mismatch(tmp_path):
    t = w.FakeTransport()
    blocks = w.plan_blocks(0x170000, b"Z" * 4096)
    wr = w.DfuWriter(t, sleep=lambda s: None)
    wr.write(blocks)
    t.flash[0x170000 + 7] ^= 1
    assert wr.verify(blocks) == [0x170]


def test_cli_plan_and_the_real_write_is_not_wired(tmp_path, capsys):
    f = tmp_path / "x.pjs"; f.write_bytes(b"P" * 100)
    assert w.main(["plan", str(f), "--addr", "0x170000"]) == 0 and "blocks 368..368" in capsys.readouterr().out
    assert w.main(["plan", str(f), "--addr", "0x10000"]) == 2
    assert w.main(["write", str(f), "--addr", "0x170000", "--backup", backup_file(tmp_path)]) == 0     # dry run
    assert "dry run" in capsys.readouterr().out
