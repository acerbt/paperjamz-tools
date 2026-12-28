import glob
import os
from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
from paperjamz.live import Mixer, Player, describe, FRET_KEYS, SONG_GAIN  # noqa: E402
from paperjamz.guitar_engine import Play, Click, GuitarTrack  # noqa: E402

RATE = 1000


def ones(n):
    return np.ones(n, dtype=np.float32)


# ---------------------------------------------------------------- mixer (no data needed)
def test_a_voice_plays_from_its_start_index_and_ends():
    m = Mixer(RATE)
    m.play(np.arange(100, dtype=np.float32) / 100, 40, 0.01, False)
    out = m.render(30)
    assert out[0] == pytest.approx(0.40) and out[29] == pytest.approx(0.69)
    assert m.render(100)[:29].max() > 0 and m.cur is None                 # ran off the end and was released


def test_legato_crossfade_keeps_a_steady_level():
    m = Mixer(RATE)
    m.play(ones(5000), 0, 0.05, False)
    m.render(100)
    m.play(ones(5000), 0, 0.05, True)                                      # 50 samples to fade out / in
    out = m.render(100)
    assert np.allclose(out[:50], 1.0, atol=0.03) and np.allclose(out[50:], 1.0, atol=1e-6)
    assert len(m.fading) == 0


def test_a_strum_cuts_the_old_sound_without_fading_the_new_one_in():
    m = Mixer(RATE)
    m.play(ones(5000) * 0.4, 0, 0.05, False)
    m.render(10)
    m.play(ones(5000) * 0.5, 0, 0.05, False)
    out = m.render(10)
    assert out[0] == pytest.approx(0.5 + 0.4, abs=0.03)                    # new at full level at once, old still fading out
    assert out[9] < out[0]


def test_damp_decays_and_stop_fades():
    m = Mixer(RATE)
    m.play(ones(5000), 0, 0.01, False)
    m.render(10)
    m.damp()
    out = m.render(540)
    assert out[0] == pytest.approx(1.0, abs=0.02)
    assert out[179] == pytest.approx(np.exp(-179 / (0.18 * RATE)), abs=0.03)
    m2 = Mixer(RATE)
    m2.play(ones(5000), 0, 0.01, False)
    m2.stop(0.02)
    out = m2.render(40)
    assert out[0] > 0.9 and out[25] == 0.0


def test_bend_reads_faster_without_changing_the_loudness():
    m = Mixer(RATE)
    m.play(np.arange(1000, dtype=np.float32) / 1000, 0, 0.01, False)
    out = m.render(10, ratio=2.0)
    assert out[5] == pytest.approx(10 / 1000, abs=1e-4)                    # sample 5 reads position 10


def test_the_songs_guitar_track_is_silent_until_gated():
    m = Mixer(RATE)
    m.song_play(ones(2000) * 0.0, ones(2000))
    assert m.render(100).max() == 0.0
    m.gate(True)
    out = m.render(100)
    assert out[0] < 0.05 and out[40:].min() == pytest.approx(SONG_GAIN, abs=1e-3)
    m.gate(False)
    assert m.render(100)[40:].max() == pytest.approx(0.0, abs=1e-3)
    assert m.song_running


def test_song_stop_fades_both_tracks_and_song_end_is_detected():
    m = Mixer(RATE)
    m.song_play(ones(500), None)
    m.render(100)
    assert m.song_running
    m.song_stop()
    assert not m.song_running and m.render(100)[-1] == 0.0
    m.song_play(ones(100), None)
    m.render(200)
    assert not m.song_running


def test_clicks_play_once_at_full_speed():
    m = Mixer(RATE)
    m.click(ones(20))
    assert m.render(50, ratio=3.0)[:15].min() > 0                           # bend does not change clicks
    assert m.oneshots == []


