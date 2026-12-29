import os
import glob

import pytest

from paperjamz.guitar_engine import (Click, FretMap, GuitarEngine, GuitarTrack, MidiMap, Notice, Pitch, Play, Settings,
                                     SongGuide, SongStart, SongStop, Stop, N_FRETS)


def eng(**kw):
    return GuitarEngine(Settings(**kw))


# ---------------------------------------------------------------- strum and fretting
def test_fret_keys_are_silent_until_a_strum():
    e = eng()
    assert e.fret_down(0.0, 3) == []
    assert e.fret_up(0.1, 3) == []
    e.fret_down(0.2, 3)
    (p,) = e.strum(0.3)
    assert (p.group, p.note, p.art, p.start, p.legato) == ("note", e.map.note(3), "down", 0.0, False)


def test_strum_alternates_unless_a_direction_is_given():
    e = eng()
    arts = [e.strum(i, None)[0].art for i in range(3)]
    assert arts == ["down", "up", "down"]
    assert e.strum(5, "down")[0].art == "down"
    assert e.strum(6, None)[0].art == "up"          # an explicit down sets the next alternate to up
    with pytest.raises(ValueError):
        e.strum(7, "sideways")


def test_open_string_is_position_zero_and_there_are_14_frets():
    e = eng()
    assert e.strum(0)[0].note == e.map.note(0) == 40          # open string = E, the lowest row
    assert N_FRETS == 14
    with pytest.raises(ValueError):
        e.fret_down(0, 15)
    with pytest.raises(ValueError):
        e.fret_down(0, 0)


def test_frets_are_chromatic_from_e_so_fret_4_is_g_sharp():
    m = FretMap()
    assert [m.note(i) for i in range(5)] == [40, 41, 42, 43, 44]
    assert m.note(4) % 12 == 8 and m.note(0) % 12 == 4                     # G# and E
    assert m.note(14) == 54


def test_chord_rules():
    m = FretMap()
    assert m.chord([]) == ("major", 52)                                    # nothing held: open E major
    assert m.chord([5]) == ("major", 57)                                   # one fret: major on that note
    assert m.chord([5, 6]) == ("minor", 57) and m.chord([6, 5]) == ("minor", 57)      # neighbours: minor on the left one
    assert m.chord([1, 2, 3]) == ("minor", 52) and m.chord([3, 1, 2]) == ("minor", 52)    # first three frets: open E minor
    assert m.chord([1, 2]) == ("minor", 53)
    assert m.chord([2, 5]) == ("major", 57)                                # not neighbours: the last one pressed
    assert m.chord([1, 2, 3, 4]) == ("major", 56)


def test_the_last_three_frets_reach_the_higher_chords_instead_of_wrapping():
    m = FretMap()
    assert [m.chord([f])[1] for f in (11, 12, 13, 14)] == [63, 64, 65, 66]       # rows 64..66 hold the higher E, F, F# chords
    assert m.chord([12, 13]) == ("minor", 64) and m.chord([13, 14]) == ("minor", 65)


def test_chords_mode_strums_follow_the_rules():
    e = eng(mode="chords")
    assert (e.strum(0.0)[0].group, e.strum(0.1)[0].note) == ("major", 52)
    e.fret_down(1.0, 7)
    e.fret_down(1.0, 8)
    p = e.strum(2.0)[0]
    assert (p.group, p.note) == ("minor", 59)
    for f in (7, 8):
        e.fret_up(3.0, f)
    for f in (1, 2, 3):
        e.fret_down(4.0, f)
    p = e.strum(5.0)[0]
    assert (p.group, p.note) == ("minor", 52)


def test_two_keys_pressed_together_make_one_chord_change_not_two():
    e = eng(mode="chords", lock_window=5.0, chord_settle=0.025, early=0.06, floor=0.1)
    e.strum(0.0)
    assert e.fret_down(1.000, 6) == []                         # waits for the second key
    assert e.fret_down(1.010, 7) == []
    assert e.advance(1.020) == []                              # not settled yet
    (p,) = e.advance(1.040)
    assert (p.group, p.note, p.legato) == ("minor", 58, True)
    assert p.t == pytest.approx(1.035)                         # timed from the last key plus the settle window
    assert e.advance(1.5) == []


def test_a_strum_cancels_a_waiting_chord_change():
    e = eng(mode="chords", lock_window=5.0)
    e.strum(0.0)
    e.fret_down(1.0, 6)
    (p,) = e.strum(1.01)
    assert not p.legato and p.note == 58
    assert e.advance(2.0) == []


# ---------------------------------------------------------------- legato, early offset, floor
def test_hammer_on_continues_the_recording_minus_early():
    e = eng(early=0.06, floor=0.30)
    e.strum(0.0)
    (p,) = e.fret_down(1.0, 2)
    assert p.legato and p.art == "down"
    assert p.start == pytest.approx(1.0 - 0.06)


def test_start_never_goes_before_the_floor():
    e = eng(early=0.06, floor=0.30)
    e.strum(0.0)
    (p,) = e.fret_down(0.05, 2)                    # 0.05 - 0.06 is before the floor
    assert p.start == pytest.approx(0.30)


def test_quick_hammer_and_pull_repeats_creep_earlier_down_to_the_floor():
    e = eng(early=0.06, floor=0.10)
    e.strum(0.0)
    starts, t = [], 0.30
    for i in range(30):
        cmds = e.fret_down(t, 2) if i % 2 == 0 else e.fret_up(t, 2)
        starts.append(cmds[0].start)
        t += 0.05                                  # gaps shorter than `early`
    assert starts[0] == pytest.approx(0.24)
    assert all(b <= a + 1e-12 for a, b in zip(starts, starts[1:]))
    assert starts[1] < starts[0] - 0.009
    assert starts[-1] == pytest.approx(0.10)      # held at the floor, never earlier


