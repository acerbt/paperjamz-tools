"""wxPython song editor: a menu bar and keys, an event list, and a playhead that moves like a DAW's.

Everything is a command in ``editor.COMMANDS`` (menu item, key, help); the list shows the strum cues, chords and played stretches
in time order; the playhead moves by beat, bar, event or time and plays from where it is.  Labels come immediately before their
controls (the order screen readers pair them in).  What the editor says is added to the "Messages" box and the status bar, and
is spoken through accessible_output2 when that is installed.
"""
import os
import tempfile
import time

import wx

from . import builder, compose, editor as E
from .buildgui import Player

PLAY_LIMIT = 900.0


def _speaker():
    try:
        from accessible_output2 import outputs
        return outputs.auto.Auto()
    except Exception:
        return None


KEYNAMES = {"Left": wx.WXK_LEFT, "Right": wx.WXK_RIGHT, "Up": wx.WXK_UP, "Down": wx.WXK_DOWN, "PageUp": wx.WXK_PAGEUP,
            "PageDown": wx.WXK_PAGEDOWN, "Home": wx.WXK_HOME, "End": wx.WXK_END, "Space": wx.WXK_SPACE, "Insert": wx.WXK_INSERT,
            "Delete": wx.WXK_DELETE, "Enter": wx.WXK_RETURN, "Num4": wx.WXK_NUMPAD4, "Num6": wx.WXK_NUMPAD6}
def hooked(acc):
    """Keys the window catches itself (before the focused control sees them): everything without Ctrl except the F keys.  Ctrl
    combinations and F keys are ordinary menu accelerators.  This is what lets Left, Right, letters and the numpad work from the list."""
    if not acc:
        return False
    parts = acc.split("+")
    last = parts[-1]
    return "Ctrl" not in parts[:-1] and not (last.startswith("F") and last[1:].isdigit())


def parse_key(acc):
    """'Ctrl+Shift+Left' -> (ctrl, alt, shift, wx key code)."""
    parts = acc.split("+") if not acc.endswith("+") else acc[:-1].split("+") + ["+"]
    mods = set(parts[:-1])
    k = parts[-1]
    if k in KEYNAMES:
        code = KEYNAMES[k]
    elif len(k) == 1:
        code = ord(k.upper())
    elif k.startswith("F") and k[1:].isdigit():
        code = wx.WXK_F1 + int(k[1:]) - 1
    else:
        raise ValueError("cannot read the key %r" % acc)
    return ("Ctrl" in mods, "Alt" in mods, "Shift" in mods, code)