# ---------------------------------------------------------------- player with the real instruments and songs
def _data():
    root = os.environ.get("PJ_DATA")
    if not root:
        pytest.skip("set PJ_DATA to the Paper Jamz data folder")
    return root


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(song=None, rate=9375, **kw):
    root = _data()
    clk, said = Clock(), []
    path = os.path.join(root, "songs", song + "_guitar.pjs") if song else None
    p = Player(os.path.join(root, "instruments", "rectifier.pji"), path, rate=rate, clock=clk, on_text=said.append, **kw)
    return p, clk, said


def blocks(p, clk, seconds, step=0.01, rate=9375):
    out = []
    for _ in range(int(round(seconds / step))):
        out.append(p.render(int(step * rate)))
        clk.t += step
    return np.concatenate(out)


def test_idle_frets_are_silent_and_a_strum_sounds():
    p, clk, said = make()
    p.key_down("3")
    assert np.abs(blocks(p, clk, 0.2)).max() == 0.0
    p.key_down("space")
    assert np.abs(blocks(p, clk, 0.2)).max() > 0.01
    assert any(s.startswith("Strum down") for s in said)


def test_key_repeat_is_ignored_and_release_makes_a_pull_off():
    p, clk, said = make()
    p.key_down("space")
    blocks(p, clk, 0.5)
    assert p.key_down("3") and not p.key_down("3")                          # the repeat does nothing
    assert any("hammer-on" in s for s in said)
    n = len(said)
    p.key_up("3")
    assert len(said) == n + 1 and "hammer-on" in said[-1]


def test_hammer_on_does_not_click_or_cut_the_ring():
    p, clk, said = make()
    p.key_down("space")
    blocks(p, clk, 0.5)
    p.key_down("4")
    out = blocks(p, clk, 0.2)
    assert np.abs(out).max() > 0.01 and np.abs(out[:20]).max() < 1.0


def test_toggles_click_audibly():
    p, clk, said = make()
    p.key_down("c")
    assert said[-1] == "Click on"
    assert np.abs(blocks(p, clk, 0.1)).max() > 0.0
    p.key_down("p")
    assert said[-1] == "Click off"                                           # no song: Perfect Play unavailable


def test_bend_and_vibrato_change_the_pitch_ratio():
    p, clk, said = make()
    p.key_down("space")
    plain = blocks(p, clk, 0.3)
    p.key_down("up")
    assert p.engine.pitch_cents(clk.t) == pytest.approx(200.0)
    p.key_up("up")
    p.key_down("v")
    clk.t += 0.04
    assert abs(p.engine.pitch_cents(clk.t)) > 1.0
    assert np.abs(plain).max() > 0


def test_midi_messages_drive_the_player():
    p, clk, said = make()
    msg = lambda **kw: SimpleNamespace(**kw)
    p.midi_message(msg(type="note_on", note=p.map.strum_down, velocity=100))
    assert said[-1].startswith("Strum down")
    p.midi_message(msg(type="note_on", note=53, velocity=100))
    assert "hammer-on" in said[-1]
    p.midi_message(msg(type="pitchwheel", pitch=8191))
    assert p.engine.bend_amount > 0.99
    p.midi_message(msg(type="control_change", control=1, value=127))
    assert p.engine.mod_depth == 1.0
    assert p.midi_message(msg(type="program_change", program=3)) == []


def test_a_song_starts_in_perfect_play_with_its_guitar_playing_until_you_strum():
    p, clk, said = make("CheckItOut")
    p.song_toggle()
    assert p.song_playing and "Chords with Perfect Play on" in said[-1]
    assert p.engine.s.mode == "chords" and p.engine.s.perfect_play
    blocks(p, clk, 0.2)
    assert p.mixer.guitar.g > 0.99 and "Song guitar track on" in said          # begins at once: time to start strumming
    blocks(p, clk, 1.0)
    assert p.mixer.guitar.g > 0.99                                              # still there: waiting for the first strum
    p.key_down("space")
    p.key_up("space")
    blocks(p, clk, 0.9)
    assert said[-1] == "Song guitar track off" and p.mixer.guitar.g < 0.01      # after the strum, it follows the strumming
    p.key_down("enter")                                                         # either direction brings it back
    blocks(p, clk, 0.1)
    assert p.mixer.guitar.g > 0.99 and p.mixer.cur is None                      # our own guitar never sounded
    p.song_toggle()
    assert not p.song_playing and not p.mixer.song_running
    assert p.engine.s.mode == "notes"                                           # free style settings come back