def test_slow_repeats_move_later_instead():
    e = eng(early=0.06, floor=0.10)
    e.strum(0.0)
    a = e.fret_down(0.5, 2)[0].start
    b = e.fret_up(1.5, 2)[0].start
    assert b > a


def test_nothing_resets_with_time_but_a_strum_does():
    e = eng(early=0.06, floor=0.10)
    e.strum(0.0)
    e.fret_down(0.30, 2)
    e.fret_up(0.35, 2)
    low = e.fret_down(0.40, 2)[0].start
    e.strum(10.0)
    assert e.clock(10.0) == 0.0
    assert e.fret_down(10.3, 3)[0].start == pytest.approx(0.24)
    assert low < 0.24


def test_same_sound_is_not_retriggered():
    e = eng()
    e.strum(0.0)
    e.fret_down(1.0, 1)
    assert e.fret_down(1.1, 1) == []


def test_palm_mute_changes_the_articulation_and_cuts_a_ringing_note_at_once():
    e = eng()
    assert e.palm_mute(0.0, True) == []
    assert e.strum(0.1)[0].art == "palm_down"
    assert e.palm_mute(0.2, False) == []
    e.strum(0.3)
    assert e.palm_mute(0.4, True) == [Stop(0.4)]
    assert e.ringing is None and e.fret_down(0.5, 2) == []


def test_palm_mute_also_cuts_the_songs_guitar_track_in_perfect_play():
    e = playing(perfect_play=True, mode="chords", lead_in=0.0)
    e.strum(101.0)
    assert e.palm_mute(101.1, True) == [GuitarTrack(101.1, False)]               # cut at once, but the song carries on
    assert e.playing and e.state == "song"


def test_octave_up_shifts_a_row_and_clamps():
    e = eng()
    e.strum(0.0)
    (p,) = e.octave(1.0, True)
    assert p.note == 40 + 12 and p.legato
    e2 = eng()
    e2.map = FretMap(root=90)
    e2.octave(0.0, True)
    assert e2.strum(0.1)[0].note == 99


def test_second_octave_key_shifts_two_octaves_and_releasing_returns():
    e = eng()
    e.strum(0.0)
    assert e.octave(1.0, True, 2)[0].note == 40 + 24
    assert e.octave(1.2, True, 1) == []                        # both held: the higher one wins
    assert e.octave(1.4, False, 2)[0].note == 40 + 12
    assert e.octave(1.6, False, 1)[0].note == 40


def test_mute_stops_everything_once():
    e = eng()
    e.strum(0.0)
    assert e.mute(0.5) == [Stop(0.5)]
    assert e.mute(0.6) == []


# ---------------------------------------------------------------- chord lock and prestrum
def test_chord_change_inside_the_window_sounds_and_restarts_the_window():
    e = eng(mode="chords", lock_window=0.35, early=0.06, floor=0.10, chord_settle=0.0)
    e.fret_down(0.0, 1)                              # prestrum: sets position only
    (p,) = e.strum(0.1)
    assert p.group in ("major", "minor")
    (c,) = e.fret_down(0.3, 4)
    assert c.legato and c.note == 56
    (d,) = e.fret_down(0.6, 5)                       # 0.3 s after the change: the window restarted
    assert d.legato and d.note == 57


def test_chord_change_after_the_window_is_pending_until_the_next_strum():
    e = eng(mode="chords", lock_window=0.35, chord_settle=0.0)
    e.strum(0.0)
    assert e.fret_down(1.0, 4) == []
    assert e.pending
    assert e.fret_up(1.5, 4) == [] and e.pending is True
    e.fret_down(2.0, 4)
    (p,) = e.strum(2.2)
    assert p.note == 56 and p.start == 0.0 and not e.pending


def test_notes_have_no_lock():
    e = eng(mode="notes", lock_window=0.35)
    e.strum(0.0)
    assert len(e.fret_down(5.0, 3)) == 1


def guide(has_track=True):
    return SongGuide(chords=[(0.0, 50, "major"), (4.0, 57, "minor"), (8.0, 55, "major")],
                     cues=[0.0, 2.0, 4.0],
                     keys=[(0.0, [62, 64, 66, 69, 71]), (6.0, [60, 63, 65, 67, 70])],
                     has_guitar_track=has_track)


def playing(**kw):
    kw = {"perfect_rule": "hold", **kw}
    e = GuitarEngine(Settings(**kw), song=guide(kw.pop("has_track", True)))
    e.song_start(100.0, defaults=False)             # keep exactly the settings the test gave
    if kw.get("lead_in") == 0.0:
        e.advance(100.0)                            # the song's guitar track starts open for the lead-in; close it
    return e


def test_song_guide_lookups():
    g = guide()
    assert g.chord_at(0.0) == ("major", 50) and g.chord_at(3.99) == ("major", 50)
    assert g.chord_at(4.0) == ("minor", 57) and g.chord_at(99.0) == ("major", 55)
    assert g.key_at(5.9) == [62, 64, 66, 69, 71] and g.key_at(6.0) == [60, 63, 65, 67, 70]
    assert SongGuide().chord_at(1.0) is None and SongGuide().key_at(1.0) is None


# ---------------------------------------------------------------- Perfect Play
def test_perfect_play_strum_unmutes_the_song_guitar_either_direction_and_mutes_after_the_hold():
    e = playing(perfect_play=True, mode="chords", perfect_hold=0.6, lead_in=0.0)
    assert e.perfect_active()
    assert e.strum(101.0, "down") == [GuitarTrack(101.0, True)]
    assert e.strum(101.2, "up") == []                       # already open: just extends the hold
    assert e.ringing is None                                # our own instrument stays quiet
    assert e.advance(101.7) == []                           # 101.2 + 0.6 = 101.8, not yet
    assert e.advance(102.0) == [GuitarTrack(101.8, False)]
    assert e.advance(103.0) == []
    assert e.strum(105.0) == [GuitarTrack(105.0, True)]     # strumming again reopens it


