import math
import os
import re

import pytest

from paperjamz import api, pji, sfz

DATA = os.environ.get("PJ_DATA")


def test_ratio_to_pitch_whole_and_fractional_semitones():
    assert sfz.ratio_to_pitch(52, 1.0) == (52, 0)
    assert sfz.ratio_to_pitch(52, 2 ** (-2 / 12)) == (54, 0)          # plays two semitones down
    assert sfz.ratio_to_pitch(60, 2.0) == (48, 0)
    kc, cents = sfz.ratio_to_pitch(60, 2 ** (0.5 / 12))
    assert (kc, cents) in ((60, 50), (59, -50))
    assert abs(math.log2(2 ** (0.5 / 12)) * 1200 - (60 - kc) * 100 - cents) < 1


def parse_sfz(path):
    """Tiny SFZ reader: returns (control, regions) where each region merges global > group > region opcodes."""
    ctrl, glob_, group, regions, cur = {}, {}, {}, [], None
    for line in open(path).read().splitlines():
        line = line.split("//")[0].strip()
        if not line:
            continue
        m = re.match(r"<(\w+)>(.*)", line)
        header, rest = (m.group(1), m.group(2)) if m else (None, line)
        if header == "control": cur = ctrl
        elif header == "global": cur = glob_
        elif header == "group": group.clear(); cur = group
        elif header == "region":
            reg = {}
            regions.append((dict(glob_), dict(group), reg))
            cur = reg
        for k, v in re.findall(r"(\w+)=(\S+(?: (?!\w+=)\S+)*)", rest):
            cur[k] = v
    return ctrl, [dict(g, **dict(gr, **r)) for g, gr, r in regions]


def effective_ratio(r):
    key, kc, tune = int(r["key"]), int(r["pitch_keycenter"]), int(r.get("tune", 0))
    return 2 ** ((key - kc) / 12.0 + tune / 1200.0)


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
@pytest.mark.parametrize("name", ["garage", "acoustic", "banjo"])
def test_guitar_sfz_matches_the_table(tmp_path, name):
    path = os.path.join(DATA, "instruments", name + ".pji")
    sfz_path, n, ns = sfz.export_sfz(path, str(tmp_path))
    ctrl, regs = parse_sfz(sfz_path)
    ins = pji.parse(open(path, "rb").read())
    assert int(regs[0]["sw_lokey"]) == 24 and int(regs[0]["sw_hikey"]) == 33
    sdir = os.path.join(os.path.dirname(sfz_path), ctrl["default_path"].rstrip("/"))
    assert all(os.path.getsize(os.path.join(sdir, r["sample"])) > 44 for r in regs)
    assert sum("sw_last" not in r for r in regs) == 1          # only the mute trigger key sits outside the key switches
    # every playable note has a region under every key switch
    for swkey, label, g, art in sfz.KEYSWITCHES:
        keys = {int(r["key"]) for r in regs if r.get("sw_last") == str(swkey)}
        assert keys == set(range(ins["lo"], ins["hi"] + 1)), label
    # pitch maths: effective speed equals the file's ratio for the exact column that region came from
    for r in (r for r in regs if "sw_last" in r):
        sw = int(r["sw_last"])
        _, _, g, art = next(k for k in sfz.KEYSWITCHES if k[0] == sw)
        col = g * 4 + {"strum1": 0, "strum2": 1, "palm": 2}.get(art, int(r.get("seq_position", 1)) - 1)
        si, ratio, fl = pji.entry(ins, int(r["key"]), col)
        assert abs(effective_ratio(r) - ratio) < 2e-3
    # monophonic, alternate strums come as a 2-step sequence
    assert regs[0]["group"] == "1" and regs[0]["off_by"] == "1" and regs[0]["amp_veltrack"] == "0"
    alt = [r for r in regs if r.get("sw_last") == "26"]
    assert {r["seq_position"] for r in alt} == {"1", "2"} and all(r["seq_length"] == "2" for r in alt)


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_palm_mute_envelope_only_where_no_recording(tmp_path):
    for n in ("garage", "acoustic"):
        sfz.export_sfz(os.path.join(DATA, "instruments", n + ".pji"), str(tmp_path))
    _, garage = parse_sfz(str(tmp_path / "garage" / "garage.sfz"))
    _, acoustic = parse_sfz(str(tmp_path / "acoustic" / "acoustic.sfz"))
    pal = lambda regs, sw: [r for r in regs if r.get("sw_last") == str(sw)]
    assert all("ampeg_decay" in r for r in pal(garage, 25))              # note palm reuses the note sample
    assert not any("ampeg_decay" in r for r in pal(acoustic, 25))        # real palm-muted recording
    assert not any("ampeg_decay" in r for r in pal(garage, 29))          # chord palm mutes are real recordings


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_kit_sfz_hat_choke_and_gm_map(tmp_path):
    path = os.path.join(DATA, "instruments", "jamcaster_kit_2.pji")
    sfz_path, n, ns = sfz.export_sfz(path, str(tmp_path))
    _, regs = parse_sfz(sfz_path)
    assert sorted(int(r["key"]) for r in regs) == list(range(35, 58))
    choked = sorted(int(r["key"]) for r in regs if r.get("group") == "1" and r.get("off_by") == "1")
    assert choked == [42, 44, 46]
    assert all(r["loop_mode"] == "one_shot" and effective_ratio(r) == 1.0 for r in regs)
    _, regs2 = parse_sfz(export_nochoke(path, tmp_path))
    assert not any("group" in r for r in regs2)


