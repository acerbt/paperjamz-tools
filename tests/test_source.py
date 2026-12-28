import os
import subprocess
import zipfile

import pytest

from paperjamz import api, source

INSTALLER = os.environ.get("PJ_INSTALLER")


def test_folder_is_searched_recursively_and_case_insensitively(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    for rel in ("a/one.pjs", "a/b/TWO.PJI", "a/b/notes.txt"):
        (tmp_path / rel).write_bytes(b"x")
    r = source.resolve([str(tmp_path)])
    assert sorted(os.path.basename(f) for f in r.files) == ["TWO.PJI", "one.pjs"]
    single = source.resolve(str(tmp_path / "a" / "one.pjs"))
    assert single.files == [str(tmp_path / "a" / "one.pjs")]


def make_zip(path, members):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)


def test_zip_extracts_only_data_files_and_cannot_escape(tmp_path):
    z = tmp_path / "inst.zip"
    make_zip(z, {"Paper Jamz/songs/a.pjs": b"1", "Paper Jamz/instruments/B.PJI": b"2", "readme.txt": b"no",
                 "../../evil.pjs": b"3", "/abs/c.pjs": b"4", "x\\y\\d.pjs": b"5", "C:\\win\\e.pji": b"6"})
    r = source.resolve([str(z)])
    names = sorted(os.path.basename(f) for f in r.files)
    assert names == ["B.PJI", "a.pjs", "c.pjs", "d.pjs", "e.pji", "evil.pjs"]
    root = os.path.commonpath(r.files)
    tmp_root = os.path.dirname(root) if os.path.isfile(root) else root
    assert all(os.path.realpath(f).startswith(os.path.realpath(tmp_root)) for f in r.files)
    assert not (tmp_path.parent / "evil.pjs").exists() and not os.path.exists("/abs/c.pjs")
    folder = r.files[0]
    r.cleanup()
    assert not os.path.exists(folder)


def test_errors_are_clear(tmp_path):
    with pytest.raises(source.SourceError, match="not found"):
        source.resolve([str(tmp_path / "missing.exe")])
    z = tmp_path / "empty.zip"
    make_zip(z, {"readme.txt": b"x"})
    with pytest.raises(source.SourceError, match="no .pjs or .pji"):
        source.resolve([str(z)])
    exe = tmp_path / "setup.exe"
    exe.write_bytes(b"MZ not an archive")
    old = os.environ.get("PAPERJAMZ_7Z")
    os.environ["PAPERJAMZ_7Z"] = str(tmp_path / "no_such_7z")
    try:
        with pytest.raises(source.SourceError, match="7-Zip"):
            source.resolve([str(exe)])
    finally:
        if old is None:
            os.environ.pop("PAPERJAMZ_7Z")
        else:
            os.environ["PAPERJAMZ_7Z"] = old


@pytest.mark.skipif(not source.find_7z(), reason="7-Zip not installed")
def test_seven_zip_archive(tmp_path):
    (tmp_path / "src" / "deep" / "dir").mkdir(parents=True)
    (tmp_path / "src" / "deep" / "dir" / "song.pjs").write_bytes(b"1")
    (tmp_path / "src" / "deep" / "other.bin").write_bytes(b"0")
    arc = tmp_path / "pack.7z"
    subprocess.run([source.find_7z(), "a", str(arc), str(tmp_path / "src")], capture_output=True, check=True)
    r = source.resolve([str(arc)])
    assert [os.path.basename(f) for f in r.files] == ["song.pjs"]


@pytest.mark.skipif(not (INSTALLER and source.find_7z()), reason="set PJ_INSTALLER to the official installer (needs 7-Zip)")
def test_the_real_installer_yields_all_51_files_that_rebuild_exactly():
    r = source.resolve([INSTALLER])
    assert len([f for f in r.files if f.lower().endswith(".pjs")]) == 29
    assert len([f for f in r.files if f.lower().endswith(".pji")]) == 22
    assert all(api.verify(open(f, "rb").read()) for f in r.files)


def test_a_failed_open_leaves_no_temporary_folder_behind(tmp_path, monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    z = tmp_path / "empty.zip"
    make_zip(z, {"readme.txt": b"x"})
    with pytest.raises(source.SourceError):
        source.resolve([str(z)])
    assert [d for d in os.listdir(tmp_path) if d.startswith("paperjamz_")] == []
