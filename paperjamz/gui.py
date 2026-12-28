"""wxPython manager for Paper Jamz Pro .pjs / .pji files.

Keyboard-first and screen-reader friendly: every label is created immediately before the
control it describes, controls have names and mnemonics, and results are announced in the
status bar and in the Details box.
"""
import glob
import os
import tempfile
import threading

import wx
import wx.adv

from . import api, player, source, wavio

WILDCARD = "Paper Jamz files (*.pjs;*.pji)|*.pjs;*.pji;*.PJS;*.PJI|All files (*.*)|*.*"


AUDIO_CHOICES = (("FLAC (lossless, smaller files)", "flac"), ("WAV (lossless, larger files)", "wav"),
                 ("None (do not export song audio)", "none"))
DEFAULT_EXPORT = dict(instruments=True, samples=True, songs=True, song_midi=True, song_audio="flac")


class ExportOptionsDialog(wx.Dialog):
    """What "Export everything" should write. Every label is created immediately before its control."""

    def __init__(self, parent, opts):
        super().__init__(parent, title="Export everything: choose what to export")
        s = wx.BoxSizer(wx.VERTICAL)
        self.cb_ins = wx.CheckBox(self, label="Export &instruments (SFZ files and drum kit grooves)")
        self.cb_samples = wx.CheckBox(self, label="Include the instrument &samples (without them you get only the .sfz text)")
        self.cb_songs = wx.CheckBox(self, label="Export s&ongs")
        self.cb_midi = wx.CheckBox(self, label="Song &MIDI files (tempo, chords, melody)")
        lbl = wx.StaticText(self, label="Song &audio format:")
        self.ch_audio = wx.Choice(self, choices=[c[0] for c in AUDIO_CHOICES], name="Song audio format")
        for w in (self.cb_ins, self.cb_samples, self.cb_songs, self.cb_midi):
            s.Add(w, 0, wx.ALL, 6)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        row.Add(self.ch_audio, 0)
        s.Add(row, 0, wx.ALL, 6)
        s.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 6)
        self.SetSizerAndFit(s)
        self.cb_ins.SetValue(opts["instruments"])
        self.cb_samples.SetValue(opts["samples"])
        self.cb_songs.SetValue(opts["songs"])
        self.cb_midi.SetValue(opts["song_midi"])
        self.ch_audio.SetSelection([c[1] for c in AUDIO_CHOICES].index(opts["song_audio"]))
        self.cb_ins.Bind(wx.EVT_CHECKBOX, self._sync)
        self.cb_songs.Bind(wx.EVT_CHECKBOX, self._sync)
        self._sync()
        self.cb_ins.SetFocus()

    def _sync(self, evt=None):
        """The sub-options only apply while their category is ticked."""
        self.cb_samples.Enable(self.cb_ins.GetValue())
        on = self.cb_songs.GetValue()
        self.cb_midi.Enable(on)
        self.ch_audio.Enable(on)

    def options(self):
        return dict(instruments=self.cb_ins.GetValue(), samples=self.cb_samples.GetValue(), songs=self.cb_songs.GetValue(),
                    song_midi=self.cb_midi.GetValue(), song_audio=AUDIO_CHOICES[self.ch_audio.GetSelection()][1])


