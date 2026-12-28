"""Run: PYTHONPATH=. xvfb-run -a python3 tests/playgui_smoke.py "<Paper Jamz folder>"  (needs wxPython, numpy)"""
import sys

import wx

from paperjamz import playgui

app = wx.App()
folder = sys.argv[1]
f = playgui.PlayFrame(folder)
f.Show()


class Evt:
    def __init__(self, code):
        self.code, self.skipped = code, False

    def GetKeyCode(self):
        return self.code

    def Skip(self):
        self.skipped = True


assert len(set(f.instruments)) == len(f.instruments) and len(set(f.songs)) == len(f.songs), 'duplicate entries'
assert f.instruments and f.songs, "folder should contain guitar instruments and songs"
assert f.inst.GetCount() == len(f.instruments) and f.song.GetCount() == len(f.songs) + 1
panel = [c for c in f.GetChildren() if isinstance(c, wx.Panel)][0]
kids = list(panel.GetChildren())
for i, c in enumerate(kids):
    if isinstance(c, wx.StaticText):
        nxt = kids[i + 1]
        assert not isinstance(nxt, wx.StaticText), "label %r is not followed by its control" % c.GetLabelText()
labels = [c.GetLabelText() for c in kids if isinstance(c, wx.StaticText)]
assert any(l.startswith("Hardware") for l in labels) and "Instrument:" in labels and "Song to load:" in labels and "Load into slot:" in labels and "MIDI input:" in labels and "Audio output:" in labels and len(labels) >= 13, labels
assert any(l.startswith("Song slots") for l in labels), labels

assert playgui.key_name(ord(" ")) == "space" and playgui.key_name(wx.WXK_RETURN) == "enter"
assert playgui.key_name(ord("A")) == "a" and playgui.key_name(ord("-")) == "-" and playgui.key_name(wx.WXK_F1) is None
assert playgui.key_name(wx.WXK_TAB) is None                       # Tab stays free for moving between controls

e = Evt(wx.WXK_F1)
f.on_key_down(e)
assert e.skipped                                                   # unknown keys go to the system

f.inst.SetStringSelection("rectifier")
assert f.build_player()
assert not f.btn_song.IsEnabled()                                  # nothing in a slot yet
pick = lambda name: 1 + [i for i, s in enumerate(f.songs) if name in s][0]
f.song.SetSelection(pick("CheckItOut"))
f.slot.SetSelection(0)
f.on_slot_load(None)
assert f.btn_song.IsEnabled() and "Slot 1: Check It Out" in f.slots_box.GetValue(), f.slots_box.GetValue()
f.song.SetSelection(pick("Scared"))
f.slot.SetSelection(2)
f.on_slot_load(None)
assert "Slot 3: Scared" in f.slots_box.GetValue() and "Slot 2: empty" in f.slots_box.GetValue()
f.song.SetSelection(pick("Scared"))
f.slot.SetSelection(2)
f.on_slot_load(None)                                               # already taken: says so, changes nothing
for _ in range(5):
    wx.GetApp().Yield()
assert "Slot 3 is taken by Scared" in f.log.GetValue(), f.log.GetValue()
f.on_slot_clear(None)
assert "Slot 3: empty" in f.slots_box.GetValue()
f.player = f.player                                                # switching instrument rebuilds the player and reloads slot 1
f.on_pick(None)
assert "Slot 1: Check It Out" in f.slots_box.GetValue()
for code in (ord("3"), ord(" ")):
    f.on_key_down(Evt(code))
wx.GetApp().Yield()
for _ in range(5):
    wx.GetApp().Yield()
text = f.log.GetValue()
assert "Strum down" in text, text
f.on_key_up(Evt(ord("3")))
f.on_key_down(Evt(ord("5")))
wx.GetApp().Yield()
assert "hammer-on" in f.log.GetValue()
f.spins["early"].SetValue(0.1)
f.on_setting(wx.CommandEvent())
assert abs(f.player.engine.s.early - 0.1) < 1e-9
f.on_song(None)
wx.GetApp().Yield()
assert f.player.song_playing and "Song started" in f.log.GetValue()
f.Close()
print("playgui smoke OK")
