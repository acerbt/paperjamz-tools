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
        labels[__import__("re").sub(r" \((Left|Right|PageUp|PageDown|Space|-|=)\)$", "", it.GetItemLabelText())] = it
for name, m, label, acc, hlp in E.COMMANDS:
    assert name.startswith("t_") or hasattr(fr, "cmd_" + name), name
    it = labels.get(label.replace("&", ""))
    assert it is not None, label
    if acc in editorgui.PLAIN:
        assert it.GetItemLabel().endswith("(%s)" % acc), it.GetItemLabel()
        assert fr.key_command(*[editorgui.parse_key(acc)[i] for i in (3, 0, 1, 2)]) == name, acc
    elif acc:
        assert it.GetItemLabel().endswith("\t" + acc), (label, it.GetItemLabel())
assert [m[1] for m in fr.menubar.GetMenus()][0].replace("&", "") == "File"

assert fr.key_command(wx.WXK_RIGHT) == "item_r" and fr.key_command(wx.WXK_PAGEDOWN) == "bar_r" and fr.key_command(wx.WXK_PAGEDOWN, ctrl=True) is None
assert fr.key_command(wx.WXK_LEFT, alt=True, shift=True) is None            # modified keys are real menu accelerators
n = fr.list.GetItemCount()
assert n > 5 and fr.list.GetItemText(0) == "0:00.000"
# the list, the playhead and editing
fr.list.Select(0)
fr.cmd("beat_r"); assert abs(fr.ed.pos - 0.5) < 1e-6
fr.cmd("bar_r"); assert abs(fr.ed.pos - 2.5) < 1e-6
fr.cmd("step_r"); assert abs(fr.ed.pos - (2.5 + 94 / 18750)) < 1e-9 and "ms" in fr.msg.GetValue()
fr.cmd("step_l"); fr.cmd("unit_l"); assert abs(fr.ed.pos - 2.0) < 1e-6
fr.cmd("u5"); fr.cmd("unit_r"); assert abs(fr.ed.pos - 2.125) < 1e-6 and "sixteenth" in fr.msg.GetValue()
fr.cmd("u3"); fr.cmd("zoom_out"); assert "2%" in fr.msg.GetValue(); fr.cmd("zoom_in"); fr.cmd("zoom_in"); assert "0.5%" in fr.msg.GetValue()
fr.ed.goto(2.5)
fr.cmd("item_r"); assert abs(fr.ed.pos - 3.0) < 1e-6; fr.cmd("item_l"); assert abs(fr.ed.pos - 2.0) < 1e-6; fr.ed.goto(2.5)
fr.cmd("insert_cue"); assert fr.list.GetItemCount() == n + 1 and "Strum cue" in fr.msg.GetValue()
sel = fr.list.GetFirstSelected(); assert fr.list.GetItem(sel, 2).GetText() == "Strum cue"
fr.cmd("move_step_r"); assert fr.ed.step_ticks() == 47 and any(abs(c - (2.5 + 47 / 18750)) < 1e-9 for c in fr.ed.score.cues)
fr.cmd("move_unit_l")
fr.ed.goto(2.6); fr.cmd("here")
fr.cmd("undo"); fr.cmd("undo"); fr.cmd("undo"); assert fr.list.GetItemCount() == n, fr.msg.GetValue()
fr.cmd("redo")
fr.cmd("delete"); fr.cmd("undo")
# questions go through ask(), here answered by the test
fr.ask = lambda p, d="": "Dm"
fr.ed.goto(3.3); fr.ed.snap_on = False; fr.cmd("insert_chord"); assert any(fr.list.GetItemText(i, 3) if False else fr.list.GetItem(i, 3).GetText() == "Dm" for i in range(fr.list.GetItemCount()))
fr.ask = lambda p, d="": "0:07.5"; fr.cmd("goto"); assert abs(fr.ed.pos - 7.5) < 1e-6
fr.cmd("say"); fr.cmd("snap"); fr.cmd("quantize")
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