def test_a_late_event_closes_the_gate_first_and_stopping_the_song_mutes_at_once():
    e = playing(perfect_play=True, mode="chords", perfect_hold=0.6, lead_in=0.0)
    e.strum(101.0)
    assert e.fret_down(110.0, 3) == [GuitarTrack(101.6, False)]
    e.strum(120.0)
    assert e.song_stop(120.2) == [GuitarTrack(120.2, False), SongStop(120.2)]
    assert not e.playing


def test_perfect_play_is_unavailable_without_a_guitar_track_or_a_song():
    e = GuitarEngine(Settings(perfect_play=True, mode="chords"), song=guide(has_track=False))
    e.song_start(0.0, defaults=False)
    assert not e.perfect_active()
    assert e.strum(1.0)[0].__class__ is Play               # falls back to playing the instrument
    assert not GuitarEngine(Settings(perfect_play=True)).perfect_active()


def test_perfect_play_ignores_frets_and_modes():
    e = playing(perfect_play=True, mode="chords", lead_in=0.0)
    e.fret_down(101.0, 5)
    assert e.strum(101.1) == [GuitarTrack(101.1, True)]
    assert e.fret_down(101.2, 6) == []


# ---------------------------------------------------------------- Rhythm mode
def test_rhythm_mode_strums_the_songs_current_chord():
    e = playing(mode="chords")
    assert e.rhythm_active()
    e.fret_down(100.5, 9)                                    # ignored
    (p,) = e.strum(101.0)
    assert (p.group, p.note) == ("major", 50) and not p.legato
    (q,) = e.strum(105.0)                                    # 5 s into the song: second chord
    assert (q.group, q.note) == ("minor", 57)
    assert e.fret_down(105.5, 2) == []                       # no hammer-ons: the song decides
    assert e.strum(109.0)[0].note == 55


def test_rhythm_mode_needs_chords_and_perfect_play_off_or_unavailable():
    assert not playing(mode="notes").rhythm_active()
    assert not playing(mode="chords", perfect_play=True).rhythm_active()      # perfect wins in chords mode
    assert not playing(mode="notes", perfect_play=True).perfect_active()      # but notes mode is just notes
    e = GuitarEngine(Settings(mode="chords", perfect_play=True), song=guide(has_track=False))
    e.song_start(0.0, defaults=False)
    assert e.rhythm_active()                                  # perfect unavailable -> rhythm
    assert not GuitarEngine(Settings(mode="chords")).rhythm_active()           # no song: free style


def test_chords_with_no_song_use_the_frets_and_the_lock():
    e = GuitarEngine(Settings(mode="chords", lock_window=0.35))
    e.fret_down(0.0, 4)
    assert e.strum(0.1)[0].note == 56


# ---------------------------------------------------------------- notes follow the song's key
def test_notes_mode_maps_the_songs_pentatonic_across_the_positions():
    e = playing(mode="notes")
    notes = [e.target(101.0)[1]]
    for f in range(1, 15):
        e.held = [f]
        notes.append(e.target(101.0)[1])
    assert len(notes) == 15
    assert notes[:6] == [62, 64, 66, 69, 71, 74]             # the 5-note set, then the next octave
    assert notes[10] == 62 + 24 and notes[14] == 71 + 24      # 15 positions = exactly three octaves
    e.held = [3]
    assert e.target(107.0)[1] == 67 and e.target(100.1)[1] == 69          # position 3 = 4th note; the set changes 6 s into the song


def test_without_a_song_notes_are_chromatic():
    e = eng()
    e.held = [2]
    assert e.target(0.0)[1] == 42


# ---------------------------------------------------------------- toggles and clicks
def test_mode_toggle_clicks_chords_on_and_notes_off():
    e = eng()
    assert e.toggle_mode(0.0) == [Click(0.0, "on")] and e.s.mode == "chords"
    assert e.toggle_mode(1.0) == [Click(1.0, "off")] and e.s.mode == "notes"


def test_perfect_toggle_clicks_and_refuses_when_unavailable():
    e = GuitarEngine(Settings(), song=guide())
    assert e.toggle_perfect(0.0) == [Click(0.0, "on")] and e.s.perfect_play
    assert e.toggle_perfect(1.0) == [Click(1.0, "off")] and not e.s.perfect_play
    none = eng()
    assert none.toggle_perfect(0.0) == [Click(0.0, "off")] and not none.s.perfect_play
    nt = GuitarEngine(Settings(), song=guide(has_track=False))
    assert nt.toggle_perfect(0.0) == [Click(0.0, "off")] and not nt.s.perfect_play


def test_turning_perfect_play_off_mutes_the_song_guitar():
    e = playing(perfect_play=True, mode="chords", lead_in=0.0)
    e.strum(101.0)
    assert e.toggle_perfect(101.1) == [Click(101.1, "off"), GuitarTrack(101.1, False)]


# ---------------------------------------------------------------- bend and vibrato
def test_bend_and_vibrato():
    e = eng(bend_range=2.0, vibrato_depth=40.0, vibrato_rate=5.0)
    assert e.bend(0.0, 0.5) == [Pitch(0.0, 100.0)]
    assert e.bend(0.1, -3.0) == [Pitch(0.1, -200.0)]          # clamped
    e.bend(0.2, 0.0)
    e.strum(1.0)
    assert e.pitch_cents(1.0) == 0.0
    e.mod(1.0, 1.0)
    assert e.pitch_cents(1.0 + 0.05) == pytest.approx(40.0)    # quarter of a 5 Hz cycle
    assert e.pitch_cents(1.0 + 0.15) == pytest.approx(-40.0)
    e.mod(1.0, 0.5)
    assert e.pitch_cents(1.05) == pytest.approx(20.0)