class SettingsDialog(wx.Dialog):
    """The few things a song needs before it can be edited."""

    def __init__(self, parent, o=None):
        super().__init__(parent, title="Song settings", size=(760, 640))
        o = o or builder.Options()
        sz = wx.BoxSizer(wx.VERTICAL)

        def row(label, factory):
            sz.Add(wx.StaticText(self, label=label), 0, wx.LEFT | wx.TOP, 8)
            c = factory()
            sz.Add(c, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
            return c

        def browse(label, target, wildcard):
            b = wx.Button(self, label=label)
            sz.Add(b, 0, wx.LEFT | wx.TOP, 8)

            def pick(_):
                with wx.FileDialog(self, label.rstrip("."), wildcard=wildcard, style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as d:
                    if d.ShowModal() == wx.ID_OK:
                        target.SetValue(d.GetPath())
            b.Bind(wx.EVT_BUTTON, pick)

        self.role = row("&Instrument the song is for:", lambda: wx.Choice(self, choices=["guitar", "drums"], name="Instrument"))
        self.role.SetSelection(1 if o.role == "drums" else 0)
        self.source = row("&Where the music comes from:", lambda: wx.Choice(self, choices=["MIDI file", "Chord chart text file", "Beat times text file", "Constant tempo only"], name="Source type"))
        self.source.SetSelection(0 if o.midi else 1 if o.chart else 2 if o.beats else 3 if o.bpm else 0)
        self.file = row("Music &file:", lambda: wx.TextCtrl(self, value=o.midi or o.chart or o.beats or "", name="Music file"))
        browse("Browse for music file...", self.file, "MIDI, text|*.mid;*.midi;*.rmi;*.txt;*.chart|All files|*.*")
        self.bpm = row("&Tempo in beats per minute (chord chart default 120; needed for constant tempo):",
                       lambda: wx.TextCtrl(self, value="" if not o.bpm else str(o.bpm), name="Tempo"))
        self.audio = row("&Audio file:", lambda: wx.TextCtrl(self, value=(o.audio or [""])[0], name="Audio file"))
        browse("Browse for audio file...", self.audio, "Audio|*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.aac;*.aif;*.aiff|All files|*.*")
        self.guitar = row("&Guitar-only audio files, one per line (optional; needed for played stretches):",
                          lambda: wx.TextCtrl(self, value="\n".join(o.guitar_audio or []), style=wx.TE_MULTILINE, size=(-1, 60), name="Guitar-only audio"))
        self.inst = row("Guitar &instrument file for the real guitar sound (optional):", lambda: wx.TextCtrl(self, value=o.instrument or "", name="Guitar instrument"))
        browse("Browse for instrument file...", self.inst, "Instrument|*.pji|All files|*.*")
        self.chords = row("&Chords from (track such as 2 or 2/1, the word text or pro; empty = automatic):", lambda: wx.TextCtrl(self, value=",".join(o.chords or []), name="Chords from"))
        self.reference = row("&Reference recording the chart was made against (optional):", lambda: wx.TextCtrl(self, name="Reference recording"))
        browse("Browse for reference recording...", self.reference, "Audio|*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.aac|All files|*.*")
        self._base = o
        sz.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizer(sz)

    def options(self):
        src = self.source.GetSelection()
        f = self.file.GetValue().strip()
        bpm = self.bpm.GetValue().strip()
        try:
            bpm_v = float(bpm) if bpm else None
        except ValueError:
            raise builder.BuilderError("the tempo %r is not a number" % bpm)
        if src == 3 and not bpm_v:
            raise builder.BuilderError("constant tempo needs the tempo in beats per minute")
        if src != 3 and not f:
            raise builder.BuilderError("choose the music file")
        a = self.audio.GetValue().strip()
        return builder.copy(self._base, role=self.role.GetStringSelection(), midi=f if src == 0 else None,
                            chart=f if src == 1 else None, beats=f if src == 2 else None, bpm=bpm_v, audio=[a] if a else None,
                            guitar_audio=[x.strip() for x in self.guitar.GetValue().splitlines() if x.strip()] or None,
                            instrument=self.inst.GetValue().strip() or None,
                            chords=[x.strip() for x in self.chords.GetValue().split(",") if x.strip()] or None)


class PropsDialog(wx.Dialog):
    """Properties of one event: its time in the format you choose, and for a chord its root and type."""

    def __init__(self, parent, ed, item):
        super().__init__(parent, title="%s properties" % E.KIND_NAMES[item.kind], size=(560, 380))
        self.ed, self.item = ed, item
        self.fmts = list(E.TIME_FORMATS)
        self.fmt = 0
        sz = wx.BoxSizer(wx.VERTICAL)

        def row(label, factory):
            sz.Add(wx.StaticText(self, label=label), 0, wx.LEFT | wx.TOP, 8)
            c = factory()
            sz.Add(c, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
            return c

        self.format = row("Time &format:", lambda: wx.Choice(self, choices=[E.TIME_FORMATS[f][0] for f in self.fmts], name="Time format"))
        self.format.SetSelection(0)
        self.time = row("&Time (like %s):" % E.TIME_FORMATS[self.fmts[0]][1], lambda: wx.TextCtrl(self, value=ed.format_time(item.t, self.fmts[0]), name="Time"))
        self.root = self.kind = None
        if item.kind == "chord":
            c = ed.score.chords[item.index]
            self.root = row("&Root (the key of the chord; open string to fret 14):", lambda: wx.Choice(
                self, choices=[E.row_pitch_name(r) + (" open string" if r == E.CHORD_ROWS[0] else " fret %d" % E.row_fret(r)) for r in E.CHORD_ROWS], name="Root"))
            self.root.SetSelection(E.CHORD_ROWS.index(E.chord_row(c)) if E.chord_row(c) in E.CHORD_ROWS else 0)
            self.kind = row("Chord &type:", lambda: wx.Choice(self, choices=list(E.QUALITIES), name="Chord type"))
            self.kind.SetSelection(E.QUALITIES.index(c.quality))
            if c.approx:
                sz.Add(wx.StaticText(self, label="The source had %s here; the nearest %s chord is used." % (c.label or "another chord", c.quality)), 0, wx.ALL, 8)
        sz.Add(self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        self.SetSizer(sz)
        self.format.Bind(wx.EVT_CHOICE, self.on_format)

    def on_format(self, _):
        """Show the same time in the newly chosen format (the typed text is read in the format it was shown in)."""
        try:
            t = self.ed.parse_time(self.time.GetValue(), self.fmts[self.fmt])
        except E.EditorError:
            t = self.item.t
        self.fmt = self.format.GetSelection()
        self.time.SetValue(self.ed.format_time(t, self.fmts[self.fmt]))

    def values(self):
        """-> (time seconds, root row or None, type or None); raises EditorError for a time that cannot be read."""
        t = self.ed.parse_time(self.time.GetValue(), self.fmts[self.fmt])
        return (t, E.CHORD_ROWS[self.root.GetSelection()] if self.root else None, E.QUALITIES[self.kind.GetSelection()] if self.kind else None)


class EditorFrame(wx.Frame):
    def __init__(self, opts=None):
        super().__init__(None, title="Paper Jamz song editor", size=(980, 700))
        self.ed = None
        self.player = Player()
        self.speaker = _speaker()
        self.reference = ""
        self.edit_path = None
        self.playing = None                       # (monotonic start, playhead start, seconds) while a preview plays
        self.tap_latency = 0.0
        self.pending_play = None
        self.checks = {"t_beat": False, "t_strum": True, "t_chord": False, "t_split": True}
        self.CreateStatusBar()
        self._menus()
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(wx.StaticText(panel, label="&Events (strum cues, chords, played stretches; the playhead follows the selection):"), 0, wx.LEFT | wx.TOP, 8)
        self.list = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, name="Events")
        for i, (name, w) in enumerate((("Time", 110), ("Bar and beat", 150), ("Event", 190), ("Detail", 300))):
            self.list.InsertColumn(i, name, width=w)
        outer.Add(self.list, 1, wx.EXPAND | wx.ALL, 6)
        self.fields = {}
        for key, label in (("pos", "&Playhead:"), ("chord", "Chord in &effect at the playhead (and the song's key):"),
                           ("brush", "Chord to &insert (Alt+Up and Alt+Down change the root, Q the type; I inserts it):")):
            outer.Add(wx.StaticText(panel, label=label), 0, wx.LEFT, 8)
            f = wx.TextCtrl(panel, style=wx.TE_READONLY, name=label.replace("&", "").strip(":").split(" (")[0])
            outer.Add(f, 0, wx.EXPAND | wx.ALL, 4)
            self.fields[key] = f
        outer.Add(wx.StaticText(panel, label="&Messages (also spoken when accessible_output2 is installed):"), 0, wx.LEFT, 8)
        self.msg = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 130), name="Messages")
        outer.Add(self.msg, 0, wx.EXPAND | wx.ALL, 6)
        panel.SetSizer(outer)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.on_select)
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer, self.timer)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.items = []
        if opts is not None:
            self.load(opts)
        else:
            self.say("No song yet. Press Ctrl+Shift+O to choose the music and the audio; F1 lists every key.")
            wx.CallAfter(self.cmd_settings)

    # ---------------------------------------------------------------- menus from the command list
    def _menus(self):
        bar = wx.MenuBar()
        menus = {}
        self.ids = {}
        for name, menu, label, acc, hlp in E.COMMANDS:
            if menu not in menus:
                menus[menu] = wx.Menu()
            check = name in ("t_beat", "t_strum", "t_chord", "t_split")
            if hooked(acc):
                text = "%s (%s)" % (label, " or ".join(E.all_keys(name, acc)))    # handled by the window's key hook, not a menu accelerator
            else:
                text = label + ("\t" + acc if acc else "")
            item = menus[menu].Append(wx.ID_ANY, text, hlp, wx.ITEM_CHECK if check else wx.ITEM_NORMAL)
            if check:
                item.Check(name in ("t_strum", "t_split"))
            self.ids[item.GetId()] = name
            self.Bind(wx.EVT_MENU, self.on_menu, item)
        for m in ("File", "Edit", "Play", "Go", "Audio", "View", "Help"):
            if m in menus:
                bar.Append(menus[m], "P&layback" if m == "Play" else "&" + m)       # Alt+P is a key, so the menu cannot use P
        self.SetMenuBar(bar)
        self.menubar = bar
        self.keymap = {parse_key(k): name for name, _m, _l, acc, _h in E.COMMANDS for k in E.all_keys(name, acc) if hooked(k)}
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key)

    def key_command(self, code, ctrl=False, alt=False, shift=False):
        """The command a plain key runs, or None."""
        return self.keymap.get((ctrl, alt, shift, code))

    def on_key(self, evt):
        name = self.key_command(evt.GetKeyCode(), evt.ControlDown(), evt.AltDown(), evt.ShiftDown())
        focus = wx.Window.FindFocus()
        if name and focus is not getattr(self, "msg", None):          # in the Messages box the arrows read the text
            self.cmd(name)
            return
        evt.Skip()

    def on_menu(self, evt):
        name = self.ids.get(evt.GetId())
        if name:
            self.cmd(name, evt)

    def cmd(self, name, evt=None):
        """Run a command by name (the menu calls this; so can a test).  Errors are said, not raised."""
        h = getattr(self, "cmd_" + name, None)
        if h is None and not name.startswith("t_"):
            self.say("%s is not available" % name)
            return
        try:
            if name.startswith("t_"):
                self.checks[name] = evt.IsChecked() if evt is not None and hasattr(evt, "IsChecked") else not self.checks[name]
                self.say("%s %s" % (dict(t_beat="Beat clicks", t_strum="Strum ticks", t_chord="Chord changes", t_split="Split ears")[name], "on" if self.checks[name] else "off"))
                return
            if self.ed is None and name not in ("settings", "open_edit", "quit", "keys"):
                self.say("Open a song first (Ctrl+Shift+O).")
                return
            h()
        except (E.EditorError, builder.BuilderError, compose.ComposeError, OSError) as e:
            self.say(str(e))
        self.update_fields()

    # ---------------------------------------------------------------- talking
    def say(self, text):
        self.msg.AppendText(text + "\n")
        self.SetStatusText(text[:200])
        if self.speaker:
            try:
                self.speaker.speak(text, interrupt=True)
            except Exception:
                pass

    def ask(self, prompt, default=""):
        with wx.TextEntryDialog(self, prompt, "Paper Jamz song editor", default) as d:
            return d.GetValue().strip() if d.ShowModal() == wx.ID_OK else None

    def choose(self, title, wildcard, save=False):
        style = (wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) if save else (wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        with wx.FileDialog(self, title, wildcard=wildcard, style=style) as d:
            return d.GetPath() if d.ShowModal() == wx.ID_OK else None

    def confirm_discard(self):
        if self.ed and self.ed.dirty:
            return wx.MessageBox("There are edits not saved to an edit file. Discard them?", "Paper Jamz song editor", wx.YES_NO | wx.ICON_QUESTION) == wx.YES
        return True

    # ---------------------------------------------------------------- the list
    def load(self, opts):
        try:
            with wx.BusyCursor():
                s = builder.prepare(opts, self.ed.session if self.ed else None)
        except builder.BuilderError as e:
            self.say("Cannot open the song: %s" % e)
            return False
        self.ed = E.Editor(s)
        self.refresh()
        self.update_fields()
        sc = s.score
        self.say("Opened a %s song of %.1f s: %d chords, %d strum cues.%s%s" % (
            sc.role, self.ed.end(), len(sc.chords), len(sc.cues), "" if s.audio is not None else " No audio yet: choose it in Song settings to hear the preview.",
            (" Problems: " + "; ".join(s.problems)) if s.problems else ""))
        return True

    def refresh(self, select=None):
        self.items = self.ed.items()
        self.list.Freeze()
        self.list.DeleteAllItems()
        for i, it in enumerate(self.items):
            self.list.InsertItem(i, self.ed.clock(it.t))
            self.list.SetItem(i, 1, "bar %d beat %d" % self.ed.bar_beat(it.t)[:2])
            self.list.SetItem(i, 2, E.KIND_NAMES[it.kind])
            self.list.SetItem(i, 3, ("%s: %s" % (it.text, it.detail)) if it.kind == "chord" else (it.detail or it.text))
        self.list.Thaw()
        self.SetTitle("%sPaper Jamz song editor%s" % ("* " if self.ed.dirty else "", " - " + os.path.basename(self.edit_path) if self.edit_path else ""))
        if select:
            self.select(select[0], select[1])

    def select(self, kind, t):
        """Select an event without moving the playhead (it may have been moved on purpose, e.g. after an insert that advances)."""
        for i, it in enumerate(self.items):
            if it.kind == kind and abs(it.t - t) <= E.TOL:
                self._quiet = True
                try:
                    self.list.Select(i)
                    self.list.Focus(i)
                    self.list.EnsureVisible(i)
                finally:
                    self._quiet = False
                return

    def current(self):
        i = self.list.GetFirstSelected()
        if i < 0 or i >= len(self.items):
            raise E.EditorError("select an event in the list first")
        return self.items[i]

    def on_select(self, evt):
        i = evt.GetIndex()
        if getattr(self, "_quiet", False):
            if 0 <= i < len(self.items) and self.ed:
                self.ed.brush_from(self.items[i])
            return
        if 0 <= i < len(self.items) and self.ed:
            self.ed.goto(self.items[i].t)
            self.ed.brush_from(self.items[i])
            self.update_fields()

    def update_fields(self):
        if not self.ed:
            return
        e = self.ed
        self.fields["pos"].SetValue("%s, %s" % (e.clock(e.pos), e.where(e.pos)))
        ch = e.chord_in_effect()
        key = e.key_in_effect()
        self.fields["chord"].SetValue(("%s: %s" % (ch.name, E.chord_description(ch)) if ch else "no chord yet") + ("; song key %s" % key if key else ""))
        self.fields["brush"].SetValue(e.brush_text())

    def _edited(self, item=None, text=None):
        self.refresh((item.kind, item.t) if item else None)
        if text:
            self.say(text)

    # ---------------------------------------------------------------- commands
    def cmd_settings(self):
        if not self.confirm_discard():
            return
        with SettingsDialog(self, self.ed.session.opts if self.ed else None) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            try:
                o = d.options()
            except builder.BuilderError as e:
                self.say(str(e))
                return
            if d.reference.GetValue().strip():
                self.reference = d.reference.GetValue().strip()
        self.edit_path = None
        self.load(o)

    def cmd_open_edit(self):
        if self.ed is None:
            self.say("Choose the song first (Ctrl+Shift+O); an edit file is applied on top of it.")
            return
        if not self.confirm_discard():
            return
        p = self.choose("Open edit file", "Text|*.txt|All files|*.*")
        if p:
            self.edit_path = p
            self.load(builder.copy(self.ed.session.opts, edit=p))

    def cmd_save(self):
        if not self.edit_path:
            return self.cmd_save_as()
        self.ed.save(self.edit_path)
        self.refresh()
        self.say("Saved %s" % self.edit_path)

    def cmd_save_as(self):
        p = self.choose("Save edit file", "Text|*.txt", save=True)
        if p:
            self.edit_path = p
            self.cmd_save()

    def cmd_build(self):
        out = self.choose("Write the song to", "Paper Jamz song|*.pjs", save=True)
        if not out:
            return
        tmp = os.path.join(tempfile.mkdtemp(), "edit.txt")
        with wx.BusyCursor():
            code, text = self.ed.build(out, tmp)
        self.say(("Wrote %s.\n" % out if code == 0 else "The build reported problems:\n") + text)

    def cmd_save_wav(self):
        (x, rate) = self._render(self.ed.pos, None)
        p = self.choose("Save preview as WAV", "WAV|*.wav", save=True)
        if p:
            with open(p, "wb") as f:
                f.write(builder.wav_file_bytes(x, rate))
            self.say("Saved %.1f s to %s" % (len(x) / rate, p))

    def cmd_quit(self):
        self.Close()

    def on_close(self, evt):
        if evt.CanVeto() and not self.confirm_discard():
            evt.Veto()
            return
        self.player.stop()
        self.timer.Stop()
        self.Destroy()

    def cmd_undo(self):
        self.ed.undo()
        self._edited(text="Undone. %d cues, %d chords." % (len(self.ed.score.cues), len(self.ed.score.chords)))

    def cmd_redo(self):
        self.ed.redo()
        self._edited(text="Redone.")

    def cmd_insert_cue(self):
        it = self.ed.add_cue()
        self._edited(it, "Strum cue at %s, %s" % (self.ed.clock(it.t), self.ed.where(it.t)))

    def cmd_insert_chord(self):
        name = self.ask("Chord name (C, Am, F#m7, Bb ...) at %s:" % self.ed.clock(self.ed.pos))
        if name:
            it = self.ed.add_chord(name)
            self._edited(it, "Chord %s at %s" % (it.text, self.ed.clock(it.t)))

    def cmd_rename(self):
        it = self.current()
        name = self.ask("New name for the chord at %s:" % self.ed.clock(it.t), it.text)
        if name:
            self._edited(self.ed.rename_chord(it, name), "Chord is now %s" % name)

    def cmd_delete(self):
        it = self.current()
        i = self.list.GetFirstSelected()
        self.ed.delete(it)
        self.refresh()
        if self.items:
            self.list.Select(min(i, len(self.items) - 1))
            self.list.Focus(min(i, len(self.items) - 1))
        self.say("Deleted the %s at %s" % (E.KIND_NAMES[it.kind].lower(), self.ed.clock(it.t)))

    def _moved(self, n):
        self._edited(n, "%s %s, %s" % (E.KIND_NAMES[n.kind], self.ed.clock(n.t), self.ed.where(n.t)))

    def cmd_move_grid_r(self): self._moved(self.ed.move_selected_unit(self.current(), 1))
    def cmd_move_grid_l(self): self._moved(self.ed.move_selected_unit(self.current(), -1))
    def cmd_move_px_r(self): self._moved(self.ed.move_selected_step(self.current(), 1))
    def cmd_move_px_l(self): self._moved(self.ed.move_selected_step(self.current(), -1))
    def cmd_here(self): self._moved(self.ed.move_here(self.current()))

    def cmd_insert_cue_adv(self):
        it = self.ed.add_cue()
        self.ed.move_unit(1)
        self._edited(it, "Strum cue at %s; playhead on to %s" % (self.ed.clock(it.t), self.ed.clock(self.ed.pos)))

    def cmd_insert_brush(self):
        it = self.ed.insert_brush()
        self._edited(it, "%s at %s, %s" % (E.chord_description(self.ed.score.chords[it.index]), self.ed.clock(it.t), self.ed.where(it.t)))

    def cmd_insert_brush_adv(self):
        it = self.ed.insert_brush(advance=True)
        self._edited(it, "%s at %s; playhead on to %s" % (E.chord_description(self.ed.score.chords[it.index]), self.ed.clock(it.t), self.ed.clock(self.ed.pos)))

    def cmd_root_up(self): self.say("Chord to insert: " + self.ed.brush_move(1))
    def cmd_root_down(self): self.say("Chord to insert: " + self.ed.brush_move(-1))
    def cmd_brush_flip(self): self.say("Chord to insert: " + self.ed.brush_flip())

    def _chord_changed(self, it):
        self._edited(it, "Chord is now %s" % E.chord_description(self.ed.score.chords[it.index]))

    def cmd_chord_up(self): self._chord_changed(self.ed.chord_root_move(self.current(), 1))
    def cmd_chord_down(self): self._chord_changed(self.ed.chord_root_move(self.current(), -1))
    def cmd_chord_flip(self): self._chord_changed(self.ed.chord_flip(self.current()))

    def cmd_props(self):
        it = self.current()
        with PropsDialog(self, self.ed, it) as d:
            if d.ShowModal() != wx.ID_OK:
                return
            t, row, q = d.values()
        n = self.ed.set_properties(it, t=t, row=row, quality=q)
        self._edited(n, "%s at %s, %s" % (E.KIND_NAMES[n.kind], self.ed.clock(n.t), self.ed.where(n.t)))

    def _ripple(self, dt):
        n = self.ed.ripple(dt)
        self._edited(text="Moved %d event(s) from %s on by %+.3f ms" % (n, self.ed.clock(self.ed.pos), dt * 1000))

    def cmd_ripple_l(self): self._ripple(-self.ed.step_seconds())
    def cmd_ripple_r(self): self._ripple(self.ed.step_seconds())

    def cmd_quantize(self):
        n = self.ed.quantize()
        self._edited(text="Snapped %d strum cue(s) to the %s grid" % (n, self.ed.unit_name()))

    def cmd_play_start(self):
        self.pending_play = self.ed.pos
        self.say("Played stretch starts at %s; move the playhead and press Ctrl+Shift+E to end it" % self.ed.clock(self.pending_play))

    def cmd_play_end(self):
        if self.pending_play is None:
            raise E.EditorError("start a played stretch first (Ctrl+Shift+B)")
        a, b = self.pending_play, self.ed.pos
        self.ed.add_play(a, b)
        self.pending_play = None
        note = "" if self.ed.session.opts.guitar_audio else " Played stretches only take effect with guitar-only audio (Song settings)."
        self._edited(text="Played stretch %s to %s.%s" % (self.ed.clock(a), self.ed.clock(b), note))

    # --- playing
    def _render(self, start, length):
        s = self.ed.session
        if s.audio is None:
            raise builder.BuilderError("choose the audio first (Song settings)")
        kinds = tuple(k for k, n in (("beat", "t_beat"), ("strum", "t_strum"), ("chord", "t_chord")) if self.checks[n])
        inst = s.opts.instrument if self.ed.is_guitar else None
        return builder.render(s, s.opts.audio_offset, start, length, kinds, 0.8, 0.7, self.checks["t_split"], inst)

    def _start_playing(self, start, length):
        x, rate = self._render(start, length)
        self.player.play(x, rate)
        self.playing = (time.monotonic(), start, len(x) / rate)
        self.timer.Start(250)
        return len(x) / rate

    def cmd_play(self):
        if self.playing:
            self.stop_playing("Stopped")
            return
        d = self._start_playing(self.ed.pos, min(PLAY_LIMIT, max(self.ed.end() - self.ed.pos, 0.1)))
        self.say("Playing from %s, audio offset %+.3f s" % (self.ed.clock(self.ed.pos), self.ed.session.opts.audio_offset))

    def cmd_excerpt(self):
        if self.playing:
            self.player.stop()
        start = max(self.ed.pos - 1.0, 0.0)
        self._start_playing(start, 4.0)
        self.say("Excerpt from %s" % self.ed.clock(start))

    def stop_playing(self, why):
        if self.playing:
            t0, start, _ = self.playing
            elapsed = time.monotonic() - t0
            self.player.stop()
            self.playing = None
            self.timer.Stop()
            self.say("%s at %s; the playhead stays at %s" % (why, self.ed.clock(start + elapsed), self.ed.clock(self.ed.pos)))

    def on_timer(self, _):
        if self.playing and time.monotonic() - self.playing[0] >= self.playing[2] + 0.2:
            self.playing = None
            self.timer.Stop()
            self.say("Finished")

    def now_playing_time(self):
        if not self.playing:
            raise E.EditorError("start playing first (Space), then tap")
        t0, start, _ = self.playing
        return start + (time.monotonic() - t0) - self.tap_latency / 1000.0

    def cmd_tap(self):
        t = max(self.now_playing_time(), 0.0)
        it = self.ed.add_cue(t, snap=False)
        self.refresh()
        self.SetStatusText("tapped a cue at %s" % self.ed.clock(it.t))

    def cmd_tap_latency(self):
        v = self.ask("How many milliseconds late do your taps usually land (0 to 500)?", "%d" % round(self.tap_latency))
        if v is not None:
            try:
                self.tap_latency = min(max(float(v), 0.0), 500.0)
            except ValueError:
                raise E.EditorError("%r is not a number" % v)
            self.say("Taps are moved %d ms earlier" % round(self.tap_latency))

    # --- going
    def _went(self, prefix=""):
        self.say(prefix + self.ed.describe_position())
        for i, it in enumerate(self.items):
            if abs(it.t - self.ed.pos) <= E.TOL:
                self.list.Select(i)
                self.list.Focus(i)
                break

    def cmd_beat_r(self): self.ed.move_beats(1); self._went()
    def cmd_beat_l(self): self.ed.move_beats(-1); self._went()
    def cmd_bar_r(self): self.ed.move_bars(1); self._went()
    def cmd_bar_l(self): self.ed.move_bars(-1); self._went()
    def cmd_ten_r(self): self.ed.move_by(10); self._went()
    def cmd_ten_l(self): self.ed.move_by(-10); self._went()
    def cmd_start(self): self.ed.goto(0); self._went()
    def cmd_finish(self): self.ed.goto(self.ed.end()); self._went()

    def cmd_unit_r(self): self.ed.move_unit(1); self._went("%s: " % self.ed.unit_name())
    def cmd_unit_l(self): self.ed.move_unit(-1); self._went("%s: " % self.ed.unit_name())

    def cmd_step_r(self):
        self.ed.move_step(1); self._went("+%.3f ms: " % (self.ed.step_seconds() * 1000))

    def cmd_step_l(self):
        self.ed.move_step(-1); self._went("-%.3f ms: " % (self.ed.step_seconds() * 1000))

    def cmd_zoom_in(self):
        ok = self.ed.zoom_in()
        self.say(("Fine step: " if ok else "Finest step already, one tick of the song: ") + self.ed.step_text())

    def cmd_zoom_out(self):
        ok = self.ed.zoom_out()
        self.say(("Fine step: " if ok else "Largest fine step already: ") + self.ed.step_text())

    def _unit(self, i):
        self.say("Unit length: %s (a grid line every %s quarter note%s)" % (
            self.ed.set_unit(i), "%.4g" % float(E.UNITS[i][1]), "" if E.UNITS[i][1] == 1 else "s"))

    def cmd_u1(self): self._unit(0)
    def cmd_u2(self): self._unit(1)
    def cmd_u3(self): self._unit(2)
    def cmd_u4(self): self._unit(3)
    def cmd_u5(self): self._unit(4)
    def cmd_u6(self): self._unit(5)
    def cmd_u7(self): self._unit(6)
    def cmd_u8(self): self._unit(7)
    def cmd_u9(self): self._unit(8)
    def cmd_u10(self): self._unit(9)

    def cmd_snap(self):
        self.say("Snapping %s (unit length %s)" % ("on" if self.ed.toggle_snap() else "off", self.ed.unit_name()))

    def _item(self, d):
        if self.ed.next_item(d) is None:
            self.say("No %s event" % ("later" if d > 0 else "earlier"))
        else:
            self._went()

    def cmd_item_r(self): self._item(1)
    def cmd_item_l(self): self._item(-1)

    def cmd_goto(self):
        v = self.ask("Go to time (seconds or m:ss.sss):", self.ed.clock(self.ed.pos))
        if v:
            self.ed.goto(compose.parse_clock(v))
            self._went()

    def cmd_say(self):
        self.say(self.ed.describe_position())

    # --- audio
    def _audio(self, dt):
        v = self.ed.nudge_audio(dt)
        self.say("Audio offset %+.3f s" % v)

    def cmd_audio_l10(self): self._audio(-0.01)
    def cmd_audio_r10(self): self._audio(0.01)
    def cmd_audio_l100(self): self._audio(-0.1)
    def cmd_audio_r100(self): self._audio(0.1)
    def cmd_audio_l1000(self): self._audio(-1.0)
    def cmd_audio_r1000(self): self._audio(1.0)

    def cmd_audio_set(self):
        v = self.ask("Audio offset in seconds (positive puts silence in front of the audio, negative cuts from its start):", "%.3f" % self.ed.session.opts.audio_offset)
        if v is not None:
            try:
                self.say("Audio offset %+.3f s" % self.ed.set_audio_offset(float(v)))
            except ValueError:
                raise E.EditorError("%r is not a number" % v)

    def cmd_audio_zero(self):
        self.say("Audio offset %+.3f s" % self.ed.set_audio_offset(0.0))

    def cmd_measure(self):
        ref = self.reference or self.choose("Reference recording the chart was made against", "Audio|*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.aac|All files|*.*")
        if not ref:
            return
        self.reference = ref
        with wx.BusyCursor():
            off, text = builder.measure_offset(ref, self.ed.session)
        self.ed.set_audio_offset(off)
        self.say("Audio offset set to %+.3f s.\n%s\nPlay an excerpt (Ctrl+Space) to check it by ear." % (off, text))

    def cmd_keys(self):
        self.msg.SetValue(E.keys_help())
        self.msg.SetInsertionPoint(0)
        self.msg.SetFocus()
        self.SetStatusText("Every command and its key is in the Messages box")


def main(opts=None):
    app = wx.App()
    EditorFrame(opts).Show()
    app.MainLoop()
