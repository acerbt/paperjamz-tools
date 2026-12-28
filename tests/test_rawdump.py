import hashlib, json, os, pytest
from paperjamz import rawdump as r, pjs, adpcm, cli

DATA = os.environ.get("PJ_DATA")


def make_song():
    pcm = [int(8000 * ((i % 40) / 20.0 - 1)) for i in range(2000)]
    data = adpcm.encode(pcm) if hasattr(adpcm, "encode") else None
    return pjs.make_song("PJSG", "T", "A", bytes(16), [(18750, 2000, data)], [(0, 0, 0, 0, 0)]) if data else None


def test_pieces_tile_every_shipped_file():
    if not DATA:
        pytest.skip("set PJ_DATA")
    n = 0
    for root, _, fs in os.walk(DATA):
        for f in fs:
            if f.lower().endswith((".pjs", ".pji")):
                d = open(os.path.join(root, f), "rb").read()
                ps = r.pieces(d)
                assert b"".join(d[o:o + ln] for o, ln, _, _ in ps) == d, f
                assert [o + ln for o, ln, _, _ in ps][:-1] == [o for o, _, _, _ in ps][1:]
                assert any(lab.endswith("_adpcm") for _, _, lab, _ in ps), f
                n += 1
    assert n >= 40


def test_dump_and_join_back(tmp_path):
    if not DATA:
        pytest.skip("set PJ_DATA")
    f = next(os.path.join(rt, x) for rt, _, fs in os.walk(DATA) for x in fs if x.lower().endswith(".pjs"))
    man = r.dump_file(f, str(tmp_path))
    assert r.join_back(str(tmp_path / man["source"].rsplit(".", 1)[0])) == open(f, "rb").read()
    assert any(p["label"].endswith("_adpcm") and p["frames"] > 0 for p in man["pieces"])


def test_rejects_other_files(tmp_path):
    with pytest.raises(r.DumpError):
        r.pieces(b"RIFF" + b"\0" * 100)


def test_flash_carve_never_writes_the_id_block(tmp_path):
    img = bytearray(b"\xff" * 0x800000)
    img[0x8000:0x8004] = b"PJPI"
    img[0xC000:0xC010] = b"SECRET-UNIT-ID!!"
    img[0x10000:0x10100] = b"F" * 0x100
    img[0x170000:0x170004] = b"PJSG"
    img[0x170004:0x170100] = b"\x01" * 0xFC
    p = tmp_path / "flash.bin"; p.write_bytes(bytes(img))
    out = tmp_path / "o"
    man = r.dump_flash(str(p), str(out))
    names = {i["file"] for i in man["regions"]}
    assert {"boot_tag.bin", "firmware_bank0.bin", "song_slot0.bin"} <= names and "device_info.bin" not in names
    for fn in os.listdir(out):
        assert b"SECRET-UNIT-ID" not in open(out / fn, "rb").read()
    assert any("identifier" in n for n in man["notes"])
