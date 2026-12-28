"""wxPython window for trying the guitar engine: play it from the computer keyboard or a MIDI keyboard.

Screen-reader friendly: every label is created immediately before its control, and what the engine does is
written as plain sentences into the "Play area and event log" box, which is also where the keys are captured.
"""
import os

import wx

from . import hardware, live
from .guitar_engine import Settings
from .slots import N_SLOTS, SlotError

WXK = {wx.WXK_SPACE: "space", wx.WXK_RETURN: "enter", wx.WXK_NUMPAD_ENTER: "enter", wx.WXK_SHIFT: "shift",
       wx.WXK_CONTROL: "ctrl", wx.WXK_UP: "up", wx.WXK_DOWN: "down"}
NONE_SONG = "(no song: free style only)"
NO_MIDI = "(none: use the computer keyboard)"
MAX_LOG = 4000


def key_name(code):
    """wx key code -> the key names live.Player understands, or None for keys we leave to the system."""
    if code in WXK:
        return WXK[code]
    if 32 < code < 127:
        return chr(code).lower()
    return None


class PlayFrame(wx.Frame):
    def __init__(self, folder=""):
        super().__init__(None, title="Paper Jamz guitar player", size=(900, 760))
        self.player = None
        self.stream = None
        self.port = None
        self.instruments, self.songs, self.midi_names, self.devices = [], [], [], []
        self._midi_sel, self._hinted = 0, False
        self.slot_files = {}                         # slot (0..2) -> song path, kept so a rebuilt player reloads them
        self.CreateStatusBar()
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        def row(label, ctrl_factory, expand=True):
            lbl = wx.StaticText(panel, label=label)          # label first, then its control
            ctrl = ctrl_factory()
            outer.Add(lbl, 0, wx.LEFT | wx.TOP, 8)
            outer.Add(ctrl, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8) if expand else outer.Add(ctrl, 0, wx.LEFT | wx.TOP, 8)
            return ctrl

        self.folder = row("Paper Jamz &folder:", lambda: wx.TextCtrl(panel, value=folder, name="Paper Jamz folder"))
        self.btn_load = wx.Button(panel, label="&Load folder")
        self.btn_browse = wx.Button(panel, label="&Browse...")
        line = wx.BoxSizer(wx.HORIZONTAL)
        line.Add(self.btn_browse, 0, wx.RIGHT, 8)
        line.Add(self.btn_load, 0)
        outer.Add(line, 0, wx.LEFT | wx.TOP, 8)

        self.inst = row("&Instrument:", lambda: wx.Choice(panel, name="Instrument"))
        self.hw = row("&Hardware (sets the songs it comes with; the sound does not change them):", lambda: wx.Choice(panel, name="Hardware"))
        self.hw.Append("(none: choose songs yourself)")
        for k in hardware.names():
            self.hw.Append(hardware.display(k))
        self.hw.SetSelection(0)
        self.song = row("&Song to load:", lambda: wx.Choice(panel, name="Song to load"))
        self.slot = row("Load into s&lot:", lambda: wx.Choice(panel, name="Load into slot"))
        for i in range(N_SLOTS):
            self.slot.Append("Slot %d" % (i + 1))
        self.slot.SetSelection(0)
        self.btn_slot = wx.Button(panel, label="Load song into slo&t")
        self.btn_clear = wx.Button(panel, label="&Clear slot")
        line2 = wx.BoxSizer(wx.HORIZONTAL)
        line2.Add(self.btn_slot, 0, wx.RIGHT, 8)
        line2.Add(self.btn_clear, 0)
        outer.Add(line2, 0, wx.LEFT | wx.TOP, 8)
        self.slots_box = row("Song slots (four minutes each, a longer song takes the slot to its right):", lambda: wx.TextCtrl(
            panel, value=self.slot_text(), style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 64), name="Song slots"))
        self.midi = row("&MIDI input:", lambda: wx.Choice(panel, name="MIDI input"))
        self.btn_midi = wx.Button(panel, label="Refresh MIDI &devices")
        outer.Add(self.btn_midi, 0, wx.LEFT | wx.TOP, 8)
        self.device = row("Audio &output:", lambda: wx.Choice(panel, name="Audio output"))

        d = Settings()
        self.spins = {}
        for key, label, val, lo, hi, step in (
                ("early", "&Early offset in seconds:", d.early, 0.0, 1.0, 0.01),
                ("floor", "F&loor in seconds:", d.floor, 0.0, 3.0, 0.05),
                ("lock_window", "Chord &lock window in seconds:", d.lock_window, 0.0, 3.0, 0.05),
                ("perfect_hold", "Perfect Play &hold in seconds:", d.perfect_hold, 0.05, 5.0, 0.05),
                ("bend_range", "Bend &range in semitones:", d.bend_range, 0.0, 12.0, 0.5)):
            c = row(label, lambda: wx.SpinCtrlDouble(panel, value=str(val), min=lo, max=hi, inc=step, name=label.replace("&", "")), expand=False)
            c.SetDigits(2)
            self.spins[key] = c
            c.Bind(wx.EVT_SPINCTRLDOUBLE, self.on_setting)
            c.Bind(wx.EVT_TEXT, self.on_setting)

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        self.btn_audio = wx.Button(panel, label="Start &audio")
        self.btn_song = wx.Button(panel, label="Start s&ong")
        buttons.Add(self.btn_audio, 0, wx.RIGHT, 8)
        buttons.Add(self.btn_song, 0)
        outer.Add(buttons, 0, wx.LEFT | wx.TOP, 8)

        self.keys = row("&Keys:", lambda: wx.TextCtrl(panel, value=live.KEYS_HELP, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 80), name="Keys"))
        self.log = row("Play &area and event log (focus here and play):", lambda: wx.TextCtrl(
            panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_PROCESS_ENTER | wx.WANTS_CHARS, size=(-1, 200), name="Play area and event log"))
        panel.SetSizer(outer)

        self.btn_browse.Bind(wx.EVT_BUTTON, self.on_browse)
        self.btn_load.Bind(wx.EVT_BUTTON, self.on_load)
        self.btn_audio.Bind(wx.EVT_BUTTON, self.on_audio)
        self.btn_song.Bind(wx.EVT_BUTTON, self.on_song)
        self.inst.Bind(wx.EVT_CHOICE, self.on_pick)
        self.hw.Bind(wx.EVT_CHOICE, self.on_hardware)
        self.btn_slot.Bind(wx.EVT_BUTTON, self.on_slot_load)
        self.btn_clear.Bind(wx.EVT_BUTTON, self.on_slot_clear)
        self.midi.Bind(wx.EVT_CHOICE, self.on_midi)
        self.btn_midi.Bind(wx.EVT_BUTTON, lambda evt: self._fill_midi(report=True))
        self.log.Bind(wx.EVT_KEY_DOWN, self.on_key_down)
        self.log.Bind(wx.EVT_KEY_UP, self.on_key_up)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self._fill_midi()
        self._fill_devices()
        if folder:
            self.load(folder)
        self.say("Choose an instrument, press Start audio, then play in the event log box.")

    # ------------------------------------------------------------ helpers
    def slot_text(self):
        labels = self.player.bank.labels() if self.player is not None else ("empty",) * N_SLOTS
        return "\n".join("Slot %d: %s" % (i + 1, t) for i, t in enumerate(labels))

    def refresh_slots(self):
        self.slots_box.SetValue(self.slot_text())
        self.btn_song.Enable(self.player is not None and self.player.song_loaded)

    def say(self, text):
        self.SetStatusText(text)

    def write(self, text):
        """Safe from any thread: append a line to the event log."""
        wx.CallAfter(self._write, text)

    def _write(self, text):
        self.log.AppendText(text + "\n")
        if self.log.GetLastPosition() > MAX_LOG:
            self.log.Remove(0, self.log.GetLastPosition() - MAX_LOG // 2)
        self.say(text)

    def settings(self):
        return {k: c.GetValue() for k, c in self.spins.items()}

    def _fill_midi(self, report=False):
        self.midi.Clear()
        self.midi.Append(NO_MIDI)
        self.midi_names, why = live.midi_inputs()
        for n in self.midi_names:
            self.midi.Append(n)
        self.midi.SetSelection(0)
        if why:
            self.write(why)
        elif report:
            self.write("%d MIDI input%s found." % (len(self.midi_names), "" if len(self.midi_names) == 1 else "s"))

    def _fill_devices(self):
        self.device.Clear()
        self.device.Append("(default output)")
        self.devices, why = live.output_devices()
        if why:
            self.write(why)
        for _, name in self.devices:
            self.device.Append(name)
        self.device.SetSelection(0)

    # ------------------------------------------------------------ loading
    def load(self, folder):
        self.instruments, self.songs = live.guitar_instruments(folder), live.guitar_songs(folder)
        self.inst.Clear()
        for f in self.instruments:
            self.inst.Append(os.path.splitext(os.path.basename(f))[0].replace("_", " "))
        self.song.Clear()
        self.song.Append(NONE_SONG)
        for f in self.songs:
            self.song.Append(os.path.basename(f).replace("_guitar.pjs", ""))
        if self.instruments:
            self.inst.SetSelection(0)
        self.song.SetSelection(0)
        self.say("%d guitar instruments and %d guitar songs found." % (len(self.instruments), len(self.songs)))

    def on_browse(self, evt):
        with wx.DirDialog(self, "Choose the Paper Jamz folder (it contains instruments and songs)") as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self.folder.SetValue(dlg.GetPath())
                self.load(dlg.GetPath())

    def on_load(self, evt):
        self.load(self.folder.GetValue())

    def on_pick(self, evt):
        if self.player is not None:
            self.build_player()

    # ------------------------------------------------------------ player and audio
    def build_player(self):
        """(Re)create the player from the current choices. Returns True when it is ready."""
        i = self.inst.GetSelection()
        if i < 0 or i >= len(self.instruments):
            self.say("Load a folder and choose an instrument first.")
            return False
        was_playing = self.stream is not None
        self.stop_audio()
        try:
            self.player = live.Player(self.instruments[i], None, rate=48000, settings=Settings(**self.settings()), on_text=self.write)
        except Exception as e:                               # a bad file should not close the window
            self.player = None
            wx.MessageBox("Could not load: %s" % e, "Paper Jamz guitar player", wx.OK | wx.ICON_ERROR)
            return False
        for slot, path in sorted(self.slot_files.items()):
            try:
                self.player.load_song(slot, path)
            except (SlotError, ValueError, OSError) as e:
                self.write("Could not reload slot %d: %s" % (slot + 1, e))
                del self.slot_files[slot]
        self.refresh_slots()
        if was_playing:
            self.start_audio()
        return True

    def start_audio(self):
        try:
            import sounddevice as sd
            n = self.device.GetSelection()
            self.stream = sd.OutputStream(samplerate=self.player.rate, channels=1, dtype="float32", blocksize=256,
                                          device=self.devices[n - 1][0] if n > 0 else None,
                                          callback=self.player.audio_callback, latency="low")
            self.stream.start()
        except Exception as e:
            self.stream = None
            self.write("No audio output: %s. Events are still logged, but nothing will sound. Install sounddevice to hear it." % e)
            return False
        self.btn_audio.SetLabel("Stop &audio")
        self._hinted = False
        self.write("Audio started.")
        return True

    def stop_audio(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        self.btn_audio.SetLabel("Start &audio")

    def on_audio(self, evt):
        if self.stream is not None:
            self.stop_audio()
            self.write("Audio stopped.")
            return
        if self.player is None and not self.build_player():
            return
        self.start_audio()
        self.log.SetFocus()

    def on_hardware(self, evt):
        n = self.hw.GetSelection()
        if n <= 0:
            return
        if self.player is None and not self.build_player():
            return
        try:
            self.player.load_defaults(hardware.names()[n - 1], os.path.join(self.folder.GetValue(), "songs"))
        except (SlotError, ValueError, OSError) as e:
            self.write(str(e))
        self.slot_files = self.player.slot_paths()
        self.refresh_slots()
        self.log.SetFocus()

    def on_slot_load(self, evt):
        s = self.song.GetSelection()
        if s <= 0:
            self.write("Choose a song to load first.")
            return
        if self.player is None and not self.build_player():
            return
        slot = self.slot.GetSelection()
        try:
            self.player.load_song(slot, self.songs[s - 1])
            self.slot_files[slot] = self.songs[s - 1]
        except (SlotError, ValueError, OSError) as e:
            self.write(str(e))
        self.refresh_slots()
        self.log.SetFocus()

    def on_slot_clear(self, evt):
        slot = self.slot.GetSelection()
        self.slot_files.pop(slot, None)
        if self.player is not None:
            self.player.clear_slot(slot)
            self.refresh_slots()
            self.btn_song.SetLabel("Start s&ong")

    def on_song(self, evt):
        if self.player is None and not self.build_player():
            return
        self.player.song_toggle()
        self.btn_song.SetLabel("Stop s&ong" if self.player.song_playing else "Start s&ong")
        self.log.SetFocus()

    def on_setting(self, evt):
        if self.player is not None:
            self.player.configure(**self.settings())
        evt.Skip()

    def on_midi(self, evt):
        n = self.midi.GetSelection()
        if n == self._midi_sel:
            return                                           # Windows can send the same choice twice
        self._midi_sel = n
        if self.port is not None:
            self.port.close()
            self.port = None
        if n <= 0:
            return
        if self.player is None and not self.build_player():
            return
        try:
            self.port = live.open_midi(self.midi_names[n - 1], self._midi_in)
            self.write("MIDI input: %s" % self.midi_names[n - 1])
        except Exception as e:
            self.write("Could not open the MIDI input: %s" % e)

    def _audio_hint(self):
        """Once per start: say plainly when events arrive but no audio is running."""
        if self.stream is None and not self._hinted:
            self._hinted = True
            self.write("Audio is not running, so nothing will sound. Press Start audio.")

    def _midi_in(self, msg):
        self._audio_hint()
        self.player.midi_message(msg)

    # ------------------------------------------------------------ keyboard
    def on_key_down(self, evt):
        name = key_name(evt.GetKeyCode())
        if name is None:
            evt.Skip()
            return
        if self.player is None and not self.build_player():
            return
        self._audio_hint()
        self.player.key_down(name)
        self.btn_song.SetLabel("Stop s&ong" if self.player.song_playing else "Start s&ong")

    def on_key_up(self, evt):
        name = key_name(evt.GetKeyCode())
        if name is None:
            evt.Skip()
            return
        if self.player is not None:
            self.player.key_up(name)

    def on_close(self, evt):
        self.stop_audio()
        if self.port is not None:
            self.port.close()
        evt.Skip()


def main(folder=""):
    app = wx.App()
    frame = PlayFrame(folder)
    frame.Show()
    app.MainLoop()
