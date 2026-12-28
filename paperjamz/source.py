"""Find .pjs / .pji files in a folder, a single file, or an installer / archive.

A folder is searched recursively (so a mounted disk image or an install location works). A .zip is read with the standard
library. Anything else (the Windows installer, .7z, .dmg, .pkg, ...) is opened with 7-Zip when it is installed. Only files
ending in .pjs / .pji are extracted, into a private temporary folder that is removed when the program exits.
"""
import atexit
import os
import shutil
import subprocess
import tempfile
import zipfile

EXT = (".pjs", ".pji")
HINT_7Z = ("This looks like an installer or archive. Install 7-Zip (Windows: 7-zip.org; macOS: `brew install sevenzip`; "
           "Linux: p7zip) or extract it yourself and point at the folder. You can also set PAPERJAMZ_7Z to the 7-Zip program.")


class SourceError(Exception):
    pass


def is_data_file(path):
    return path.lower().endswith(EXT)


def find_7z():
    """Path of a 7-Zip command line program, or None. PAPERJAMZ_7Z overrides the search."""
    env = os.environ.get("PAPERJAMZ_7Z")
    if env:
        return env if os.path.exists(env) else shutil.which(env)
    for name in ("7z", "7zz", "7za", "7zr"):
        found = shutil.which(name)
        if found:
            return found
    for p in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe",
              "/opt/homebrew/bin/7zz", "/usr/local/bin/7zz", "/opt/homebrew/bin/7z", "/usr/local/bin/7z"):
        if os.path.exists(p):
            return p
    return None


def _walk(folder):
    out = []
    for root, _, files in os.walk(folder):
        out += [os.path.join(root, f) for f in files if is_data_file(f)]
    return sorted(out)


def _safe_parts(name):
    """Archive member name -> path parts that cannot climb out of the extraction folder."""
    parts = [p.replace(":", "_") for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    return parts


def _from_zip(path, tmp):
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir() or not is_data_file(info.filename):
                continue
            parts = _safe_parts(info.filename)
            if not parts:
                continue
            dest = os.path.join(tmp, *parts)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with z.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)


def _from_7z(path, tmp, seven):
    cmd = [seven, "x", "-y", "-bd", "-o" + tmp, "-r", path, "*.pjs", "*.pji", "*.PJS", "*.PJI"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    except OSError as e:
        raise SourceError("could not run 7-Zip (%s): %s" % (seven, e))
    if r.returncode not in (0, 1) and not _walk(tmp):       # 1 = warnings only
        tail = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["unknown error"]
        raise SourceError("7-Zip could not open %s: %s" % (os.path.basename(path), tail[0]))


class Resolved:
    """Result of resolve(): .files is the list of .pjs / .pji paths; .cleanup() removes any temporary extraction."""

    def __init__(self, files, tmpdirs):
        self.files, self._tmp = files, tmpdirs

    def cleanup(self):
        for d in self._tmp:
            shutil.rmtree(d, ignore_errors=True)
        self._tmp = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cleanup()


def resolve(paths, progress=None):
    """paths: files, folders and/or installers / archives. Returns Resolved (cleaned up automatically at exit)."""
    say = progress or (lambda s: None)
    files, tmps = [], []
    try:
        for p in ([paths] if isinstance(paths, str) else paths):
            if os.path.isdir(p):
                files += _walk(p)
            elif os.path.isfile(p) and is_data_file(p):
                files.append(p)
            elif os.path.isfile(p):
                say("Opening %s ..." % os.path.basename(p))
                tmp = tempfile.mkdtemp(prefix="paperjamz_")
                tmps.append(tmp)
                if zipfile.is_zipfile(p):
                    _from_zip(p, tmp)
                else:
                    seven = find_7z()
                    if not seven:
                        raise SourceError("%s: %s" % (os.path.basename(p), HINT_7Z))
                    _from_7z(p, tmp, seven)
                found = _walk(tmp)
                if not found:
                    raise SourceError("no .pjs or .pji files found inside %s" % os.path.basename(p))
                files += found
            else:
                raise SourceError("not found: %s" % p)
    except BaseException:
        for d in tmps:                      # a failed open must not leave extracted files behind
            shutil.rmtree(d, ignore_errors=True)
        raise
    res = Resolved(sorted(dict.fromkeys(files)), tmps)
    atexit.register(res.cleanup)
    return res