def test_notes_mode_over_a_song_plays_its_guitar_track_quietly():
    p, clk, said = make("CheckItOut")
    p.song_toggle()
    p.key_down("c")                                                             # chords -> notes
    blocks(p, clk, 0.2)
    assert 0.3 < p.mixer.guitar.g < 0.4 and "Song guitar track on, quietly" in said
    p.key_down("3")
    p.key_down("space")
    assert said[-1].startswith("Strum down: ") and "chord" not in said[-1]       # your own note sounds over it
    p.key_up("c")
    p.key_down("c")                                                             # back to chords: the guide goes quiet
    blocks(p, clk, 0.1)
    assert p.mixer.guitar.g < 0.01
    p.key_up("space")
    p.key_down("enter")                                                         # and a strum opens Perfect Play's gate
    blocks(p, clk, 0.1)
    assert p.mixer.guitar.g > 0.99


def test_rhythm_mode_plays_the_songs_chord_and_ignores_frets():
    p, clk, said = make("Scared")                                               # no guitar track: rhythm mode by default
    p.song_toggle()
    assert "Rhythm mode" in said[-1] and p.engine.rhythm_active()
    p.key_down("9")
    p.key_down("space")
    assert "chord" in said[-1] and said[-1].startswith("Strum down")
    n = len(said)
    p.key_down("5")
    assert len(said) == n                                                       # frets ignored while the song decides


def test_a_song_without_a_guitar_track_has_no_perfect_play():
    p, clk, said = make("Scared")
    p.song_toggle()
    assert "Rhythm mode" in said[-1] and not p.engine.s.perfect_play
    p.key_down("p")
    assert said[-1] == "Click off" and not p.engine.s.perfect_play


def test_song_loading_rejects_a_non_guitar_file():
    root = _data()
    with pytest.raises(ValueError):
        Player(os.path.join(root, "instruments", "rectifier.pji"), os.path.join(root, "songs", "CheckItOut_drums.pjs"))


def test_describe_lines_are_plain_sentences():
    assert describe(Click(0.0, "on")) == "Click on"
    assert describe(GuitarTrack(0.0, False)) == "Song guitar track off"
    assert describe(Play(0.0, "minor", 57, "up", 0.0)) == "Strum up: A3 minor chord"
    assert len(FRET_KEYS) == 14


def test_command_line_player_with_a_fake_sound_card(monkeypatch, capsys):
    import io
    import sys
    import types
    from paperjamz import cli
    root = _data()
    opened = {}

    class FakeStream:
        def __init__(self, **kw):
            opened.update(kw)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake = types.ModuleType("sounddevice")
    fake.OutputStream = FakeStream
    fake.query_hostapis = lambda: [{"name": "Fake API"}]
    fake.query_devices = lambda: [{"name": "Fake out", "max_output_channels": 2, "hostapi": 0},
                                  {"name": "Fake in", "max_output_channels": 0, "hostapi": 0}]
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    assert cli.main(["play", "--list-devices"]) == 0
    assert "0: Fake out (Fake API)" in capsys.readouterr().out
    monkeypatch.setattr(sys, "stdin", io.StringIO("c\nq\n"))
    assert cli.main(["play", "rectifier", "--song", "CheckItOut", "--data", root, "--device", "0", "--block", "128"]) == 0
    out = capsys.readouterr().out
    assert "Click on" in out and "MIDI layout" in out
    assert opened["device"] == 0 and opened["blocksize"] == 128 and opened["samplerate"] == 48000
    with pytest.raises(SystemExit):
        cli.main(["play", "no_such_instrument", "--data", root])


