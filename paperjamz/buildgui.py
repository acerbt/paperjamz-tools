"""wxPython window for the song builder: choose the song and audio, hear the chart's timing against the audio, line the audio up,
then build the .pjs.

Screen-reader friendly: every label is created immediately before its control (the order accessibility labels attach in), what
the builder reports goes into the "Report and messages" box, and everything can be done from the keyboard.  The logic is in
``builder`` (no window needed); this file only gathers the settings and shows the results.
"""
import os

import wx

from . import builder

SOURCES = ["MIDI file", "Chord chart text file", "Beat times text file", "Constant tempo only"]
CUES = ["auto", "none", "grid", "onsets", "cc", "rb"]
DIFFS = ["expert", "hard", "medium", "easy"]
WHICH = ["strums", "gems", "chords"]
STRUMS = ["auto", "cues", "chords", "beats", "eighths"]
NUDGES = (("Audio &earlier by 1 second", -1.0), ("Audio earlier by &100 milliseconds", -0.1), ("Audio earlier by 1&0 milliseconds", -0.01),
          ("Audio later by 10 &milliseconds", 0.01), ("Audio later by 10&0 milliseconds", 0.1), ("Audio &later by 1 second", 1.0))


def split_list(text):
    return [x.strip() for x in text.replace("\n", ",").split(",") if x.strip()]


class Player:
    """Plays a preview and can stop it: sounddevice when installed, else the system's own WAV playback."""

    def __init__(self):
        self.sd = None
        try:
            import sounddevice
            self.sd = sounddevice
        except Exception:
            pass
        self._snd = None

    def play(self, samples, rate):
        self.stop()
        if self.sd is not None:
            try:
                self.sd.play(samples, rate)
                return "playing"
            except Exception as e:
                msg = "sounddevice could not play (%s); trying the system player" % e
        else:
            msg = "playing with the system player"
        import wx.adv
        self._snd = wx.adv.Sound()
        if not self._snd.CreateFromData(builder.wav_file_bytes(samples, rate)):
            raise builder.BuilderError("this computer could not play the preview; use Save preview as WAV instead")
        self._snd.Play(wx.adv.SOUND_ASYNC)
        return msg

    def stop(self):
        if self.sd is not None:
            try:
                self.sd.stop()
            except Exception:
                pass
        if self._snd is not None:
            try:
                import wx.adv
                wx.adv.Sound.Stop()
            except Exception:
                pass