def test_vibrato_is_silent_with_nothing_ringing():
    e = eng()
    e.mod(0.0, 1.0)
    assert e.pitch_cents(0.05) == 0.0


# ---------------------------------------------------------------- MIDI map
def test_midi_layout_from_f():
    m = MidiMap(first_fret_key=53)                 # F3
    assert sorted(m.frets)[:3] == [53, 55, 57]
    assert m.frets[53] == 1 and m.frets[max(m.frets)] == 14
    assert (m.strum_down, m.strum_up) == (77, 79)                 # F5 and G5: down on the lower key, up on the higher
    assert m.roles["notes_chords"] == (78,)                       # F#5, a black key in the strum area
    assert m.roles["perfect"] == (80, 51)                         # G#5 on a 37-key board, D#3 below the frets on a 32-key one
    assert MidiMap(first_fret_key=41).frets[41] == 1       # any octave
    with pytest.raises(ValueError):
        MidiMap(first_fret_key=60)


def test_every_control_is_reachable_on_32_and_37_keys():
    BLACK = {1, 3, 6, 8, 10}
    for first_c, top in ((48, 79), (48, 84)):               # a 32-key board (C to G) and a 37-key one (C to C)
        m = MidiMap(first_fret_key=first_c + 5)
        assert max(m.frets) <= top and min(m.frets) == first_c + 5
        for role in ("strum_down", "strum_up", "notes_chords", "perfect", "palm", "song_mode", "octave", "octave2"):
            keys = [k for k in m.roles[role] if first_c <= k <= top]
            assert keys, (top, role)
        assert all(k % 12 in BLACK for k in m.roles["notes_chords"] + m.roles["perfect"] + m.roles["song_mode"])
        assert all(k not in m.frets for k in m.key_role)             # no key does two jobs
        assert not (set(k for k in m.key_role) & set(m.frets))


def test_layout_text_names_every_control():
    text = "\n".join(MidiMap().layout_text())
    for word in ("strum down", "strum up", "palm mute", "mode button", "Perfect Play", "octave up", "two octaves"):
        assert word in text


def test_midi_notes_drive_the_engine_and_velocity_zero_is_note_off():
    e, m = eng(), MidiMap()
    assert m.note_on(e, 0.0, 53, 100) == []
    assert e.position == 1
    (p,) = m.note_on(e, 0.1, m.strum_down, 90)
    assert p.vel == 90 and p.note == e.map.note(1)
    (q,) = m.note_on(e, 1.0, 55, 100)
    assert q.legato
    (r,) = m.note_on(e, 1.1, 55, 0)                        # note-on with velocity 0 = release: pull-off to fret 1
    assert r.legato and r.note == e.map.note(1)
    m.note_on(e, 2.0, m.palm_key, 100)
    assert e.palm
    m.note_off(e, 2.1, m.palm_key)
    assert not e.palm


def test_midi_pitch_wheel_and_mod_wheel():
    e, m = eng(bend_range=2.0), MidiMap()
    assert m.pitch_wheel(e, 0.0, 8192) == [Pitch(0.0, 0.0)]
    assert m.pitch_wheel(e, 0.0, 16383)[0].cents == pytest.approx(200.0, abs=0.1)
    assert m.pitch_wheel(e, 0.0, 0)[0].cents == pytest.approx(-200.0)
    m.control(e, 0.0, 1, 127)
    assert e.mod_depth == 1.0
    assert m.control(e, 0.0, 7, 100) == []


# ---------------------------------------------------------------- renderer (needs the real data)
def _guitar_pji():
    root = os.environ.get("PJ_DATA")
    if not root:
        return None
    files = sorted(glob.glob(os.path.join(root, "instruments", "*.pji")))
    return files


def test_render_commands_with_a_real_instrument():
    np = pytest.importorskip("numpy")
    files = _guitar_pji()
    if not files:
        pytest.skip("set PJ_DATA to the Paper Jamz data folder")
    from paperjamz.sim import Instrument, render_commands
    from paperjamz import pji
    inst = None
    for f in files:
        i = pji.parse(open(f, "rb").read())
        if i["sig"] == "PJIG":
            inst = Instrument(f)
            break
    assert inst is not None
    e = eng(early=0.06, floor=0.30)
    cmds = e.strum(0.0) + e.fret_down(1.0, 2) + e.fret_up(1.3, 2) + e.mute(2.0)
    quiet = render_commands(inst, cmds, out_rate=9375, tail=0.5)
    clicked = render_commands(inst, cmds + e.toggle_mode(2.1) + e.toggle_mode(2.3), out_rate=9375, tail=0.5)
    assert np.abs(quiet[int(2.05 * 9375):]).max() == 0 and np.abs(clicked[int(2.05 * 9375):]).max() > 0
    out = quiet
    assert len(out) == int((2.0 + 0.5) * 9375) + 1
    assert np.abs(out[:2000]).max() > 0
    assert np.abs(out[-1000:]).max() == 0                 # silence after the mute and its fade
    full = inst.voice("note", 48, "down", 9375)
    late = inst.voice("note", 48, "down", 9375, start=0.5)
    assert len(full) - len(late) == int(0.5 * 9375)


def test_midi_toggle_keys_click():
    e, m = GuitarEngine(Settings(), song=guide()), MidiMap()
    assert m.note_on(e, 0.0, m.mode_key, 100) == [Click(0.0, "on")]
    assert m.note_on(e, 1.0, m.perfect_key, 100) == [Click(1.0, "on")]
    assert m.note_off(e, 1.1, m.perfect_key) == []          # releasing a toggle does nothing
    assert m.note_on(e, 2.0, 51, 100) == [Click(2.0, "off")]  # the 32-key position of the Perfect Play toggle


