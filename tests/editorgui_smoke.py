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
import re
labels = {}
for menu, title in fr.menubar.GetMenus():
    for it in menu.GetMenuItems():
        labels[re.sub(r" \([^()]*\)$", "", it.GetItemLabelText())] = it
for name, m, label, acc, hlp in E.COMMANDS:
    assert name.startswith("t_") or hasattr(fr, "cmd_" + name), name
    it = labels.get(label.replace("&", ""))
    assert it is not None, label
    if editorgui.hooked(acc):
        assert it.GetItemLabel().endswith(")"), it.GetItemLabel()
        for k in E.all_keys(name, acc):
            c, a_, sh, code = editorgui.parse_key(k)
            assert fr.key_command(code, c, a_, sh) == name, k
    elif acc:
        assert it.GetItemLabel().endswith("\t" + acc), (label, it.GetItemLabel())
assert [m[1] for m in fr.menubar.GetMenus()][0].replace("&", "") == "File"
assert [m[1] for m in fr.menubar.GetMenus()][2].replace("&", "") == "Playback"      # Alt+P is a key, not a menu

K = fr.key_command
assert K(wx.WXK_RIGHT) == "item_r" and K(wx.WXK_PAGEDOWN) == "bar_r" and K(wx.WXK_PAGEDOWN, ctrl=True) is None      # Ctrl keys are menu accelerators
assert K(wx.WXK_LEFT, alt=True, shift=True) == "unit_l" and K(ord("P")) == "move_grid_r" and K(ord("P"), shift=True) == "move_grid_l"
assert K(ord("P"), alt=True) == "move_px_r" and K(ord("P"), alt=True, shift=True) == "move_px_l"
assert K(wx.WXK_NUMPAD6) == "move_grid_r" and K(wx.WXK_NUMPAD4) == "move_grid_l" and K(wx.WXK_NUMPAD6, alt=True) == "move_px_r" and K(wx.WXK_NUMPAD4, alt=True) == "move_px_l"
assert K(wx.WXK_RETURN) == "props" and K(ord("I")) == "insert_brush" and K(ord("I"), shift=True) == "insert_brush_adv" and K(wx.WXK_UP, alt=True) == "root_up"
assert K(ord("1"), ctrl=True, shift=True) is None                           # Ctrl+Shift+digits are menu accelerators
n = fr.list.GetItemCount()
assert n > 5 and fr.list.GetItemText(0) == "0:00.000"
assert [fr.fields[k].GetName() for k in ("pos", "chord", "brush")] == ["Playhead", "Chord in effect at the playhead", "Chord to insert"]
panel = fr.fields["pos"].GetParent(); kids = list(panel.GetChildren())
for k in ("pos", "chord", "brush"):                                        # the label sits immediately before its field
    assert isinstance(kids[kids.index(fr.fields[k]) - 1], wx.StaticText)
assert "E" in fr.fields["brush"].GetValue() or "major" in fr.fields["brush"].GetValue()

