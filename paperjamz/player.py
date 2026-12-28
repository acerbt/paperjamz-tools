"""Play a WAV file with whatever the operating system offers (no extra packages). stop() ends it."""
import shutil
import subprocess
import sys

_proc = None


def _linux_command(path):
    for name, args in (("paplay", []), ("aplay", ["-q"]), ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet"]),
                       ("play", ["-q"])):
        exe = shutil.which(name)
        if exe:
            return [exe] + args + [path]
    return None


def play(path):
    """Start playing `path` in the background. Returns False when no player is available (caller may fall back)."""
    global _proc
    stop()
    plat = sys.platform
    try:
        if plat.startswith("win"):
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
        cmd = ["afplay", path] if plat == "darwin" else _linux_command(path)
        if not cmd:
            return False
        _proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, ImportError, RuntimeError):
        return False


def stop():
    global _proc
    if sys.platform.startswith("win"):
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except (ImportError, RuntimeError):
            pass
    if _proc is not None:
        try:
            _proc.terminate()
        except OSError:
            pass
        _proc = None
