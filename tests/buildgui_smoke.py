"""Headless smoke test of the builder window.  Run (wxPython needs the interpreter it was installed for):
    xvfb-run -a python tests/buildgui_smoke.py
"""
import os, sys, tempfile, wave
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import wx
from paperjamz import builder, buildgui

R = builder.RATE
tmp = tempfile.mkdtemp()
wav = os.path.join(tmp, "a.wav")
x = np.zeros(10 * R)
for k in range(20):
    i = int((0.3 + k * 0.5) * R)
    x[i:i + 300] = np.sin(np.arange(300) * 0.3) * 20000
with wave.open(wav, "wb") as f:
    f.setnchannels(1); f.setsampwidth(2); f.setframerate(R); f.writeframes(x.astype("<i2").tobytes())

app = wx.App(False)
fr = buildgui.BuildFrame(audio=wav)
fr.Show()
def pump():
    wx.GetApp().Yield()

# every label sits immediately before its control (the order accessibility labels attach in)
def check_order(win):
    kids = [c for c in win.GetChildren()]
    for i, c in enumerate(kids):
        if isinstance(c, (wx.Choice, wx.TextCtrl, wx.SpinCtrlDouble)) and c.GetName() and c is not fr.report:
            prev = kids[i - 1] if i else None
            assert isinstance(prev, (wx.StaticText, wx.Button, wx.TextCtrl, wx.Choice, wx.SpinCtrlDouble, wx.CheckBox)), c.GetName()
            if isinstance(prev, wx.StaticText):
                continue
for i in range(fr.book.GetPageCount()):
    check_order(fr.book.GetPage(i))
unlabelled = []
for i in range(fr.book.GetPageCount()):
    kids = list(fr.book.GetPage(i).GetChildren())
    for j, c in enumerate(kids):
        if isinstance(c, (wx.Choice, wx.SpinCtrlDouble)) or (isinstance(c, wx.TextCtrl) and c not in (fr.report,)):
            if not (j and isinstance(kids[j - 1], wx.StaticText)):
                unlabelled.append((fr.book.GetPageText(i), c.GetName()))
assert not unlabelled, unlabelled

# drums, constant tempo 120: preview, nudge, measure-free align by buttons
fr.role.SetSelection(1); fr.on_role(None)
fr.source.SetSelection(3); fr.bpm.SetValue("120")
assert fr.chk_beat.GetValue() and not fr.chk_strum.GetValue()
(xr, rate), s = fr.render()
assert len(xr) == 10 * R and xr.ndim == 2, xr.shape
fr.nudge_btns[3].delta == 0.01
fr.set_audio_offset(0.0)
for b in fr.nudge_btns:
    evt = wx.CommandEvent(wx.wxEVT_BUTTON); evt.SetEventObject(b); fr.on_nudge(evt)
assert abs(fr.audio_off.GetValue() - (sum(b.delta for b in fr.nudge_btns))) < 1e-9
fr.set_audio_offset(-0.3)
(x2, _), _ = fr.render()
assert abs(int(np.argmax(np.abs(x2[:, 0]) > 3000))) <= 3                   # audio lands on the first beat after -0.3
# build
fr.out.SetValue(os.path.join(tmp, "o.pjs")); fr.title.SetValue("T")
fr.on_build(None)
assert os.path.getsize(os.path.join(tmp, "o.pjs")) > 1000, fr.report.GetValue()
# errors are reported, not raised
fr.audio.SetValue(os.path.join(tmp, "nope.wav")); fr.on_play(None)
assert "Cannot play" in fr.report.GetValue(), fr.report.GetValue()
fr.source.SetSelection(0); fr.src_file.SetValue(""); fr.on_report(None)
assert "choose the music file" in fr.report.GetValue()
print("builder window OK")