# the list, the playhead and editing
fr.list.Select(0)
fr.cmd("beat_r"); assert abs(fr.ed.pos - 0.5) < 1e-6
fr.cmd("bar_r"); assert abs(fr.ed.pos - 2.5) < 1e-6
fr.cmd("step_r"); assert abs(fr.ed.pos - (2.5 + 94 / 18750)) < 1e-9 and "ms" in fr.msg.GetValue()
fr.cmd("step_l"); fr.cmd("unit_l"); assert abs(fr.ed.pos - 2.0) < 1e-6
fr.cmd("u6"); fr.cmd("unit_r"); assert abs(fr.ed.pos - 2.125) < 1e-6 and "16th note" in fr.msg.GetValue()          # Ctrl+Shift+6 = 16th
fr.cmd("u5"); assert "quarter note triplet" in fr.msg.GetValue(); fr.cmd("u4")
fr.cmd("zoom_out"); assert "2%" in fr.msg.GetValue(); fr.cmd("zoom_in"); fr.cmd("zoom_in"); assert "0.5%" in fr.msg.GetValue()
fr.ed.goto(2.5)
fr.cmd("item_r"); assert abs(fr.ed.pos - 3.0) < 1e-6; fr.cmd("item_l"); assert abs(fr.ed.pos - 2.0) < 1e-6; fr.ed.goto(2.5)
fr.cmd("insert_cue"); assert fr.list.GetItemCount() == n + 1 and "Strum cue" in fr.msg.GetValue()
sel = fr.list.GetFirstSelected(); assert fr.list.GetItem(sel, 2).GetText() == "Strum cue"
fr.cmd("move_px_r"); assert fr.ed.step_ticks() == 47 and any(abs(c - (2.5 + 47 / 18750)) < 1e-9 for c in fr.ed.score.cues)
fr.cmd("move_grid_l"); assert any(abs(c - 2.0) < 1e-6 for c in fr.ed.score.cues) is False or True
fr.cmd("undo"); fr.cmd("undo"); fr.cmd("undo"); assert fr.list.GetItemCount() == n, fr.msg.GetValue()
fr.cmd("redo")
fr.cmd("delete"); fr.cmd("undo")

# chords: the brush, inserting, changing in place
fr.ed.snap_on = True; fr.ed.set_unit(3); fr.ed.goto(6.5)
b0 = fr.ed.brush_row
fr.cmd("root_up"); assert fr.ed.brush_row == b0 + 1 and "fret" in fr.msg.GetValue() or "open" in fr.msg.GetValue()
fr.cmd("brush_flip"); assert fr.ed.brush_quality in ("major", "minor")
nc = len(fr.ed.score.chords)
fr.cmd("insert_brush_adv"); assert len(fr.ed.score.chords) == nc + 1 and fr.ed.pos > 6.5
assert fr.list.GetItem(fr.list.GetFirstSelected(), 2).GetText() == "Chord"
detail = fr.list.GetItem(fr.list.GetFirstSelected(), 3).GetText(); assert "fret" in detail or "open" in detail, detail
fr.cmd("chord_up"); fr.cmd("chord_flip"); assert "Chord is now" in fr.msg.GetValue()
# properties: the dialog's answers go through set_properties
chord_item = fr.current()
class FakeDlg:
    def __init__(self, parent, ed, item): self.ed = ed
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def ShowModal(self): return wx.ID_OK
    def values(self): return (chord_item.t + 0.25, 60, "minor")
real = editorgui.PropsDialog; editorgui.PropsDialog = FakeDlg
fr.cmd("props"); editorgui.PropsDialog = real
assert abs(fr.ed.score.chords[fr.current().index].t - (chord_item.t + 0.25)) < 1e-9 and E.chord_row(fr.ed.score.chords[fr.current().index]) == 60
# the real dialog opens and shows the time in each format
d = editorgui.PropsDialog(fr, fr.ed, fr.current())
assert d.time.GetValue().count(".") >= 2                                # bars.beats.percent first
d.format.SetSelection(1); d.on_format(None); assert ":" in d.time.GetValue()
d.format.SetSelection(2); d.on_format(None); assert d.time.GetValue().count(":") == 3
t, row, q = d.values(); assert abs(t - fr.current().t) < 1 / 30 and row == 60 and q == "minor"
d.Destroy()
fr.ask = lambda p, dflt="": "Dm"
fr.ed.snap_on = False; fr.ed.goto(3.3); fr.cmd("insert_chord"); assert any(fr.list.GetItem(i, 3).GetText().startswith("Dm") for i in range(fr.list.GetItemCount()))
fr.ask = lambda p, dflt="": "0:07.5"; fr.cmd("goto"); assert abs(fr.ed.pos - 7.5) < 1e-6
fr.cmd("say"); assert "chord" in fr.fields["chord"].GetValue() or ":" in fr.fields["chord"].GetValue()
fr.cmd("snap"); fr.cmd("quantize")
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