def export_nochoke(path, tmp_path):
    out = tmp_path / "nochoke"
    out.mkdir()
    return sfz.export_sfz(path, str(out), hat_choke=False)[0]


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_note_velocity_layers_mute_key_and_release(tmp_path):
    path = os.path.join(DATA, "instruments", "garage.pji")
    sfz_path = sfz.export_sfz(path, str(tmp_path))[0]
    ctrl, regs = parse_sfz(sfz_path)
    sdir = os.path.join(os.path.dirname(sfz_path), ctrl["default_path"].rstrip("/"))
    notes = [r for r in regs if r.get("sw_last") == "24" and r["key"] == "52"]
    notes.sort(key=lambda r: int(r["lovel"]))
    assert notes[0]["lovel"] == "1" and notes[-1]["hivel"] == "127"
    for a, b in zip(notes, notes[1:]):
        assert int(b["lovel"]) == int(a["hivel"]) + 1                         # no velocity gaps or overlaps
    offs = [int(r.get("offset", 0)) for r in notes]
    assert offs == sorted(offs, reverse=True) and offs[-1] == 0 and offs[0] > 0   # softer = later
    assert all(float(r.get("volume", 0)) <= sfz.MAX_MAKEUP_DB for r in notes)
    assert float(notes[0].get("volume", 0)) > 0                                # later start is made up in gain
    import wave
    n = wave.open(os.path.join(sdir, notes[0]["sample"])).getnframes()
    assert 0 < offs[0] <= n * sfz.MAX_OFFSET_FRACTION
    mute = [r for r in regs if r["key"] == str(sfz.MUTE_KEY)]
    assert len(mute) == 1 and "sw_last" not in mute[0] and mute[0]["group"] == "1" and mute[0]["off_by"] == "1"
    assert os.path.exists(os.path.join(sdir, mute[0]["sample"]))
    assert regs[0]["loop_mode"] == "one_shot"
    # chords are untouched by the velocity layers; flat_notes and release switch behaviour
    assert not any("lovel" in r for r in regs if r.get("sw_last") in ("26", "27", "30"))
    out2 = tmp_path / "b"; out2.mkdir()
    _, regs2 = parse_sfz(sfz.export_sfz(path, str(out2), flat_notes=True, release=0.2)[0])
    assert not any("lovel" in r for r in regs2)
    assert regs2[0]["loop_mode"] == "no_loop" and regs2[0]["ampeg_release"] == "0.2"


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_every_instrument_has_a_clean_title_and_exports_as_plain_ascii(tmp_path):
    import glob
    for f in sorted(glob.glob(os.path.join(DATA, "instruments", "*.pji"))):
        doc = api.Doc(f)
        assert doc.title and all(32 <= ord(c) < 127 for c in doc.title), (f, doc.title)
        out = tmp_path / os.path.basename(f)
        out.mkdir()
        raw = open(sfz.export_sfz(f, str(out))[0], "rb").read()
        assert all(b in (9, 10) or 32 <= b < 127 for b in raw), f      # no control bytes, no NULs, no non-ASCII


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_only_widely_supported_opcodes(tmp_path):
    sfz_path = sfz.export_sfz(os.path.join(DATA, "instruments", "rectifier.pji"), str(tmp_path))[0]
    assert sfz_path == str(tmp_path / "rectifier" / "rectifier.sfz")         # one folder per instrument
    assert (tmp_path / "rectifier" / "samples" / "mute_all.wav").exists()
    text = open(sfz_path).read()
    assert "label_key" not in text                       # Sforzando reports it as an unknown opcode
    ctrl, _ = parse_sfz(sfz_path)
    assert set(ctrl) == {"default_path"}