class BuildFrame(wx.Frame):
    def __init__(self, audio="", midi=""):
        super().__init__(None, title="Paper Jamz song builder", size=(980, 820))
        self.session = None
        self.player = Player()
        self.CreateStatusBar()
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        self.book = wx.Notebook(panel, name="Settings")
        outer.Add(self.book, 1, wx.EXPAND | wx.ALL, 6)

        # ------------------------------------------------------------ song
        pg, sz = self._page("Song")
        self.role = self._row(pg, sz, "&Instrument the song is for:", lambda: wx.Choice(pg, choices=["guitar", "drums"], name="Instrument"))
        self.role.SetSelection(0)
        self.source = self._row(pg, sz, "&Where the music comes from:", lambda: wx.Choice(pg, choices=SOURCES, name="Source type"))
        self.source.SetSelection(0)
        self.src_file = self._row(pg, sz, "Music &file (MIDI, chord chart or beat times):", lambda: wx.TextCtrl(pg, value=midi, name="Music file"))
        self._browse(pg, sz, "Browse for music file...", self.src_file, "MIDI, text|*.mid;*.midi;*.rmi;*.txt;*.chart|All files|*.*")
        self.bpm = self._row(pg, sz, "&Tempo in beats per minute (chord chart default 120; needed for constant tempo):",
                             lambda: wx.TextCtrl(pg, name="Tempo"))
        self.key = self._row(pg, sz, "&Key (auto, none, or a key such as Am or F#):", lambda: wx.TextCtrl(pg, value="auto", name="Key"))
        self.title = self._row(pg, sz, "Song &title:", lambda: wx.TextCtrl(pg, name="Title"))
        self.artist = self._row(pg, sz, "Song a&rtist:", lambda: wx.TextCtrl(pg, name="Artist"))

        # ------------------------------------------------------------ chords and cues
        pg, sz = self._page("Chords and cues")
        self.chords = self._row(pg, sz, "&Chords from (track such as 2 or 2/1, several separated by commas; the word text or pro; empty = automatic):",
                                lambda: wx.TextCtrl(pg, name="Chords from"))
        self.rhythm = self._row(pg, sz, "&Strum cues from the note onsets of (track, empty = none):", lambda: wx.TextCtrl(pg, name="Rhythm source"))
        self.cues = self._row(pg, sz, "Strum c&ues:", lambda: wx.Choice(pg, choices=CUES, name="Cues"))
        self.cues.SetSelection(0)
        self.rb_track = self._row(pg, sz, "Rock Band chart &track (name or number, empty = default):", lambda: wx.TextCtrl(pg, name="Rock Band track"))
        self.diff = self._row(pg, sz, "Chart &difficulty:", lambda: wx.Choice(pg, choices=DIFFS, name="Difficulty"))
        self.diff.SetSelection(0)
        self.which = self._row(pg, sz, "Which Rock Band &gems become cues:", lambda: wx.Choice(pg, choices=WHICH, name="Which gems"))
        self.which.SetSelection(0)
        self.cue_every = self._row(pg, sz, "Beats between cues for grid cues and &charts:", lambda: self._spin(pg, 2.0, 0.25, 64, 0.25, 2, "Beats between cues"))
        self.step = self._row(pg, sz, "Chord detection ce&ll in quarter notes:", lambda: self._spin(pg, 1.0, 0.25, 16, 0.25, 2, "Chord cell"))
        self.offset = self._row(pg, sz, "Chart o&ffset in seconds (moves chords and cues later; negative = earlier):",
                                lambda: self._spin(pg, 0.0, -60, 60, 0.01, 3, "Chart offset"))
        self.edit = self._row(pg, sz, "Edit &file to apply (from Save edit file; empty = none):", lambda: wx.TextCtrl(pg, name="Edit file"))
        self._browse(pg, sz, "Browse for edit file...", self.edit, "Text|*.txt|All files|*.*")

        # ------------------------------------------------------------ audio
        pg, sz = self._page("Audio")
        self.audio = self._row(pg, sz, "&Audio file (any format if ffmpeg is installed, else 16-bit WAV; with guitar-only audio this is the backing without guitar):",
                               lambda: wx.TextCtrl(pg, value=audio, name="Audio file"))
        self._browse(pg, sz, "Browse for audio file...", self.audio, "Audio|*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.aac;*.aif;*.aiff|All files|*.*")
        self.gaudio = self._row(pg, sz, "&Guitar-only audio files for Perfect Play, one per line; add @1:00-2:00 for stretches (optional):",
                                lambda: wx.TextCtrl(pg, style=wx.TE_MULTILINE, size=(-1, 70), name="Guitar-only audio"), expand_height=False)
        self.reference = self._row(pg, sz, "&Reference recording the chart was made against (for measuring the offset):",
                                   lambda: wx.TextCtrl(pg, name="Reference recording"))
        self._browse(pg, sz, "Browse for reference recording...", self.reference, "Audio|*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.aac|All files|*.*")
        self.btn_measure = wx.Button(pg, label="&Measure audio offset against the reference")
        sz.Add(self.btn_measure, 0, wx.ALL, 8)

        # ------------------------------------------------------------ preview and align
        pg, sz = self._page("Preview and align")
        self.audio_off = self._row(pg, sz, "Audio &offset in seconds (positive puts silence in front of the audio, negative cuts from its start):",
                                   lambda: self._spin(pg, 0.0, -60, 60, 0.001, 3, "Audio offset"))
        nudges = wx.BoxSizer(wx.HORIZONTAL)
        self.nudge_btns = []
        for label, delta in NUDGES:
            b = wx.Button(pg, label=label)
            b.delta = delta
            nudges.Add(b, 0, wx.RIGHT, 4)
            self.nudge_btns.append(b)
        self.btn_zero = wx.Button(pg, label="&Reset audio offset to zero")
        nudges.Add(self.btn_zero, 0)
        sz.Add(nudges, 0, wx.ALL, 6)
        self.chk_beat = self._row(pg, sz, "", lambda: wx.CheckBox(pg, label="Hear &beat clicks (the first beat of each bar is higher)", name="Beat clicks"), with_label=False)
        self.chk_strum = self._row(pg, sz, "", lambda: wx.CheckBox(pg, label="Hear &strums (a plucked tone at each strum cue)", name="Strums"), with_label=False)
        self.chk_chord = self._row(pg, sz, "", lambda: wx.CheckBox(pg, label="Hear chord &changes (a low tone)", name="Chord changes"), with_label=False)
        self.chk_split = self._row(pg, sz, "", lambda: wx.CheckBox(pg, label="Audio in the &left ear and the chart's marks in the right ear", name="Split ears"), with_label=False)
        self.chk_strum.SetValue(True)
        self.chk_split.SetValue(True)
        self.instrument = self._row(pg, sz, "Guitar &instrument file for the real guitar sound instead of strum ticks (optional):",
                                    lambda: wx.TextCtrl(pg, name="Guitar instrument"))
        self._browse(pg, sz, "Browse for instrument file...", self.instrument, "Instrument|*.pji|All files|*.*")
        self.audio_level = self._row(pg, sz, "Audio le&vel (0 to 1):", lambda: self._spin(pg, 0.8, 0, 1, 0.05, 2, "Audio level"))
        self.mark_level = self._row(pg, sz, "Level of the chart's mar&ks (0 to 1):", lambda: self._spin(pg, 0.7, 0, 1, 0.05, 2, "Marks level"))
        self.start = self._row(pg, sz, "Start at (&seconds into the song):", lambda: self._spin(pg, 0.0, 0, 3600, 1.0, 2, "Start"))
        self.length = self._row(pg, sz, "Play for how many seconds (&0 = to the end):", lambda: self._spin(pg, 20.0, 0, 3600, 1.0, 1, "Length"))
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_play = wx.Button(pg, label="&Play preview")
        self.btn_stop = wx.Button(pg, label="S&top")
        self.btn_save_wav = wx.Button(pg, label="Save preview as &WAV...")
        for b in (self.btn_play, self.btn_stop, self.btn_save_wav):
            row.Add(b, 0, wx.RIGHT, 8)
        sz.Add(row, 0, wx.ALL, 8)

        # ------------------------------------------------------------ build
        pg, sz = self._page("Build")
        self.out = self._row(pg, sz, "&Write the song to (.pjs):", lambda: wx.TextCtrl(pg, name="Output file"))
        b = wx.Button(pg, label="Browse for output file...")
        b.Bind(wx.EVT_BUTTON, self.on_browse_out)
        sz.Add(b, 0, wx.LEFT | wx.TOP, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_report = wx.Button(pg, label="&Read the song (report only)")
        self.btn_edit = wx.Button(pg, label="Save an &edit file...")
        self.btn_build = wx.Button(pg, label="&Build the song")
        for x in (self.btn_report, self.btn_edit, self.btn_build):
            row.Add(x, 0, wx.RIGHT, 8)
        sz.Add(row, 0, wx.ALL, 8)

        # ------------------------------------------------------------ report
        lbl = wx.StaticText(panel, label="Report and &messages:")
        self.report = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 200), name="Report and messages")
        outer.Add(lbl, 0, wx.LEFT, 8)
        outer.Add(self.report, 0, wx.EXPAND | wx.ALL, 6)
        panel.SetSizer(outer)

        self.role.Bind(wx.EVT_CHOICE, self.on_role)
        self.btn_play.Bind(wx.EVT_BUTTON, self.on_play)
        self.btn_stop.Bind(wx.EVT_BUTTON, lambda e: (self.player.stop(), self.say("stopped")))
        self.btn_save_wav.Bind(wx.EVT_BUTTON, self.on_save_wav)
        self.btn_measure.Bind(wx.EVT_BUTTON, self.on_measure)
        self.btn_zero.Bind(wx.EVT_BUTTON, lambda e: self.set_audio_offset(0.0))
        for b in self.nudge_btns:
            b.Bind(wx.EVT_BUTTON, self.on_nudge)
        self.btn_report.Bind(wx.EVT_BUTTON, self.on_report)
        self.btn_edit.Bind(wx.EVT_BUTTON, self.on_save_edit)
        self.btn_build.Bind(wx.EVT_BUTTON, self.on_build)
        self.on_role(None)
        self.say("Choose the instrument, the music and the audio, then use Preview and align to hear the chart's timing against the audio.")

    # ---------------------------------------------------------------- layout helpers
    def _page(self, name):
        pg = wx.ScrolledWindow(self.book, style=wx.VSCROLL)
        pg.SetScrollRate(0, 12)
        sz = wx.BoxSizer(wx.VERTICAL)
        pg.SetSizer(sz)
        self.book.AddPage(pg, name)
        return pg, sz

    def _row(self, parent, sizer, label, factory, with_label=True, expand_height=False):
        """Label first, then its control: that is the order screen readers pair them in."""
        if with_label:
            sizer.Add(wx.StaticText(parent, label=label), 0, wx.LEFT | wx.TOP, 8)
        ctrl = factory()
        sizer.Add(ctrl, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        return ctrl

    def _spin(self, parent, value, lo, hi, inc, digits, name):
        c = wx.SpinCtrlDouble(parent, value=str(value), min=lo, max=hi, inc=inc, name=name)
        c.SetDigits(digits)
        c.SetValue(value)
        return c

    def _browse(self, parent, sizer, label, target, wildcard):
        b = wx.Button(parent, label=label)
        sizer.Add(b, 0, wx.LEFT | wx.TOP, 8)

        def pick(_):
            with wx.FileDialog(self, label.rstrip("."), wildcard=wildcard, style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as d:
                if d.ShowModal() == wx.ID_OK:
                    target.SetValue(d.GetPath())
        b.Bind(wx.EVT_BUTTON, pick)
        return b

    def say(self, text):
        self.report.SetValue(text)
        self.SetStatusText(text.splitlines()[0][:200] if text else "")

    # ---------------------------------------------------------------- settings -> Options
    def collect(self, for_build=False):
        src = self.source.GetSelection()
        f = self.src_file.GetValue().strip()
        bpm = self.bpm.GetValue().strip()
        try:
            bpm_v = float(bpm) if bpm else None
        except ValueError:
            raise builder.BuilderError("the tempo %r is not a number" % bpm)
        if src == 3 and not bpm_v:
            raise builder.BuilderError("constant tempo needs the tempo in beats per minute")
        if src != 3 and not f:
            raise builder.BuilderError("choose the music file (%s)" % SOURCES[src].lower())
        chords = split_list(self.chords.GetValue()) or None
        rhythm = split_list(self.rhythm.GetValue()) or None
        a = self.audio.GetValue().strip()
        audio = [a] if a else None
        guitar = [x.strip() for x in self.gaudio.GetValue().splitlines() if x.strip()] or None
        o = builder.Options(
            role=self.role.GetStringSelection(), midi=f if src == 0 else None, chart=f if src == 1 else None,
            beats=f if src == 2 else None, bpm=bpm_v, chords=chords, rhythm=rhythm, key=self.key.GetValue().strip() or "auto",
            cues=CUES[self.cues.GetSelection()], rb_track=self.rb_track.GetValue().strip() or None,
            difficulty=DIFFS[self.diff.GetSelection()], rb_which=WHICH[self.which.GetSelection()],
            offset=self.offset.GetValue(), cue_every=self.cue_every.GetValue(), step=self.step.GetValue(),
            edit=self.edit.GetValue().strip() or None, audio=audio, guitar_audio=guitar, audio_offset=self.audio_off.GetValue(),
            title=self.title.GetValue().strip() or None, artist=self.artist.GetValue().strip() or None)
        if for_build:
            out = self.out.GetValue().strip()
            if not out:
                raise builder.BuilderError("choose where to write the song (Build page)")
            o.out = out
        return o

    def get_session(self):
        o = self.collect()
        self.session = builder.prepare(o, self.session)
        return self.session

    def set_audio_offset(self, v):
        self.audio_off.SetValue(round(v, 3))
        self.say("Audio offset is now %+.3f seconds." % self.audio_off.GetValue())

    # ---------------------------------------------------------------- events
    def on_role(self, _):
        drums = self.role.GetStringSelection() == "drums"
        self.chk_beat.SetValue(drums)
        self.chk_strum.SetValue(not drums)
        self.chk_chord.SetValue(False)

    def on_nudge(self, evt):
        self.set_audio_offset(self.audio_off.GetValue() + evt.GetEventObject().delta)

    def kinds(self):
        return tuple(k for k, c in (("beat", self.chk_beat), ("strum", self.chk_strum), ("chord", self.chk_chord)) if c.GetValue())

    def render(self):
        s = self.get_session()
        if s.audio is None:
            raise builder.BuilderError("choose the audio first (Audio page)")
        length = self.length.GetValue() or None
        inst = self.instrument.GetValue().strip() or None
        if inst and s.role != "guitar":
            inst = None
        return builder.render(s, self.audio_off.GetValue(), self.start.GetValue(), length, self.kinds(),
                              self.audio_level.GetValue(), self.mark_level.GetValue(), self.chk_split.GetValue(), inst), s

    def on_play(self, _):
        try:
            with wx.BusyCursor():
                (x, rate), s = self.render()
                how = self.player.play(x, rate)
        except (builder.BuilderError, OSError) as e:
            self.say("Cannot play: %s" % e)
            return
        lines = ["Playing %.1f s from %.1f s with the audio %+.3f s (%s)." % (len(x) / rate, self.start.GetValue(), self.audio_off.GetValue(), how)]
        lines += ["Heard: %s." % (", ".join(self.kinds()) or "the audio only")]
        lines += s.problems
        self.say("\n".join(lines))

    def on_save_wav(self, _):
        try:
            (x, rate), _s = self.render()
        except (builder.BuilderError, OSError) as e:
            self.say("Cannot make the preview: %s" % e)
            return
        with wx.FileDialog(self, "Save preview as WAV", wildcard="WAV|*.wav", style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            with open(d.GetPath(), "wb") as f:
                f.write(builder.wav_file_bytes(x, rate))
            self.say("Saved %.1f s to %s" % (len(x) / rate, d.GetPath()))

    def on_measure(self, _):
        ref = self.reference.GetValue().strip()
        if not ref:
            self.say("Choose the reference recording first (Audio page).")
            return
        try:
            with wx.BusyCursor():
                off, text = builder.measure_offset(ref, self.audio.GetValue().strip() or None)
        except builder.BuilderError as e:
            self.say("Could not measure the offset:\n%s" % e)
            return
        self.set_audio_offset(off)
        self.say("Audio offset set to %+.3f seconds.\n%s\nPlay a preview to check it by ear." % (self.audio_off.GetValue(), text))

    def on_report(self, _):
        self._run(None)

    def on_build(self, _):
        try:
            o = self.collect(for_build=True)
        except builder.BuilderError as e:
            self.say("Cannot build: %s" % e)
            return
        self._run(o)

    def on_save_edit(self, _):
        with wx.FileDialog(self, "Save edit file", wildcard="Text|*.txt", style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            path = d.GetPath()
        try:
            o = self.collect()
            o.save_edit = path
        except builder.BuilderError as e:
            self.say("Cannot save: %s" % e)
            return
        self._run(o)

    def on_browse_out(self, _):
        with wx.FileDialog(self, "Write the song to", wildcard="Paper Jamz song|*.pjs", style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as d:
            if d.ShowModal() == wx.ID_OK:
                self.out.SetValue(d.GetPath())

    def _run(self, o):
        try:
            o = o or self.collect()
        except builder.BuilderError as e:
            self.say("Cannot read the song: %s" % e)
            return
        with wx.BusyCursor():
            code, text = builder.build(o)
        self.say(("Done.\n" if code == 0 and o.out else "") + text + ("\n(finished with problems, see above)" if code else ""))


def main(audio="", midi=""):
    app = wx.App()
    BuildFrame(audio, midi).Show()
    app.MainLoop()