def test_octave_keys_through_midi():
    e, m = eng(), MidiMap()
    e.strum(0.0)
    assert m.note_on(e, 1.0, m.octave_key, 100)[0].note == 52
    assert m.note_on(e, 1.1, m.roles["octave2"][0], 100)[0].note == 64
    assert m.note_off(e, 1.2, m.roles["octave2"][0])[0].note == 52
    assert m.note_off(e, 1.3, m.octave_key)[0].note == 40


def test_real_songs_perfect_play_availability_and_guides():
    root = os.environ.get("PJ_DATA")
    if not root:
        pytest.skip("set PJ_DATA to the Paper Jamz data folder")
    from paperjamz import pjs
    want = {"BestIsYetToCome": True, "CheckItOut": True, "ImBored": True, "KungFuYu": True, "LowWound": True,
            "NeverComingBack": True, "WhenDownComes": True, "LoveKaraoke": False, "Mysterio": False, "Scared": False}
    for name, has in want.items():
        g = SongGuide.from_song(pjs.parse(open(os.path.join(root, "songs", name + "_guitar.pjs"), "rb").read()))
        assert g.perfect_available is has, name
        assert g.chords and g.keys and all(len(k) == 5 for _, k in g.keys), name
        assert bool(g.cues) is has, name                       # cues exist exactly when there is a guitar track
        q, root_row = g.chord_at(0.0)
        assert q in ("major", "minor") and 30 <= root_row <= 99


# ---------------------------------------------------------------- the mode button and the song slots
def moded(**kw):
    e = eng(**kw)
    e.filled = frozenset({0, 2})
    e.slot_labels = ("Check It Out (3:00)", "empty", "Scared (3:10)")
    return e


def test_mode_button_plays_the_muted_low_e_chord_and_opens_the_menu():
    e = moded()
    e.strum(0.0)
    out = e.mode_press(1.0)
    assert out[0] == Stop(1.0)
    play = out[1]
    assert (play.group, play.note, play.art) == ("major", 52, "palm_down") and not play.legato
    assert isinstance(out[2], Notice) and "Fret 1: Check It Out" in out[2].text and "Fret 2: empty" in out[2].text
    assert e.state == "select" and e.ringing is None


def test_menu_frets_pick_songs_and_the_empty_slot_says_so():
    e = moded()
    e.mode_press(0.0)
    assert e.fret_down(1.0, 1) == [SongStart(1.0, 0)] and e.state == "song"
    e = moded()
    e.mode_press(0.0)
    out = e.fret_down(1.0, 2)
    assert out[0] == Click(1.0, "off") and "Slot 2 is empty" in out[1].text and e.state == "select"
    assert e.fret_down(2.0, 3) == [SongStart(2.0, 2)]


def test_menu_ignores_other_frets_and_strums_and_holds_nothing():
    e = moded()
    e.mode_press(0.0)
    assert e.fret_down(1.0, 9) == [] and e.strum(1.1) == [] and e.held == []
    assert e.state == "select"


def test_fret_4_plays_the_muted_chord_on_g_sharp_and_returns_to_free_style():
    e = moded()
    e.mode_press(0.0)
    out = e.fret_down(1.0, 4)
    play = [c for c in out if isinstance(c, Play)][0]
    assert (play.group, play.note, play.art) == ("major", 56, "palm_down")
    assert play.note % 12 == 8                                                     # G#
    assert e.state == "free" and not e.playing
    assert e.strum(2.0)[0].note == 40                                              # free style again


def test_fret_4_also_stops_a_playing_song():
    e = GuitarEngine(Settings(), song=guide())
    e.filled = frozenset({0})
    e.song_start(0.0)
    e.mode_press(1.0)
    out = e.fret_down(2.0, 4)
    assert any(isinstance(c, SongStop) for c in out) and e.state == "free" and not e.playing


def test_palm_mute_stops_the_song_only_when_mode_was_pressed():
    e = GuitarEngine(Settings(), song=guide())
    e.filled = frozenset({0})
    e.song_start(0.0)
    assert e.state == "song"
    out = e.palm_mute(5.0, True)                           # during a song it is just a palm mute
    assert not any(isinstance(c, SongStop) for c in out) and e.playing and e.state == "song"
    e.palm_mute(5.5, False)
    e.mode_press(6.0)                                      # with the menu open it stops the song
    out = e.palm_mute(7.0, True)
    assert any(isinstance(c, SongStop) for c in out) and e.state == "free" and not e.playing
    e2 = moded()
    e2.mode_press(0.0)                                     # menu open, no song: palm mute closes it
    e2.palm_mute(1.0, True)
    assert e2.state == "free"
    e3 = eng()
    assert e3.palm_mute(0.0, True) == [] and e3.state == "free"                   # free style: nothing to stop


def test_pressing_mode_again_closes_the_menu():
    e = moded()
    e.mode_press(0.0)
    e.mode_press(1.0)
    assert e.state == "free"
    e.song_start(2.0)
    e.mode_press(3.0)
    assert e.state == "select"
    e.mode_press(4.0)
    assert e.state == "song" and e.playing


def test_picking_another_song_stops_the_current_one_first():
    e = moded()
    e.song = guide()
    e.song_start(0.0)
    e.mode_press(1.0)
    out = e.fret_down(2.0, 3)
    assert [type(c) for c in out if isinstance(c, (SongStop, SongStart))] == [SongStop, SongStart]


def test_mode_button_through_midi_on_a_32_key_layout():
    e, m = moded(), MidiMap()
    assert any(isinstance(c, Play) for c in m.note_on(e, 0.0, 49, 100))          # C#3, below the frets
    assert e.state == "select"


def test_palm_mute_cuts_the_muted_mode_chord_too():
    e = moded()
    out = e.mode_press(0.0)
    assert not any(isinstance(c, Stop) for c in out)             # nothing was ringing before it
    assert e.palm_mute(0.5, True)[0] == Stop(0.5)                # the muted chord is cut with the menu
    e2 = moded()
    e2.mode_press(0.0)
    e2.strum(0.1)                                                # ignored in the menu: nothing new rings
    assert e2.mute(0.2) == [Stop(0.2)]


