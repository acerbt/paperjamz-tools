"""paperjamz.winmidi - MIDI input on Windows through winmm.dll and ctypes. No packages needed.

Used by paperjamz.live when mido / python-rtmidi are missing or will not install (python-rtmidi has no prebuilt
wheel for the newest Python versions and then wants a C compiler). The Windows calls have not been run by the
author; parse_short() is the part covered by tests.

    get_input_names() -> [str]
    open_input(name_or_index, callback) -> Port with .close(); callback gets a mido-like message
"""
import ctypes
import sys
from types import SimpleNamespace

MIM_DATA = 0x3C3
CALLBACK_FUNCTION = 0x00030000
MMSYSERR_ALLOCATED = 4


def parse_short(dword):
    """A packed WinMM short message (status | data1 << 8 | data2 << 16) -> a mido-like message, or None."""
    status, d1, d2 = dword & 0xFF, (dword >> 8) & 0x7F, (dword >> 16) & 0x7F
    kind, channel = status & 0xF0, status & 0x0F
    if kind == 0x90 and d2 > 0:
        return SimpleNamespace(type="note_on", channel=channel, note=d1, velocity=d2)
    if kind == 0x80 or kind == 0x90:
        return SimpleNamespace(type="note_off", channel=channel, note=d1, velocity=d2)
    if kind == 0xB0:
        return SimpleNamespace(type="control_change", channel=channel, control=d1, value=d2)
    if kind == 0xE0:
        return SimpleNamespace(type="pitchwheel", channel=channel, pitch=((d2 << 7) | d1) - 8192)
    return None


_W = None


def _winmm():
    """Load winmm and declare the few functions used. Raises OSError off Windows."""
    global _W
    if _W is not None:
        return _W
    if not sys.platform.startswith("win"):
        raise OSError("the WinMM MIDI input only exists on Windows")
    from ctypes import wintypes

    class MIDIINCAPSW(ctypes.Structure):
        _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                    ("szPname", wintypes.WCHAR * 32), ("dwSupport", wintypes.DWORD)]

    proc_type = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)
    lib = ctypes.WinDLL("winmm")
    lib.midiInGetNumDevs.restype = wintypes.UINT
    lib.midiInGetNumDevs.argtypes = []
    lib.midiInGetDevCapsW.restype = wintypes.UINT
    lib.midiInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIINCAPSW), wintypes.UINT]
    lib.midiInOpen.restype = wintypes.UINT
    lib.midiInOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, proc_type, ctypes.c_size_t, wintypes.DWORD]
    for fn in ("midiInStart", "midiInStop", "midiInReset", "midiInClose"):
        getattr(lib, fn).restype = wintypes.UINT
        getattr(lib, fn).argtypes = [wintypes.HANDLE]
    lib.midiInGetErrorTextW.restype = wintypes.UINT
    lib.midiInGetErrorTextW.argtypes = [wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    _W = SimpleNamespace(lib=lib, caps=MIDIINCAPSW, proc=proc_type, wintypes=wintypes)
    return _W


def _error(w, code):
    buf = ctypes.create_unicode_buffer(256)
    w.lib.midiInGetErrorTextW(code, buf, 256)
    text = buf.value or "error %d" % code
    if code == MMSYSERR_ALLOCATED:
        text += " (the device is probably open in another program)"
    return text


def get_input_names():
    w = _winmm()
    names = []
    for i in range(w.lib.midiInGetNumDevs()):
        caps = w.caps()
        if w.lib.midiInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            names.append(caps.szPname)
    return names


class Port:
    def __init__(self, index, callback):
        w = _winmm()
        self._w, self._callback, self._handle = w, callback, w.wintypes.HANDLE()
        self._proc = w.proc(self._on_message)                  # kept so it is not garbage collected while open
        err = w.lib.midiInOpen(ctypes.byref(self._handle), index, self._proc, 0, CALLBACK_FUNCTION)
        if err:
            raise OSError("could not open MIDI input %d: %s" % (index, _error(w, err)))
        err = w.lib.midiInStart(self._handle)
        if err:
            w.lib.midiInClose(self._handle)
            raise OSError("could not start MIDI input %d: %s" % (index, _error(w, err)))
        self.closed = False

    def _on_message(self, hmi, msg, instance, p1, p2):
        if msg == MIM_DATA:
            try:
                m = parse_short(p1)
                if m is not None:
                    self._callback(m)
            except Exception:                                  # never let an error unwind into the driver
                pass

    def close(self):
        if not self.closed:
            self.closed = True
            self._w.lib.midiInStop(self._handle)
            self._w.lib.midiInReset(self._handle)
            self._w.lib.midiInClose(self._handle)


def open_input(name, callback):
    names = get_input_names()
    if isinstance(name, int) or str(name).isdigit():
        index = int(name)
    elif name in names:
        index = names.index(name)
    else:
        raise OSError("no MIDI input called %r" % (name,))
    if not 0 <= index < len(names):
        raise OSError("no MIDI input number %d" % index)
    return Port(index, callback)
