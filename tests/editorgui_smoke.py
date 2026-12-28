"""Headless smoke test of the editor window.  Run: PYTHONPATH=<numpy for this python> xvfb-run -a python3.12 tests/editorgui_smoke.py"""
import os, sys, tempfile, wave
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import wx
from paperjamz import builder, editor as E, editorgui

R = builder.RATE
tmp = tempfile.mkdtemp()
wav = os.path.join(tmp, "a.wav")
with wave.open(wav, "wb") as f:
    f.setnchannels(1); f.setsampwidth(2); f.setframerate(R); f.writeframes(np.zeros(20 * R, dtype="<i2").tobytes())
chart = os.path.join(tmp, "c.txt"); open(chart, "w").write("C F G C Am F G C\n")

app = wx.App(False)
fr = editorgui.EditorFrame(builder.Options(role="guitar", chart=chart, bpm=120, audio=[wav]))
fr.Show()
fr.speaker = None

# menu bar: every command is a menu item with its key, and has a handler
labels = {}
for menu, title in fr.menubar.GetMenus():
    for it in menu.GetMenuItems():
        labels[it.GetItemLabelText()] = it
for name, m, label, acc, hlp in E.COMMANDS:
    assert name.startswith("t_") or hasattr(fr, "cmd_" + name), name
    it = labels.get(label.replace("&", ""))
    assert it is not None, label
    if acc:
        assert it.GetItemLabel().endswith("\t" + acc), (label, it.GetItemLabel())
assert [m[1] for m in fr.menubar.GetMenus()][0].replace("&", "") == "File"

n = fr.list.GetItemCount()
assert n > 5 and fr.list.GetItemText(0) == "0:00.000"
# the list, the playhead and editing
fr.list.Select(0)
fr.cmd("beat_r"); assert abs(fr.ed.pos - 0.5) < 1e-6
fr.cmd("bar_r"); assert abs(fr.ed.pos - 2.5) < 1e-6
fr.cmd("insert_cue"); assert fr.list.GetItemCount() == n + 1 and "Strum cue" in fr.msg.GetValue()
sel = fr.list.GetFirstSelected(); assert fr.list.GetItem(sel, 2).GetText() == "Strum cue"
fr.cmd("nudge_r"); assert abs(fr.ed.score.cues[[round(c, 3) for c in fr.ed.score.cues].index(2.51)] - 2.51) < 1e-6
fr.cmd("move_l")
fr.cmd("undo"); fr.cmd("undo"); fr.cmd("undo"); assert fr.list.GetItemCount() == n, fr.msg.GetValue()
fr.cmd("redo")
fr.cmd("delete"); fr.cmd("undo")
# questions go through ask(), here answered by the test
fr.ask = lambda p, d="": "Dm"
fr.ed.goto(3.3); fr.ed.grid = 0; fr.cmd("insert_chord"); assert any(fr.list.GetItemText(i, 3) if False else fr.list.GetItem(i, 3).GetText() == "Dm" for i in range(fr.list.GetItemCount()))
fr.ask = lambda p, d="": "0:07.5"; fr.cmd("goto"); assert abs(fr.ed.pos - 7.5) < 1e-6
fr.cmd("say"); fr.cmd("grid"); fr.cmd("quantize") if fr.ed.grid else None
# audio
fr.cmd("audio_r100"); fr.cmd("audio_l10"); assert abs(fr.ed.session.opts.audio_offset - 0.09) < 1e-9
fr.cmd("audio_zero"); assert fr.ed.session.opts.audio_offset == 0
# playing and tapping (no sound device in the test: the player is replaced)
class Quiet:
    def play(self, x, r): self.last = (len(x), r); return "test"
    def stop(self): pass
fr.player = Quiet()
fr.ed.goto(1.3); fr.cmd("play"); assert fr.playing
before = len(fr.ed.score.cues); fr.cmd("tap"); assert len(fr.ed.score.cues) == before + 1
fr.cmd("play"); assert not fr.playing
fr.cmd("excerpt"); assert fr.player.last[0] == 4 * R
fr.playing = None
fr.cmd("tap"); assert "start playing" in fr.msg.GetValue()
# errors are said, not raised
fr.list.Select(0); fr.cmd("delete"); assert "first chord" in fr.msg.GetValue()
# play stretch
fr.ed.goto(2.0); fr.cmd("play_start"); fr.ed.goto(6.0); fr.cmd("play_end"); assert any(fr.list.GetItem(i, 2).GetText().startswith("Played") for i in range(fr.list.GetItemCount()))
# save and build
fr.choose = lambda *a, **k: os.path.join(tmp, "e.txt"); fr.cmd("save_as"); assert os.path.exists(os.path.join(tmp, "e.txt")) and not fr.ed.dirty
fr.ed.session.opts.guitar_audio = None
fr.cmd("play_end") if False else None
fr.ed.play.clear(); fr.ed._sync()
fr.choose = lambda *a, **k: os.path.join(tmp, "o.pjs"); fr.cmd("build"); assert os.path.getsize(os.path.join(tmp, "o.pjs")) > 500, fr.msg.GetValue()
fr.cmd("keys"); assert "Ctrl+Shift+O" in fr.msg.GetValue()
fr.ed.dirty = False; fr.Close()
print("editor window OK")