class MainFrame(wx.Frame):
    def __init__(self, paths=()):
        super().__init__(None, title="Paper Jamz Tools", size=(960, 680))
        self.docs = []
        self._sources = []          # temporary extractions from installers, removed on close
        self._wav_cache = {}
        self.export_opts = dict(DEFAULT_EXPORT)     # what "Export everything" writes; remembered while the program runs
        self._sound = None
        self._tmp = tempfile.mkdtemp(prefix="pjtools_")
        self._build_menu()
        self.CreateStatusBar()

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        # label first, then its control
        lbl_files = wx.StaticText(panel, label="&Files:")
        self.files = wx.ListBox(panel, style=wx.LB_SINGLE, name="Files")
        outer.Add(lbl_files, 0, wx.LEFT | wx.TOP, 8)
        outer.Add(self.files, 1, wx.EXPAND | wx.ALL, 8)

        self.book = wx.Notebook(panel, name="File details")
        outer.Add(self.book, 2, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # --- Details page
        pg = wx.Panel(self.book)
        s = wx.BoxSizer(wx.VERTICAL)
        lbl = wx.StaticText(pg, label="&Details:")
        self.details = wx.TextCtrl(pg, style=wx.TE_MULTILINE | wx.TE_READONLY, name="Details")
        s.Add(lbl, 0, wx.ALL, 4)
        s.Add(self.details, 1, wx.EXPAND | wx.ALL, 4)
        pg.SetSizer(s)
        self.book.AddPage(pg, "Details")

        # --- Streams page
        pg = wx.Panel(self.book)
        s = wx.BoxSizer(wx.VERTICAL)
        lbl = wx.StaticText(pg, label="Audio &streams:")
        self.streams = wx.ListBox(pg, style=wx.LB_SINGLE, name="Audio streams")
        s.Add(lbl, 0, wx.ALL, 4)
        s.Add(self.streams, 1, wx.EXPAND | wx.ALL, 4)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_play = wx.Button(pg, label="&Play")
        self.btn_stop = wx.Button(pg, label="S&top")
        self.btn_save = wx.Button(pg, label="Save &WAV...")
        self.btn_all = wx.Button(pg, label="&Export all streams...")
        for b in (self.btn_play, self.btn_stop, self.btn_save, self.btn_all):
            row.Add(b, 0, wx.ALL, 4)
        s.Add(row, 0)
        pg.SetSizer(s)
        self.book.AddPage(pg, "Audio streams")

        # --- Contents page
        pg = wx.Panel(self.book)
        s = wx.BoxSizer(wx.VERTICAL)
        lbl = wx.StaticText(pg, label="&Contents:")
        self.contents = wx.ListCtrl(pg, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, name="Contents")
        for i, (name, w) in enumerate((("Item", 120), ("Value", 260), ("Detail", 260))):
            self.contents.InsertColumn(i, name, width=w)
        s.Add(lbl, 0, wx.ALL, 4)
        s.Add(self.contents, 1, wx.EXPAND | wx.ALL, 4)
        pg.SetSizer(s)
        self.book.AddPage(pg, "Contents")

        panel.SetSizer(outer)

        self.files.Bind(wx.EVT_LISTBOX, self.on_select)
        self.streams.Bind(wx.EVT_LISTBOX_DCLICK, self.on_play)
        self.btn_play.Bind(wx.EVT_BUTTON, self.on_play)
        self.btn_stop.Bind(wx.EVT_BUTTON, self.on_stop)
        self.btn_save.Bind(wx.EVT_BUTTON, self.on_save)
        self.btn_all.Bind(wx.EVT_BUTTON, self.on_export_all)
        self.Bind(wx.EVT_CLOSE, self.on_close)

        for p in paths:
            self.add_path(p)
        self.say("Open a .pjs or .pji file or a folder with File > Open.")
        self.files.SetFocus()

    # ------------------------------------------------------------ menu
    def _build_menu(self):
        mb = wx.MenuBar()
        m = wx.Menu()
        items = [("&Open files...\tCtrl+O", self.on_open), ("Open &folder...\tCtrl+Shift+O", self.on_open_folder),
                 ("Open &installer or archive...\tCtrl+I", self.on_open_installer),
                 ("&Verify rebuild\tCtrl+R", self.on_verify), ("&Export all streams...\tCtrl+E", self.on_export_all),
                 ("Export as &SFZ...\tCtrl+Shift+E", self.on_export_sfz),
                 ("Export e&verything open...\tCtrl+B", self.on_export_everything),
                 ("&Close file\tCtrl+W", self.on_close_file)]
        for label, fn in items:
            mi = m.Append(wx.ID_ANY, label)
            self.Bind(wx.EVT_MENU, fn, mi)
        m.AppendSeparator()
        mi = m.Append(wx.ID_EXIT, "E&xit")
        self.Bind(wx.EVT_MENU, lambda e: self.Close(), mi)
        mb.Append(m, "&File")
        h = wx.Menu()
        mi = h.Append(wx.ID_ABOUT, "&About")
        self.Bind(wx.EVT_MENU, self.on_about, mi)
        mb.Append(h, "&Help")
        self.SetMenuBar(mb)

    def say(self, text):
        self.SetStatusText(text)

    # ------------------------------------------------------------ files
    def add_path(self, path):
        if os.path.isdir(path):
            n = 0
            for f in sorted(glob.glob(os.path.join(path, "**", "*.pj[sSiI]"), recursive=True)):
                n += self.add_path(f)
            return n
        if os.path.isfile(path) and not source.is_data_file(path):      # an installer or archive
            self.open_source(path)
            return 0
        try:
            doc = api.Doc(path)
        except Exception as e:  # noqa: BLE001 - show any parse problem to the user
            self.say("Could not open %s: %s" % (os.path.basename(path), e))
            return 0
        self.docs.append(doc)
        self.files.Append("%s - %s (%s)" % (os.path.basename(path), doc.title or "untitled", doc.kind))
        if self.files.GetSelection() == wx.NOT_FOUND:
            self.files.SetSelection(0)
            self.show(0)
        return 1

    def current(self):
        i = self.files.GetSelection()
        return self.docs[i] if i != wx.NOT_FOUND and i < len(self.docs) else None

    def show(self, i):
        doc = self.docs[i]
        self.details.SetValue("\n".join(doc.info))
        self.streams.Clear()
        for i2, st in enumerate(doc.streams):
            self.streams.Append("%s, %d Hz, %.2f seconds" % (st["label"], st["rate"], st["nsamples"] / st["rate"]))
        if doc.streams:
            self.streams.SetSelection(0)
        self.contents.DeleteAllItems()
        for a, b, c in doc.rows:
            idx = self.contents.InsertItem(self.contents.GetItemCount(), a)
            self.contents.SetItem(idx, 1, b)
            self.contents.SetItem(idx, 2, c)
        self.say("%s: %d audio streams" % (os.path.basename(doc.path), len(doc.streams)))

    # ------------------------------------------------------------ events
    def on_select(self, evt):
        i = self.files.GetSelection()
        if i != wx.NOT_FOUND:
            self.show(i)

    def on_open(self, evt):
        dlg = wx.FileDialog(self, "Open Paper Jamz files", wildcard=WILDCARD, style=wx.FD_OPEN | wx.FD_MULTIPLE)
        if dlg.ShowModal() == wx.ID_OK:
            n = sum(self.add_path(p) for p in dlg.GetPaths())
            self.say("Opened %d file(s)" % n)
        dlg.Destroy()

    def open_source(self, path, wait=False):
        """Open an installer or archive: its .pjs / .pji files are extracted to a temporary folder (needs 7-Zip for
        anything but .zip) in a thread so the window stays responsive."""
        def work():
            try:
                res = source.resolve([path], progress=lambda m: wx.CallAfter(self.say, m))
            except source.SourceError as e:
                wx.CallAfter(self.say, "Could not open %s: %s" % (os.path.basename(path), e))
                return
            self._sources.append(res)
            wx.CallAfter(lambda: self.say("Opened %d file(s) from %s" % (sum(self.add_path(f) for f in res.files),
                                                                        os.path.basename(path))))
        t = threading.Thread(target=work, daemon=True)
        t.start()
        if wait:
            t.join()

    def on_open_installer(self, evt):
        wild = ("Installers and archives|*.exe;*.zip;*.7z;*.dmg;*.pkg;*.msi|All files|*.*")
        dlg = wx.FileDialog(self, "Open the installer or archive", wildcard=wild, style=wx.FD_OPEN)
        if dlg.ShowModal() == wx.ID_OK:
            self.open_source(dlg.GetPath())
        dlg.Destroy()

    def on_open_folder(self, evt):
        dlg = wx.DirDialog(self, "Open a folder of Paper Jamz files")
        if dlg.ShowModal() == wx.ID_OK:
            self.say("Opened %d file(s)" % self.add_path(dlg.GetPath()))
        dlg.Destroy()

    def on_close_file(self, evt):
        i = self.files.GetSelection()
        if i == wx.NOT_FOUND:
            return
        del self.docs[i]
        self.files.Delete(i)
        self.streams.Clear()
        self.details.Clear()
        self.contents.DeleteAllItems()
        if self.docs:
            self.files.SetSelection(min(i, len(self.docs) - 1))
            self.show(self.files.GetSelection())

    def verify_current(self):
        doc = self.current()
        if not doc:
            return None
        ok = api.verify(doc.data)
        msg = "Rebuild check for %s: %s" % (os.path.basename(doc.path),
                                            "identical, byte for byte" if ok else "DIFFERENT from the original")
        self.details.AppendText("\n" + msg)
        self.say(msg)
        return ok

    def on_verify(self, evt):
        if self.verify_current() is None:
            self.say("Open a file first")

    # ------------------------------------------------------------ audio
    def wav_for(self, doc, i):
        key = (doc.path, i)
        if key not in self._wav_cache:
            self._wav_cache[key] = doc.wav(i)
        return self._wav_cache[key]

    def on_play(self, evt):
        doc, i = self.current(), self.streams.GetSelection()
        if not doc or i == wx.NOT_FOUND:
            self.say("Select an audio stream first")
            return
        key = (doc.path, i)
        if key in self._wav_cache:
            self.play_bytes(self._wav_cache[key])
            return
        self.say("Decoding audio...")
        threading.Thread(target=self._decode_and_play, args=(doc, i), daemon=True).start()

    def _decode_and_play(self, doc, i):
        data = self.wav_for(doc, i)
        wx.CallAfter(self.play_bytes, data)

    def play_bytes(self, data):
        path = os.path.join(self._tmp, "preview.wav")
        wx.adv.Sound.Stop()
        player.stop()
        self._sound = None
        with open(path, "wb") as f:
            f.write(data)
        if player.play(path):                       # winsound on Windows, afplay on macOS, paplay/aplay/ffplay on Linux
            self.say("Playing")
            return
        self._sound = wx.adv.Sound(path)            # fallback: wxWidgets' own player
        if self._sound.IsOk():
            self._sound.Play(wx.adv.SOUND_ASYNC)
            self.say("Playing")
        else:
            self.say("Could not play audio on this system; use Save WAV instead")

    def on_stop(self, evt):
        player.stop()
        wx.adv.Sound.Stop()
        self.say("Stopped")

    def save_stream(self, doc, i, path):
        st = doc.streams[i]
        wavio.write_wav(path, doc.pcm(i), st["rate"])

    def on_save(self, evt):
        doc, i = self.current(), self.streams.GetSelection()
        if not doc or i == wx.NOT_FOUND:
            return
        default = "%s_stream%02d.wav" % (os.path.splitext(os.path.basename(doc.path))[0], i)
        dlg = wx.FileDialog(self, "Save stream as WAV", defaultFile=default, wildcard="WAV files (*.wav)|*.wav",
                            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
        if dlg.ShowModal() == wx.ID_OK:
            self.say("Saving...")
            self.save_stream(doc, i, dlg.GetPath())
            self.say("Saved %s" % dlg.GetPath())
        dlg.Destroy()

    def on_export_all(self, evt):
        doc = self.current()
        if not doc:
            self.say("Open a file first")
            return
        fd = wx.SingleChoiceDialog(self, "Format for the exported streams:", "Export all streams",
                                   ["FLAC (lossless, smaller files)", "WAV (lossless, larger files)"])
        fd.SetSelection(0 if self.export_opts["song_audio"] != "wav" else 1)
        ok = fd.ShowModal() == wx.ID_OK
        fmt = ("flac", "wav")[fd.GetSelection()]
        fd.Destroy()
        if not ok:
            return
        dlg = wx.DirDialog(self, "Choose a folder for the %s files" % fmt.upper())
        if dlg.ShowModal() == wx.ID_OK:
            self.say("Exporting %d streams..." % len(doc.streams))
            paths = doc.export_all(dlg.GetPath(), fmt)
            self.say("Exported %d %s files to %s" % (len(paths), fmt.upper(), dlg.GetPath()))
        dlg.Destroy()

    def export_sfz_current(self, outdir):
        doc = self.current()
        if not doc or doc.kind not in ("PJIG", "PJID"):
            self.say("Select an instrument (.pji) to export as SFZ")
            return None
        from . import sfz
        self.say("Exporting %s as SFZ..." % os.path.basename(doc.path))
        path, regions, nsamples = sfz.export_sfz(doc.path, outdir)
        self.say("Wrote %s: %d regions, %d samples" % (os.path.basename(path), regions, nsamples))
        return path

    def on_export_sfz(self, evt):
        dlg = wx.DirDialog(self, "Choose a folder for the SFZ file and its samples")
        if dlg.ShowModal() == wx.ID_OK:
            self.export_sfz_current(dlg.GetPath())
        dlg.Destroy()

    def on_export_everything(self, evt):
        if not self.docs:
            self.say("Open some files or a folder first")
            return
        od = ExportOptionsDialog(self, self.export_opts)
        ok = od.ShowModal() == wx.ID_OK
        opts = od.options()
        od.Destroy()
        if not ok:
            return
        if not (opts["instruments"] or (opts["songs"] and (opts["song_midi"] or opts["song_audio"] != "none"))):
            self.say("Nothing is selected to export")
            return
        self.export_opts = opts
        dlg = wx.DirDialog(self, "Choose a folder; songs and instruments folders are created inside it")
        if dlg.ShowModal() == wx.ID_OK:
            self.export_everything(dlg.GetPath())
        dlg.Destroy()

    def export_everything(self, outdir, wait=False, opts=None):
        """Run the batch export in a thread so the window stays responsive; progress goes to the status bar.
        opts: the choices from ExportOptionsDialog (default: the ones last used)."""
        from . import export
        paths = [d.path for d in self.docs]
        opts = dict(self.export_opts if opts is None else opts)

        def work():
            try:
                lines = export.export_all(paths, outdir, progress=lambda m: wx.CallAfter(self.say, "Exporting " + m), **opts)
                wx.CallAfter(self.say, "Exported %d items to %s" % (len(lines), outdir))
            except Exception as e:  # noqa: BLE001 - report any failure to the user
                wx.CallAfter(self.say, "Export failed: %s" % e)
        t = threading.Thread(target=work, daemon=True)
        t.start()
        if wait:
            t.join()

    def on_about(self, evt):
        wx.MessageBox("Paper Jamz Tools\nReverse-engineered tools for WowWee Paper Jamz Pro song and "
                      "instrument files.\nNot affiliated with WowWee.", "About", wx.OK | wx.ICON_INFORMATION, self)

    def on_close(self, evt):
        player.stop()
        wx.adv.Sound.Stop()
        for r in self._sources:
            r.cleanup()
        evt.Skip()


def main(paths=()):
    app = wx.App(False)
    frame = MainFrame(paths)
    frame.Show()
    app.MainLoop()


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