# ---------------------------------------------------------------- folder listing and MIDI diagnostics
def test_folder_listing_has_no_duplicates_and_ignores_case(tmp_path):
    from paperjamz.live import guitar_instruments, guitar_songs
    inst = tmp_path / "instruments"
    inst.mkdir()
    (tmp_path / "songs").mkdir()
    for name, sig in (("a.pji", b"PJIG"), ("B.PJI", b"PJIG"), ("kit.pji", b"PJID"), ("c.txt", b"PJIG")):
        (inst / name).write_bytes(sig + b"\0" * 8)
    for name in ("One_guitar.pjs", "Two_GUITAR.PJS", "One_drums.pjs"):
        (tmp_path / "songs" / name).write_bytes(b"x")
    got = [os.path.basename(f) for f in guitar_instruments(str(tmp_path))]
    assert got == ["a.pji", "B.PJI"]                                          # once each, sorted, guitars only
    assert [os.path.basename(f) for f in guitar_songs(str(tmp_path))] == ["One_guitar.pjs", "Two_GUITAR.PJS"]
    assert guitar_instruments(str(tmp_path / "missing")) == []


def test_midi_inputs_says_why_the_list_is_empty(monkeypatch):
    import sys
    import types
    from paperjamz.live import midi_inputs
    monkeypatch.setitem(sys.modules, "mido", None)                           # import fails
    names, why = midi_inputs()
    assert names == [] and "mido package is not installed" in why

    fake = types.ModuleType("mido")

    def broken():
        raise ModuleNotFoundError("No module named 'rtmidi'")
    fake.get_input_names = broken
    monkeypatch.setitem(sys.modules, "mido", fake)
    names, why = midi_inputs()
    assert names == [] and "rtmidi" in why and "pip install python-rtmidi" in why

    fake.get_input_names = lambda: []
    names, why = midi_inputs()
    assert names == [] and "No MIDI input devices found" in why

    fake.get_input_names = lambda: ["Keystation 49", "Loopback"]
    assert midi_inputs() == (["Keystation 49", "Loopback"], None)


# ---------------------------------------------------------------- Windows MIDI without packages
def test_winmm_short_messages_are_parsed_like_mido():
    from paperjamz.winmidi import parse_short
    m = parse_short(0x90 | (60 << 8) | (100 << 16))
    assert (m.type, m.note, m.velocity, m.channel) == ("note_on", 60, 100, 0)
    assert parse_short(0x91 | (60 << 8) | (0 << 16)).type == "note_off"          # velocity 0 is a release
    assert parse_short(0x80 | (61 << 8) | (64 << 16)).type == "note_off"
    c = parse_short(0xB0 | (1 << 8) | (127 << 16))
    assert (c.type, c.control, c.value) == ("control_change", 1, 127)
    assert parse_short(0xE0 | (0 << 8) | (64 << 16)).pitch == 0                    # centre
    assert parse_short(0xE0 | (127 << 8) | (127 << 16)).pitch == 8191
    assert parse_short(0xE0).pitch == -8192
    assert parse_short(0xC0 | (5 << 8)) is None                                    # program change is ignored


def test_midi_falls_back_to_winmm_on_windows_when_mido_is_missing(monkeypatch):
    import sys
    from paperjamz import live, winmidi
    monkeypatch.setitem(sys.modules, "mido", None)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(winmidi, "get_input_names", lambda: ["Win Keys"])
    opened = []
    monkeypatch.setattr(winmidi, "open_input", lambda name, cb: opened.append((name, cb)) or "port")
    assert live.midi_inputs() == (["Win Keys"], None)
    cb = lambda m: None
    assert live.open_midi("Win Keys", cb) == "port" and opened == [("Win Keys", cb)]


def test_midi_reports_both_failures_on_windows(monkeypatch):
    import sys
    from paperjamz import live, winmidi
    monkeypatch.setitem(sys.modules, "mido", None)
    monkeypatch.setattr(sys, "platform", "win32")

    def boom():
        raise OSError("winmm gone")
    monkeypatch.setattr(winmidi, "get_input_names", boom)
    names, why = live.midi_inputs()
    assert names == [] and "mido package is not installed" in why and "winmm gone" in why
    with pytest.raises(OSError):
        live.open_midi("x", lambda m: None)