# ---------------------------------------------------------------- song start defaults, lead-in, guide
def test_a_song_starts_in_chords_with_perfect_play_or_rhythm_when_it_has_no_guitar_track():
    e = GuitarEngine(Settings(), song=guide(has_track=True))
    e.song_start(0.0)
    assert e.s.mode == "chords" and e.s.perfect_play and e.perfect_active() and not e.rhythm_active()
    e2 = GuitarEngine(Settings(), song=guide(has_track=False))
    e2.song_start(0.0)
    assert e2.s.mode == "chords" and not e2.s.perfect_play and e2.rhythm_active() and not e2.perfect_active()


def test_the_free_style_settings_come_back_when_the_song_stops():
    e = GuitarEngine(Settings(mode="notes", perfect_play=False), song=guide())
    e.song_start(0.0)
    e.toggle_mode(1.0)                                         # chosen by hand during the song: notes
    assert e.s.mode == "notes"
    e.song_stop(2.0)
    assert e.s.mode == "notes" and not e.s.perfect_play
    e.s = e.s.with_(mode="chords")
    e.song_start(3.0)
    e.song_stop(4.0)
    assert e.s.mode == "chords"


def test_the_songs_guitar_track_starts_at_once_and_stays_until_the_first_strum():
    e = GuitarEngine(Settings(lead_in=10.0, perfect_hold=0.6, perfect_rule="hold"), song=guide())
    assert e.song_start(100.0) == [GuitarTrack(100.0, True)]
    assert e.advance(105.0) == [] and e._gate                  # still waiting for you to start strumming
    assert e.strum(106.0) == []                                # open already: this strum starts the normal hold
    assert e.advance(106.5) == [] and e.advance(107.0) == [GuitarTrack(106.6, False)]
    e2 = GuitarEngine(Settings(lead_in=10.0, perfect_rule="hold"), song=guide())
    e2.song_start(100.0)
    assert e2.advance(111.0) == [GuitarTrack(110.0, False)]    # never strummed: it gives up after the lead-in
    assert e2.strum(112.0) == [GuitarTrack(112.0, True)]


def test_rhythm_mode_has_no_guide_and_no_lead_in():
    e = GuitarEngine(Settings(), song=guide(has_track=False))
    assert e.song_start(0.0) == []


def test_notes_mode_plays_the_songs_guitar_track_quietly_underneath():
    e = GuitarEngine(Settings(mode="notes", guide_gain=0.35), song=guide())
    assert e.song_start(0.0, defaults=False) == [GuitarTrack(0.0, True, 0.35)]
    out = e.toggle_mode(1.0)                                   # to chords: the guide goes, Perfect Play will use the track
    assert GuitarTrack(1.0, False) in out
    out = e.toggle_mode(2.0)                                   # back to notes
    assert out[-1] == GuitarTrack(2.0, True, 0.35)
    assert GuitarEngine(Settings(mode="notes"), song=guide(has_track=False)).song_start(0.0, defaults=False) == []


def test_going_to_notes_closes_perfect_plays_gate_first():
    e = playing(perfect_play=True, mode="chords", lead_in=0.0)
    e.strum(101.0)
    out = e.toggle_mode(101.1)
    assert out[1] == GuitarTrack(101.1, False) and out[-1] == GuitarTrack(101.1, True, 0.35)


# ---------------------------------------------------------------- reading the scale
def test_scale_note_handles_any_size_and_spread():
    from paperjamz.guitar_engine import scale_note
    penta = [62, 64, 66, 69, 71]
    assert [scale_note(penta, i) for i in range(7)] == [62, 64, 66, 69, 71, 74, 76]
    major7 = [64, 66, 68, 69, 71, 73, 75]                       # a seven-note scale, as the mic and drum tracks carry
    assert [scale_note(major7, i) for i in range(9)] == [64, 66, 68, 69, 71, 73, 75, 76, 78]
    assert scale_note(major7, 14) == 88                           # exactly two octaves up
    six = [60, 62, 64, 67, 69, 70]
    assert [scale_note(six, i) for i in range(7)] == [60, 62, 64, 67, 69, 70, 72]
    wide = [60, 62, 64, 65, 67, 69, 71, 72, 74]                 # spans more than an octave and repeats C and D
    assert [scale_note(wide, i) for i in range(8)] == [60, 62, 64, 65, 67, 69, 71, 72]
    assert scale_note([60], 3) == 96                            # a one-note set repeats by octaves
    assert scale_note([61, 68], 2) == 73


def test_notes_mode_follows_a_seven_note_set_over_two_octaves_and_a_note():
    g = SongGuide(chords=[(0.0, 50, "major")], keys=[(0.0, [64, 66, 68, 69, 71, 73, 75])], has_guitar_track=True)
    e = GuitarEngine(Settings(mode="notes"), song=g)
    e.song_start(0.0, defaults=False)
    notes = []
    for f in range(0, 15):
        e.held = [f] if f else []
        notes.append(e.target(1.0)[1])
    assert notes[:8] == [64, 66, 68, 69, 71, 73, 75, 76]
    assert notes[14] == 88


def test_key_changes_does_not_report_a_scale_written_a_note_at_a_time():
    from paperjamz import pjs
    T = 18750
    ev = [(0, 0x91, 60, 100, 0), (100, 0x91, 62, 100, 0), (200, 0x91, 64, 100, 0), (300, 0x91, 67, 100, 0),
          (400, 0x91, 69, 100, 0), (20 * T, 0x81, 60, 0, 0)]
    song = {"events": [(0, ev)]}
    kc = pjs.key_changes(song)
    assert kc[0] == (pytest.approx(400 / T), [60, 62, 64, 67, 69])
    assert len(kc) == 2 and kc[1][1] == [62, 64, 67, 69]
    assert pjs.key_changes(song, settle=0.0)[0] == (0.0, [60])           # strict reading still available


