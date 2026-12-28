import sys
import types

from paperjamz import player


class FakeProc:
    def __init__(self, cmd, **kw):
        self.cmd, self.terminated = cmd, False

    def terminate(self):
        self.terminated = True


def test_macos_uses_afplay_and_stop_terminates(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    started = []
    monkeypatch.setattr(player.subprocess, "Popen", lambda cmd, **kw: started.append(FakeProc(cmd)) or started[-1])
    assert player.play("/tmp/x.wav") and started[0].cmd == ["afplay", "/tmp/x.wav"]
    player.play("/tmp/y.wav")                                     # starting again stops the first
    assert started[0].terminated
    player.stop()
    assert started[1].terminated


def test_linux_picks_first_available_player_and_reports_none(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(player.shutil, "which", lambda n: "/usr/bin/aplay" if n == "aplay" else None)
    started = []
    monkeypatch.setattr(player.subprocess, "Popen", lambda cmd, **kw: started.append(cmd) or FakeProc(cmd))
    assert player.play("/tmp/x.wav") and started[0] == ["/usr/bin/aplay", "-q", "/tmp/x.wav"]
    player.stop()
    monkeypatch.setattr(player.shutil, "which", lambda n: None)
    assert player.play("/tmp/x.wav") is False                     # caller falls back to wxWidgets' player


def test_windows_uses_winsound(monkeypatch):
    calls = []
    fake = types.SimpleNamespace(SND_FILENAME=1, SND_ASYNC=2, SND_PURGE=4, PlaySound=lambda *a: calls.append(a))
    monkeypatch.setitem(sys.modules, "winsound", fake)
    monkeypatch.setattr(sys, "platform", "win32")
    assert player.play("C:\\x.wav") and calls[-1] == ("C:\\x.wav", 3)
    player.stop()
    assert calls[-1] == (None, 4)