def test_winmm_is_refused_off_windows():
    from paperjamz import winmidi
    with pytest.raises(OSError):
        winmidi.get_input_names()


def test_output_devices_explains_why_it_is_empty(monkeypatch):
    import sys
    import types
    from paperjamz.live import output_devices
    monkeypatch.setitem(sys.modules, "sounddevice", None)
    devs, why = output_devices()
    assert devs == [] and "sounddevice package is not installed" in why

    fake = types.ModuleType("sounddevice")
    fake.query_hostapis = lambda: [{"name": "MME"}, {"name": "Windows WASAPI"}]
    fake.query_devices = lambda: [{"name": "Speakers", "max_output_channels": 2, "hostapi": 1},
                                  {"name": "Mic", "max_output_channels": 0, "hostapi": 0}]
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    assert output_devices() == ([(0, "Speakers (Windows WASAPI)")], None)
    fake.query_devices = lambda: []
    assert output_devices() == ([], "No audio output devices were found.")


# ---------------------------------------------------------------- slots and the mode button
def make_slots(*names, rate=9375):
    p, clk, said = make(None, rate)
    root = _data()
    for i, n in enumerate(names):
        p.load_song(i, os.path.join(root, "songs", n + "_guitar.pjs"))
    return p, clk, said


def test_three_songs_load_into_three_slots_and_the_menu_picks_them():
    p, clk, said = make_slots("CheckItOut", "Scared", "WhenDownComes")
    assert [l.split(" (")[0] for l in p.bank.labels()] == ["Check It Out", "Scared", "When Down Comes Tumbling Down"] or all(
        "(" in l for l in p.bank.labels())
    assert p.engine.filled == frozenset({0, 1, 2})
    p.key_down("o")                                              # the mode button: a muted E chord, menu open
    p.key_up("o")
    assert p.engine.state == "select" and any("Fret 1:" in t and "Fret 3:" in t for t in said)
    assert np.abs(blocks(p, clk, 0.3)).max() > 0                 # the muted chord sounds
    p.key_down("2")
    p.key_up("2")
    assert p.engine.state == "song" and p.engine.playing and p.selected == 1
    assert p.engine.song is p.bank.song_at(1)[3]["guide"]
    assert np.abs(blocks(p, clk, 0.5)).max() > 0                 # the song's backing track
    p.key_down("shift")                                          # during a song palm mute is only a palm mute
    p.key_up("shift")
    assert p.engine.playing and p.engine.state == "song"
    p.key_down("o")                                              # but with the menu open it stops the song
    p.key_up("o")
    p.key_down("shift")
    assert not p.engine.playing and p.engine.state == "free" and "Song stopped" in said
    blocks(p, clk, 0.2)
    assert np.abs(blocks(p, clk, 0.3)).max() == 0
    p.key_up("shift")


def test_fret_4_returns_to_free_style_with_the_g_sharp_muted_chord():
    p, clk, said = make_slots("CheckItOut")
    p.key_down("s")
    p.key_up("s")
    assert p.engine.playing
    p.key_down("o")
    p.key_up("o")
    p.key_down("4")
    p.key_up("4")
    assert not p.engine.playing and p.engine.state == "free" and "Free style" in said
    assert any("G#2 major chord" in t or "G#" in t for t in said)
    assert np.abs(blocks(p, clk, 0.3)).max() > 0                 # the muted chord rings; the song does not


def test_an_empty_slot_says_so_and_stays_in_the_menu():
    p, clk, said = make_slots("CheckItOut")
    p.key_down("o")
    p.key_up("o")
    p.key_down("3")
    p.key_up("3")
    assert p.engine.state == "select" and "Slot 3 is empty" in said and not p.engine.playing