# ---------------------------------------------------------------- hammer-ons and pull-offs: every case
LEN = {("note", 40): 5.0, ("note", 41): 5.0, ("note", 42): 5.0, ("note", 43): 5.0, ("note", 52): 1.0, ("note", 53): 1.0,
       ("major", 52): 8.0, ("major", 53): 8.0, ("minor", 53): 8.0, ("major", 56): 0.5}


def lens(group, note, art):
    return LEN.get((group, note), 5.0)


def leg(**kw):
    e = eng(**kw)
    e.length_of = lens
    return e


def test_hammer_on_is_refused_when_the_new_note_has_no_length_left_at_that_position():
    e = leg(early=0.2, floor=0.3)
    e.fret_down(0.0, 12)                                       # fret 12 = row 52, a short high note of 1 s
    e.fret_up(0.0, 12)
    e.strum(0.0)                                               # open string, a long low note of 5 s
    assert e.fret_down(0.5, 12)                                # early on, the short note still has length: accepted
    e.fret_up(0.6, 12)
    assert e.ringing[:2] == ("note", 40)
    assert e.fret_down(2.0, 12) == []                          # at 2 s the short one has run out: not accepted
    assert e.ringing[:2] == ("note", 40)                       # the low note carries on
    assert e.fret_up(2.2, 12) == []                            # and letting go changes nothing either


def test_pull_off_is_refused_once_the_ringing_note_has_finished():
    e = leg(early=0.2, floor=0.3)
    e.fret_down(0.0, 12)
    e.strum(0.0)                                               # the short high note, 1 s
    assert e.fret_up(0.5, 12)[0].note == 40                    # pull-off to the open string while it still rings
    e2 = leg(early=0.2, floor=0.3)
    e2.fret_down(0.0, 12)
    e2.strum(0.0)
    assert e2.fret_up(2.0, 12) == []                           # finished: nothing to pull off from
    assert e2.ringing is None
    assert e2.fret_down(2.5, 1) == []                          # and no hammer-on either; only a strum sounds again
    assert e2.strum(3.0)[0].note == 41


def test_both_recordings_must_have_length_for_a_change_to_be_accepted():
    e = leg(early=0.2, floor=0.3, end_margin=0.1)
    e.strum(0.0)
    assert e.fret_down(0.4, 1)[0].start == pytest.approx(0.3)          # both long: accepted, from the floor
    short = leg(early=0.2, floor=0.3, end_margin=0.1)
    short.fret_down(0.0, 12)
    short.strum(0.0)
    assert short.fret_up(0.95, 12) == []                       # 0.95 s of a 1 s note, margin 0.1: finished


def test_a_note_cannot_turn_into_a_chord_or_back():
    e = leg(mode="chords", chord_settle=0.0, lock_window=5.0)
    e.strum(0.0)
    e.toggle_mode(0.5)                                         # chords -> notes while a chord rings
    assert e.fret_down(1.0, 3) == []                           # a note can't continue a chord's recording
    assert e.ringing[0] == "major"
    assert e.strum(2.0)[0].group == "note"                     # the next strum plays the note


def test_octave_change_is_a_legato_change_with_the_same_rules():
    e = leg(early=0.2, floor=0.3)
    e.strum(0.0)
    assert e.octave(0.5, True)[0].note == 52                   # row 52 is only 1 s long, but 0.5 s in it still has length
    e = leg(early=0.2, floor=0.3)
    e.strum(0.0)
    assert e.octave(2.0, True) == []                           # the short octave-up note has already finished


def test_the_start_creeps_back_further_each_quick_repeat_and_never_before_the_floor():
    e = leg()                                                  # defaults: early 0.2, floor 0.3
    e.strum(0.0)
    starts, t = [], 0.4
    for i in range(10):
        cmds = e.fret_down(t, 1) if i % 2 == 0 else e.fret_up(t, 1)
        starts.append(cmds[0].start)
        t += 0.1
    assert starts[0] == pytest.approx(0.3)                     # 0.4 - 0.2 = 0.2, held at the floor
    assert Settings().early == 0.20 and Settings().floor == 0.30
    e2 = leg(early=0.2, floor=0.0)
    e2.strum(0.0)
    a = e2.fret_down(1.0, 1)[0].start
    b = e2.fret_up(1.1, 1)[0].start
    c = e2.fret_down(1.2, 1)[0].start
    assert a == pytest.approx(0.8) and b == pytest.approx(0.7) and c == pytest.approx(0.6)       # creeping earlier


def test_nothing_ringing_means_fret_changes_only_set_the_pending_position():
    e = leg()
    assert e.fret_down(0.0, 5) == [] and e.fret_up(0.1, 5) == []
    e.strum(1.0)
    assert e.mute(1.1) == [Stop(1.1)]
    assert e.fret_down(1.2, 5) == []


def test_perfect_rhythm_and_the_menu_ignore_fret_changes():
    e = leg()
    e.filled = frozenset({0})
    e.strum(0.0)
    e.mode_press(0.5)
    assert e.fret_down(0.6, 4) != []                           # fret 4 in the menu is a menu choice
    r = playing(mode="chords")
    r.strum(101.0)
    assert r.fret_down(101.1, 3) == []


# ---------------------------------------------------------------- rhythm mode: strumming a little early
def rhythm(**kw):
    e = GuitarEngine(Settings(mode="chords", lock_window=0.35, early=0.2, floor=0.3, **kw), song=guide(has_track=False))
    e.song_start(100.0, defaults=False)
    return e


