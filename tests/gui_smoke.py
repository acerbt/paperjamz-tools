"""Headless GUI smoke test.  Run: xvfb-run -a python tests/gui_smoke.py <folder with .pjs/.pji>"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import wx  # noqa: E402

from paperjamz.gui import MainFrame  # noqa: E402

data = sys.argv[1]
app = wx.App(False)
frame = MainFrame([os.path.join(data, "songs", "CheckItOut_guitar.pjs"),
                   os.path.join(data, "instruments", "garage_kit_1.pji"),
                   os.path.join(data, "instruments", "garage.pji"),
                   os.path.join(data, "songs", "CheckItOut_microphone.pjs")])
frame.Show()
n = frame.files.GetCount()
assert n == 4, n
report = []
for i in range(n):
    frame.files.SetSelection(i)
    frame.show(i)
    doc = frame.docs[i]
    assert frame.details.GetValue().startswith("File type"), frame.details.GetValue()[:40]
    assert frame.streams.GetCount() == len(doc.streams) > 0
    assert frame.verify_current() is True
    report.append("%s: %d streams, %d content rows" % (doc.kind, frame.streams.GetCount(), frame.contents.GetItemCount()))
# export one short stream (a click) and a whole kit
tmp = tempfile.mkdtemp()
kit = frame.docs[1]
frame.save_stream(kit, len(kit.streams) - 1, os.path.join(tmp, "click.wav"))
paths = kit.export_all(os.path.join(tmp, "kit"))
assert len(paths) == 18 and all(os.path.getsize(p) > 100 for p in paths)
# SFZ export of the guitar-type instrument (index 0 in the smoke set is a song; find the first .pji guitar)
inst = [i for i, d in enumerate(frame.docs) if d.kind == "PJIG"]
if inst:
    frame.files.SetSelection(inst[0])
    out = frame.export_sfz_current(os.path.join(tmp, "sfz"))
    assert out and os.path.getsize(out) > 1000
# opening an archive: a zip holding one real file, extracted to a temp folder and added to the list (runs in a thread)
import zipfile
zpath = os.path.join(tmp, "pack.zip")
with zipfile.ZipFile(zpath, "w") as z:
    z.write(kit.path, "Paper Jamz/instruments/" + os.path.basename(kit.path))
before = len(frame.docs)
frame.open_source(zpath, wait=True)
wx.GetApp().Yield()
wx.CallAfter(lambda: None); wx.GetApp().Yield()
assert len(frame.docs) == before + 1, (before, len(frame.docs))
# batch export of everything that is open (runs in a thread; wait=True joins it)
outdir = os.path.join(tmp, "everything")
frame.export_everything(outdir, wait=True)                              # default options: everything, song audio as FLAC
assert os.path.exists(os.path.join(outdir, "README.txt"))
walk_ = lambda root: [f for _, _, fs in os.walk(root) for f in fs]
walk = lambda sub: walk_(os.path.join(outdir, sub))
assert any(f.endswith(".mid") for f in walk("songs"))                     # songs/<song>/<part>.mid
assert any(f.endswith(".flac") for f in walk("songs"))                    # songs/<song>/audio/*.flac
assert any(f.endswith(".sfz") for f in walk("instruments"))               # instruments/<name>/<name>.sfz
# the options dialog: defaults, sub-options follow their category, and the choices come back as export_all arguments
from paperjamz import gui as g
dlg = g.ExportOptionsDialog(frame, g.DEFAULT_EXPORT)
assert dlg.options() == g.DEFAULT_EXPORT
dlg.cb_songs.SetValue(False)
dlg._sync()
assert not dlg.cb_midi.IsEnabled() and not dlg.ch_audio.IsEnabled() and dlg.cb_samples.IsEnabled()
dlg.cb_ins.SetValue(False)
dlg._sync()
assert not dlg.cb_samples.IsEnabled()
dlg.cb_songs.SetValue(True)
dlg.ch_audio.SetSelection(1)
dlg._sync()
assert dlg.options() == dict(instruments=False, samples=True, songs=True, song_midi=True, song_audio="wav")
# every label is created immediately before its control (the order screen readers use to attach labels)
kids = [c for c in dlg.GetChildren() if isinstance(c, (wx.StaticText, wx.Choice, wx.CheckBox))]
assert [type(c).__name__ for c in kids][-2:] == ["StaticText", "Choice"], kids
only_wav = os.path.join(tmp, "only_songs_wav")
frame.export_everything(only_wav, wait=True, opts=dlg.options() | dict(instruments=False))
assert not os.path.exists(os.path.join(only_wav, "instruments")) and any(f.endswith(".wav") for f in walk_(only_wav))
dlg.Destroy()
# the Play path: bytes -> wav file -> wx.adv.Sound (audio output may be unavailable headless; must not raise)
frame.show(1)
frame.streams.SetSelection(len(kit.streams) - 1)
frame.play_bytes(frame.wav_for(kit, len(kit.streams) - 1))
# label-before-control order: each StaticText must be created right before its control (check child order)
for page_idx in range(frame.book.GetPageCount()):
    kids = frame.book.GetPage(page_idx).GetChildren()
    assert isinstance(kids[0], wx.StaticText), (page_idx, kids[0])
panel = next(c for c in frame.GetChildren() if isinstance(c, wx.Panel))
kids = panel.GetChildren()
assert isinstance(kids[0], wx.StaticText) and kids[0].GetLabel() == "&Files:" and isinstance(kids[1], wx.ListBox)
print("GUI smoke test OK:", "; ".join(report), "| exported", len(paths), "kit WAVs; status:", frame.GetStatusBar().GetStatusText())
frame.Destroy()