def test_song_longer_than_a_slot_takes_the_next_one(monkeypatch):
    from paperjamz import slots
    monkeypatch.setattr(slots, "SLOT_SECONDS", 100.0)           # CheckItOut is 110 seconds: two slots of this size
    p, clk, said = make_slots()
    path = os.path.join(_data(), "songs", "CheckItOut_guitar.pjs")
    with pytest.raises(slots.SlotError, match="needs 2 slots"):
        p.load_song(2, path)
    p.load_song(0, path)
    assert p.bank.filled() == frozenset({0, 1}) and p.bank.labels()[1].endswith("continued")
    with pytest.raises(slots.SlotError, match="Slot 2 is taken"):
        p.load_song(1, path)
    p.key_down("o")
    p.key_up("o")
    p.key_down("2")                                              # the covered slot starts nothing
    p.key_up("2")
    assert not p.engine.playing and p.engine.state == "select"
    assert any("part of the song in the slot to its left" in t for t in said)
    p.key_down("1")
    p.key_up("1")
    assert p.engine.playing and p.selected == 0
    p.clear_slot(1)                                              # clearing the second half clears the whole song
    assert not p.engine.playing and not p.song_loaded and p.bank.labels() == ("empty",) * 3


def test_clearing_a_slot_stops_its_song_and_frees_it():
    p, clk, said = make_slots("CheckItOut", "Scared")
    p.song_toggle()                                              # plays the last one loaded: slot 2
    assert p.engine.playing and p.selected == 1
    p.clear_slot(0)                                              # another slot: the song keeps playing
    assert p.engine.playing and p.engine.filled == frozenset({1})
    p.clear_slot(1)
    assert not p.engine.playing and p.bank.labels() == ("empty",) * 3


def test_mode_button_through_midi_on_a_32_key_keyboard():
    p, clk, said = make_slots("CheckItOut")

    class M:
        def __init__(self, type, note=0, velocity=100):
            self.type, self.note, self.velocity = type, note, velocity
    p.midi_message(M("note_on", 49))                              # C#3, the key below the first fret on a keyboard starting at C
    assert p.engine.state == "select"
    p.midi_message(M("note_on", 53))                              # fret 1 = F3
    assert p.engine.playing
    p.midi_message(M("note_on", 52))                              # E3 = palm mute: only a palm mute during a song
    p.midi_message(M("note_off", 52))
    assert p.engine.playing
    p.midi_message(M("note_on", 49))                              # mode again, then palm mute stops the song
    p.midi_message(M("note_on", 52))
    assert not p.engine.playing


def test_a_two_key_chord_change_settles_inside_render():
    p, clk, said = make(None)
    p.configure(mode="chords", lock_window=5.0)
    p.key_down("space")
    blocks(p, clk, 0.2)
    p.key_down("6")
    clk.t += 0.01
    p.key_down("7")                                              # F# and G neighbours: minor on the left one
    blocks(p, clk, 0.1)
    assert any("minor chord" in t and "hammer-on" in t for t in said)
    assert sum("hammer-on" in t for t in said) == 1              # one change, not two


def test_slots_from_the_command_line(monkeypatch, capsys):
    import io
    import sys
    import types
    from paperjamz import cli

    class FakeStream:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    fake = types.ModuleType("sounddevice")
    fake.OutputStream = FakeStream
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(sys, "stdin", io.StringIO("q\n"))
    root = _data()
    assert cli.main(["play", "rectifier", "--song", "CheckItOut@3", "--song", "Scared", "--song", "LowWound",
                     "--data", root]) == 0
    out = capsys.readouterr().out
    assert "is in slot 3" in out and "is in slot 1" in out and "is in slot 2" in out
    with pytest.raises(SystemExit, match="Slot 3 is taken|taken"):
        cli.main(["play", "rectifier", "--song", "CheckItOut@3", "--song", "Scared@3", "--data", root])