def test_an_early_strum_moves_to_the_right_chord_when_the_song_gets_there():
    e = rhythm()
    (p,) = e.strum(103.8)                                       # 0.2 s before the change at song time 4.0
    assert (p.group, p.note) == ("major", 50) and not p.legato
    assert e.advance(103.95) == []                              # the song has not changed chord yet
    (c,) = e.advance(104.05)
    assert (c.group, c.note, c.legato) == ("minor", 57, True) and c.t == pytest.approx(104.0)
    assert c.start == pytest.approx(max(0.3, 0.2 - 0.2))
    assert e.advance(104.5) == []                               # once


def test_a_strum_too_early_stays_on_the_old_chord_and_a_late_one_is_not_changed():
    e = rhythm()
    e.strum(103.4)                                              # 0.6 s early: outside the 0.35 s window
    assert e.advance(104.1) == []
    assert e.ringing[:2] == ("major", 50)
    assert e.strum(104.2)[0].note == 57                         # the next strum is on the new chord
    l = rhythm()
    assert l.strum(104.1)[0].note == 57                         # strummed after the change: already the new chord
    assert l.advance(108.1) == []                               # (the change at 8 s is 3.9 s away: not followed)


def test_a_run_of_early_changes_chains_because_each_change_restarts_the_window():
    e = rhythm()
    e.strum(103.8)
    assert e.advance(104.05)[0].note == 57
    g = SongGuide(chords=[(0.0, 50, "major"), (4.0, 57, "minor"), (4.2, 55, "major")], has_guitar_track=False)
    e2 = GuitarEngine(Settings(mode="chords", lock_window=0.35, early=0.2, floor=0.3), song=g)
    e2.song_start(0.0, defaults=False)
    e2.strum(3.9)
    assert e2.advance(4.05)[0].note == 57
    assert e2.advance(4.25)[0].note == 55


def test_lookahead_lets_a_strum_just_before_a_change_play_the_new_chord_at_once():
    e = rhythm(rhythm_lookahead=0.25)
    (p,) = e.strum(103.8)
    assert (p.group, p.note) == ("minor", 57)
    assert rhythm(rhythm_lookahead=0.1).strum(103.8)[0].note == 50


def test_rhythm_follow_is_off_in_notes_mode_and_with_perfect_play():
    e = GuitarEngine(Settings(mode="notes"), song=guide(has_track=False))
    e.song_start(0.0, defaults=False)
    e.strum(3.9)
    assert e.advance(4.1) == []


# ---------------------------------------------------------------- the menu and covered slots
def test_a_covered_slot_is_not_selectable_and_an_empty_one_starts_nothing():
    e = moded()
    e.filled, e.covered = frozenset({0}), frozenset({1})
    e.mode_press(0.0)
    out = e.fret_down(1.0, 2)
    assert out[0] == Click(1.0, "off") and "part of the song in the slot to its left" in out[1].text and e.state == "select"
    out = e.fret_down(2.0, 3)
    assert out[0] == Click(2.0, "off") and "Slot 3 is empty" in out[1].text
    assert not any(isinstance(c, SongStart) for c in e.fret_down(3.0, 3) + e.fret_down(3.1, 2))
    assert e.fret_down(4.0, 1) == [SongStart(4.0, 0)]


# ---- Perfect Play and the strum markers (the rule as the user found it on the unit)
def marker_engine():
    g = SongGuide(chords=[(0.0, 50, "major")], cues=[2.0, 4.0, 6.0], has_guitar_track=True)
    e = GuitarEngine(Settings(perfect_play=True, mode="chords"), song=g)
    assert e.song_start(100.0, defaults=False) == [GuitarTrack(100.0, True)]   # the song's guitar plays from the start
    return e


def test_no_strum_before_the_first_marker_and_the_guitar_track_stops_there():
    e = marker_engine()
    assert e.advance(101.9) == []
    assert e.advance(102.5) == [GuitarTrack(102.0, False)]


def test_a_strum_before_a_marker_carries_the_track_to_the_next_marker_which_then_needs_its_own_strum():
    e = marker_engine()
    assert e.strum(101.5) == []                       # already playing; this strum is for the marker at 2.0
    assert e.advance(103.0) == []                     # marker 2.0 was hit
    assert e.advance(104.5) == [GuitarTrack(104.0, False)]   # nothing since: it stops at marker 4.0


def test_a_strum_exactly_on_a_marker_counts_for_it():
    e = marker_engine()
    e.strum(101.5)
    assert e.strum(104.0) == []
    assert e.advance(105.0) == []                     # marker 4.0 hit by the strum on it
    assert e.advance(106.5) == [GuitarTrack(106.0, False)]


def test_a_strum_after_the_track_stopped_plays_it_through_the_next_marker():
    e = marker_engine()
    e.advance(102.5)                                  # stopped at 2.0
    assert e.strum(103.0) == [GuitarTrack(103.0, True)]
    assert e.advance(104.5) == []                     # the strum landed before marker 4.0, so that marker is hit
    assert e.advance(106.5) == [GuitarTrack(106.0, False)]   # and 6.0 needs another strum


def test_the_hold_rule_is_still_available():
    g = SongGuide(chords=[(0.0, 50, "major")], cues=[2.0, 4.0, 6.0], has_guitar_track=True)
    e = GuitarEngine(Settings(perfect_play=True, mode="chords", perfect_rule="hold", lead_in=0.0), song=g)
    e.song_start(100.0, defaults=False); e.advance(100.0)
    assert e.strum(101.0) == [GuitarTrack(101.0, True)]
    assert e.advance(102.0) == [GuitarTrack(101.6, False)]


def test_a_song_without_cues_falls_back_to_the_hold_rule():
    g = SongGuide(chords=[(0.0, 50, "major")], cues=[], has_guitar_track=True)
    e = GuitarEngine(Settings(perfect_play=True, mode="chords", lead_in=0.0), song=g)
    e.song_start(100.0, defaults=False); e.advance(100.0)
    assert e.strum(101.0) == [GuitarTrack(101.0, True)]
    assert e.advance(102.0) == [GuitarTrack(101.6, False)]