# ---------------------------------------------------------------- hardware defaults, recording lengths, chord rows
def test_each_hardware_comes_with_its_own_songs_and_the_sound_does_not_change_them():
    from paperjamz import hardware
    assert hardware.default_songs("garage") == ("CheckItOut", "KungFuYu")
    assert hardware.default_songs("jamcaster") == ("BestIsYetToCome", "WhenDownComes")
    assert hardware.lookup("Jam Caster") == "jamcaster"
    with pytest.raises(ValueError, match="garage, jamcaster"):
        hardware.lookup("banjo")
    p, clk, said = make(None)
    root = _data()
    assert [t.split(" (")[0] for t in [None] if False] == []
    p.load_defaults("garage", os.path.join(root, "songs"))
    labels = p.bank.labels()
    assert labels[0].startswith("Check It Out") and labels[1].startswith("Kung Fu Yu") and labels[2] == "empty"
    assert p.engine.filled == frozenset({0, 1})                      # slot 3 was not loaded
    paths = p.slot_paths()
    p2 = Player(os.path.join(root, "instruments", "garage.pji"), None, rate=9375, clock=Clock())
    for slot, path in paths.items():                                 # a different sound: the same songs go back in
        p2.load_song(slot, path)
    assert p2.bank.labels() == labels
    p.load_defaults("jamcaster", os.path.join(root, "songs"))
    assert "Best Is Yet To Come" in p.bank.labels()[0] and "Down Comes" in p.bank.labels()[1]


def test_empty_slot_three_does_not_start_the_song_in_slot_two():
    p, clk, said = make(None)
    p.load_defaults("garage", os.path.join(_data(), "songs"))
    p.key_down("o")
    p.key_up("o")
    p.key_down("3")
    p.key_up("3")
    assert not p.engine.playing and p.engine.state == "select" and "Slot 3 is empty" in said
    p.key_down("2")
    p.key_up("2")
    assert p.engine.playing and p.selected == 1


def test_command_line_hardware_option(monkeypatch, capsys):
    import io
    import sys
    import types
    from paperjamz import cli

    class FakeStream:
        def __init__(self, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    fake = types.ModuleType("sounddevice")
    fake.OutputStream = FakeStream
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(sys, "stdin", io.StringIO("q\n"))
    assert cli.main(["play", "rectifier", "--hardware", "jamcaster", "--data", _data()]) == 0
    out = capsys.readouterr().out
    assert "is in slot 1" in out and "is in slot 2" in out
    with pytest.raises(SystemExit, match="Unknown hardware"):
        cli.main(["play", "rectifier", "--hardware", "banjo", "--data", _data()])


def test_the_last_three_frets_use_the_higher_chords_in_every_guitar_instrument():
    from paperjamz import pji
    root = _data()
    checked = 0
    for f in sorted(os.listdir(os.path.join(root, "instruments"))):
        path = os.path.join(root, "instruments", f)
        if not f.lower().endswith(".pji") or pji.parse(open(path, "rb").read())["sig"] != "PJIG":
            continue
        inst = __import__("paperjamz.sim", fromlist=["Instrument"]).Instrument(path)
        for group in ("major", "minor"):
            stream = lambda row: inst.lookup(group, row, "down")[0]
            assert [stream(r) for r in (40, 41, 42)] == [stream(r) for r in (52, 53, 54)], f   # chord rows repeat every octave...
            assert [stream(r) for r in (64, 65, 66)] != [stream(r) for r in (52, 53, 54)], f   # ...except these three
            assert stream(64) == stream(76) == stream(88), f                                   # which then repeat themselves
        checked += 1
    assert checked >= 10


def test_the_player_knows_how_long_each_recording_is():
    p, clk, said = make(None)
    long_low, short_high = p._length("note", 40, "down"), p._length("note", 95, "down")
    assert long_low > 4.0 and 0.8 < short_high < 2.0 and long_low > 2 * short_high
    assert p._length("major", 52, "down") > 5.0


def test_a_short_high_note_cannot_be_hammered_onto_a_long_low_one_late_in_the_ring():
    p, clk, said = make(None)
    p.key_down("space")
    p.key_up("space")
    blocks(p, clk, 0.5)
    p.key_down("x")                                               # two octaves up: row 64 and a shorter recording
    p.key_up("x")
    assert any("hammer-on or change" in t for t in said)
    n = len(said)
    blocks(p, clk, 5.5)                                           # long after every recording has run out
    p.key_down("1")
    p.key_up("1")
    assert len(said) == n                                         # nothing is accepted, nothing is said
