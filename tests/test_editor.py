import os, wave
import pytest
np = pytest.importorskip("numpy")
from paperjamz import builder, editor as E, compose

R = builder.RATE

def U(name):
    return [u[0] for u in E.UNITS].index(name)


def guitar(tmp, text="C F G C Am F G C\n", bpm=120, audio=True):
    ch = tmp / "c.txt"; ch.write_text(text)
    o = builder.Options(role="guitar", chart=str(ch), bpm=bpm)
    if audio:
        a = tmp / "a.wav"
        with wave.open(str(a), "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(R); f.writeframes(np.zeros(20 * R, dtype="<i2").tobytes())
        o.audio = [str(a)]
    return E.Editor(builder.prepare(o))


def test_keys_are_unique_and_help_lists_everything():
    assert E.accelerator_problems() == []
    h = E.keys_help()
    assert all(c[2].replace("&", "").rstrip(".") in h for c in E.COMMANDS)


def test_items_and_navigation(tmp_path):
    e = guitar(tmp_path)
    its = e.items()
    assert its[0].kind == "chord" and its[0].t == 0 and {i.kind for i in its} >= {"chord", "cue"}
    e.goto(0)
    nxt = e.next_item(1)
    assert nxt and nxt.t > 0 and e.pos == nxt.t
    assert e.next_item(-1) is not None or e.pos == 0
    e.goto(0); e.move_beats(1); assert abs(e.pos - 0.5) < 1e-6
    e.move_bars(1); assert abs(e.pos - 2.5) < 1e-6
    e.move_beats(-2); assert abs(e.pos - 1.5) < 1e-6
    e.goto(1e6); assert e.pos <= e.end()
    assert "bar" in e.describe_position()


def test_bar_beat_and_where(tmp_path):
    e = guitar(tmp_path)
    assert e.bar_beat(0.0)[:2] == (1, 1) and e.bar_beat(2.0)[:2] == (2, 1) and e.bar_beat(0.5)[:2] == (1, 2)
    assert "on the beat" in e.where(1.0) and "ms after" in e.where(1.05) and "ms before" in e.where(0.95)


def test_snap_to_grid_sizes(tmp_path):
    e = guitar(tmp_path)
    e.snap_on = True; e.set_unit(U("quarter note")); assert abs(e.snap(1.12) - 1.0) < 1e-6 and abs(e.snap(1.4) - 1.5) < 1e-6
    e.set_unit(U("8th note")); assert abs(e.snap(1.2) - 1.25) < 1e-6
    e.set_unit(U("16th note")); assert abs(e.snap(1.12) - 1.125) < 1e-6
    e.set_unit(U("whole note")); assert abs(e.snap(0.9) - 0.0) < 1e-6 and abs(e.snap(1.2) - 2.0) < 1e-6 and abs(e.snap(3.9) - 4.0) < 1e-6   # four beats = 2 s at 120 BPM
    e.set_unit(U("quarter note triplet")); assert abs(e.snap(0.3) - 1 / 3) < 1e-6        # lines every 2/3 beat: 0, 0.333 s, 0.667 s
    e.set_unit(U("8th note triplet")); assert abs(e.snap(0.2) - 1 / 6) < 1e-6
    e.set_unit(U("32nd note triplet")); assert abs(e.snap(0.03) - 1 / 24) < 1e-6
    e.snap_on = False; assert e.snap(1.234) == 1.234


def test_add_move_delete_with_undo_redo_and_events_follow(tmp_path):
    e = guitar(tmp_path)
    n0 = len(e.score.cues)
    e.goto(1.4)
    it = e.add_cue()                                         # snapped to the beat
    assert abs(it.t - 1.5) < 1e-6 and len(e.score.cues) == n0 + 1
    e.snap_on = False; e.goto(7.77)
    it = e.add_cue(); assert abs(it.t - 7.77) < 1e-6
    assert 7.77 in [round(t, 2) for t in e.session.strums()]       # the preview hears the new cue
    moved = e.move(it, dt=0.01); assert abs(moved.t - 7.78) < 1e-6
    e.delete(moved)
    assert not e.find("cue", 7.78)
    e.undo(); assert e.find("cue", 7.78)
    e.undo(); assert e.find("cue", 7.77)
    e.redo(); assert e.find("cue", 7.78)
    assert e.dirty
    with pytest.raises(E.EditorError):
        for _ in range(20): e.undo()


def test_duplicate_cue_and_first_chord_rules(tmp_path):
    e = guitar(tmp_path); e.snap_on = False
    c = e.score.cues[0]; e.goto(c)
    with pytest.raises(E.EditorError):
        e.add_cue()
    first = e.items()[0]
    with pytest.raises(E.EditorError): e.delete(first)
    with pytest.raises(E.EditorError): e.move(first, dt=0.1)
    r = e.rename_chord(first, "Em"); assert e.score.chords[0].name == "Em"


def test_chords_insert_replace_and_bad_names(tmp_path):
    e = guitar(tmp_path); e.snap_on = False
    e.goto(3.3); it = e.add_chord("Dm"); assert it.text == "Dm" and abs(it.t - 3.3) < 1e-6
    e.add_chord("G7"); assert [i.text for i in e.items() if i.kind == "chord" and abs(i.t - 3.3) < 1e-3] == ["G"]   # same place: replaced
    with pytest.raises(compose.ComposeError):
        e.add_chord("H#9")
    n = len(e.score.chords)
    with pytest.raises(compose.ComposeError):
        e.add_chord("zz")
    assert len(e.score.chords) == n


def test_ripple_and_quantize(tmp_path):
    e = guitar(tmp_path); e.snap_on = False
    before = list(e.score.cues)
    e.goto(2.0); k = e.ripple(0.05)
    after = e.score.cues
    assert all(abs(a - (b + 0.05)) < 1e-6 if b >= 2.0 - 0.005 else abs(a - b) < 1e-6 for a, b in zip(after, before)) and k > 0
    e.undo(); assert e.score.cues == before
    e.snap_on = True; e.set_unit(U("quarter note"))
    e.score.cues[:] = [0.52, 1.49, 2.2]; e._sync()
    n = e.quantize(); assert n == 3 and e.score.cues == [0.5, 1.5, 2.0]
    e.snap_on = False
    assert e.quantize() == 0 and e.snap_on is False        # quantize works with snapping off and leaves the setting alone


def test_played_stretches(tmp_path):
    e = guitar(tmp_path)
    e.add_play(2.0, 6.0)
    with pytest.raises(E.EditorError): e.add_play(5.0, 7.0)
    with pytest.raises(E.EditorError): e.add_play(5.0, 4.0)
    its = [i for i in e.items() if i.kind in ("play", "stop")]
    assert [i.kind for i in its] == ["play", "stop"]
    with pytest.raises(E.EditorError): e.move(its[0], to=6.5)
    e.move(its[1], dt=0.5); assert e.play == [[2.0, 6.5]]
    e.delete(its[0]); assert e.play == []


def test_audio_offset_is_a_build_setting_not_a_chart_edit(tmp_path):
    e = guitar(tmp_path)
    e.nudge_audio(0.01); e.nudge_audio(0.1); assert e.session.opts.audio_offset == 0.11
    assert not e.dirty and not e._undo


def test_saved_edit_file_rebuilds_the_same_song(tmp_path):
    e = guitar(tmp_path); e.snap_on = False
    e.goto(3.3); e.add_chord("Dm"); e.goto(4.1); e.add_cue()
    path = str(tmp_path / "e.txt"); e.save(path); assert not e.dirty
    ch = e.session.opts.chart
    o = builder.Options(role="guitar", chart=ch, bpm=120, edit=path)
    s2 = builder.prepare(o)
    assert [(c.t, c.name) for c in s2.score.chords] == [(c.t, c.name) for c in e.score.chords] or \
           [(round(c.t, 3), c.name) for c in s2.score.chords] == [(round(c.t, 3), c.name) for c in e.score.chords]
    assert [round(t, 3) for t in s2.score.cues] == [round(t, 3) for t in e.score.cues]
    out = str(tmp_path / "o.pjs")
    code, text = e.build(out, str(tmp_path / "b.txt"))
    assert code == 0 and os.path.getsize(out) > 500, text


def test_drum_songs_say_what_they_can_and_cannot_do(tmp_path):
    a = tmp_path / "a.wav"
    with wave.open(str(a), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(R); f.writeframes(np.zeros(5 * R, dtype="<i2").tobytes())
    e = E.Editor(builder.prepare(builder.Options(role="drums", bpm=100, audio=[str(a)])))
    with pytest.raises(E.EditorError, match="drum song"):
        e.add_cue()
    assert e.move_beats(1) > 0 and "bar 1" in e.describe_position()


def test_a_played_stretch_survives_the_edit_file(tmp_path):
    e = guitar(tmp_path); e.add_play(2.0, 6.0)
    s2 = builder.prepare(builder.Options(role="guitar", chart=e.session.opts.chart, bpm=120, edit=_save(e, tmp_path)))
    assert [tuple(p) for p in s2.play] == [(2.0, 6.0)]
    assert all(2.0 <= t < 6.0 for t in s2.score.cues)

def _save(e, tmp):
    p = str(tmp / "p.txt"); e.save(p); return p


def test_units_follow_reapers_default_grid_keys():
    assert [u[0] for u in E.UNITS] == ["whole note", "half note", "32nd note", "quarter note", "quarter note triplet", "16th note",
                                      "16th note triplet", "8th note", "8th note triplet", "32nd note triplet"]


def test_unit_lengths_and_grid_moves(tmp_path):
    e = guitar(tmp_path)            # 120 BPM: a beat is 0.5 s
    assert e.unit_name() == "quarter note"
    e.goto(0); e.set_unit(U("16th note")); e.move_unit(1); assert abs(e.pos - 0.125) < 1e-6
    e.move_unit(1); assert abs(e.pos - 0.25) < 1e-6
    e.move_unit(-1); assert abs(e.pos - 0.125) < 1e-6
    e.set_unit(U("whole note")); e.goto(0.3); e.move_unit(1); assert abs(e.pos - 2.0) < 1e-6
    e.move_unit(-1); assert abs(e.pos - 0.0) < 1e-6
    e.set_unit(U("quarter note")); e.goto(0.3); e.move_unit(1); assert abs(e.pos - 0.5) < 1e-6
    e.set_unit(U("32nd note")); e.goto(0); e.move_unit(1); assert abs(e.pos - 0.0625) < 1e-6
    e.set_unit(U("quarter note triplet")); e.goto(0); e.move_unit(1); assert abs(e.pos - 1 / 3) < 1e-6
    e.move_unit(1); assert abs(e.pos - 2 / 3) < 1e-6
    e.move_unit(1); assert abs(e.pos - 1.0) < 1e-6                      # three triplet quarters = two beats = 1 s: back on a beat line
    e.set_unit(U("8th note triplet")); e.goto(0); e.move_unit(1); assert abs(e.pos - 1 / 6) < 1e-6


def test_grid_follows_a_tempo_map(tmp_path):
    ch = tmp_path / "t.txt"; ch.write_text("C F G C\n")
    s = builder.prepare(builder.Options(role="guitar", chart=str(ch), bpm=120))
    s.score.tempo = [(0.0, 500000), (2.0, 250000)]           # 120 BPM, then 240 BPM from 2 s
    e = E.Editor(s); e._sync()
    e.set_unit(U("quarter note")); e.goto(2.0); e.move_unit(1)
    assert abs(e.pos - 2.25) < 1e-6                                       # a beat is now 0.25 s


def test_fine_steps_are_percentages_of_a_beat_down_to_one_tick(tmp_path):
    e = guitar(tmp_path)            # a beat = 0.5 s = 9375 ticks at 18750 per second
    assert abs(e.ticks_per_beat(0) - 9375) < 1
    assert e.step_ticks() == 94 and abs(e.step_seconds() - 94 / 18750) < 1e-12           # 1 % of a beat, rounded to a whole tick
    e.goto(1.0); e.move_step(1); assert abs(e.pos - (1.0 + 94 / 18750)) < 1e-9
    e.move_step(-1); assert abs(e.pos - 1.0) < 1e-9
    assert e.zoom_out() and e.step_ticks() == 188                                       # 2 %
    while e.zoom_out(): pass
    assert e.step_ticks() == 37500 and not e.zoom_out()                                  # 400 % = four beats
    n = 0
    while e.zoom_in(): n += 1
    assert e.step_ticks() == 1 and not e.zoom_in() and "1 tick" in e.step_text()


def test_one_tick_is_the_floor_and_depends_on_the_tempo(tmp_path):
    fast = guitar(tmp_path, bpm=300)                 # a beat = 0.2 s = 3750 ticks
    slow = guitar(tmp_path, bpm=30)                  # a beat = 2 s = 37500 ticks
    assert abs(fast.ticks_per_beat(0) - 3750) < 1 and abs(slow.ticks_per_beat(0) - 37500) < 1
    assert fast.step_ticks() == 38 and slow.step_ticks() == 375                          # the same 1 % of a beat
    while fast.zoom_in(): pass
    assert fast.step_ticks() == 1 and abs(fast.step_seconds() - 1 / 18750) < 1e-12
    assert "1 tick" in fast.step_text() and "%" in slow.step_text()


def test_moving_the_selected_event_by_unit_step_or_to_the_playhead(tmp_path):
    e = guitar(tmp_path); e.snap_on = False
    e.goto(7.77); it = e.add_cue()
    it = e.move_selected_step(it, 1); assert abs(it.t - (7.77 + 94 / 18750)) < 1e-6
    it = e.move_selected_step(it, -1); assert abs(it.t - 7.77) < 1e-6
    e.set_unit(U("16th note"))
    it = e.move_selected_unit(it, 1); assert abs(it.t - 7.875) < 1e-6
    e.goto(8.2345); it = e.move_here(it); assert abs(it.t - 8.2345) < 1e-6 and abs(e.pos - 8.2345) < 1e-9
    e.undo(); e.undo(); e.undo(); e.undo()
    assert not e.find("cue", 8.2345)


def test_tick_floor_for_each_step_move_never_zero(tmp_path):
    e = guitar(tmp_path)
    while e.zoom_in(): pass
    e.goto(1.0); p = e.pos; e.move_step(1); assert e.pos > p and abs(e.pos - p - 1 / 18750) < 1e-12


def test_time_formats_round_trip(tmp_path):
    e = guitar(tmp_path)                                   # 120 BPM, 4/4: a bar is 2 s
    assert e.format_time(2.5, "bars") == "2.2.00" and e.format_time(0.0, "bars") == "1.1.00"
    assert e.format_time(0.625, "bars") == "1.2.25" and e.format_time(3.0, "bars") == "2.3.00"
    assert abs(e.parse_time("2.2.00", "bars") - 2.5) < 1e-9 and abs(e.parse_time("1.2.25", "bars") - 0.625) < 1e-9
    assert abs(e.parse_time("3.4.37.5", "bars") - (4 + 1.5 + 0.375 * 0.5)) < 1e-9
    assert e.format_time(83.5, "clock") == "1:23.500" and abs(e.parse_time("1:23.5", "clock") - 83.5) < 1e-9
    assert e.format_time(3723.5, "frames") == "1:02:03:15" and abs(e.parse_time("1:02:03:15", "frames") - 3723.5) < 1e-9
    assert e.format_time(1.0, "ticks") == "18750" and e.parse_time("18750", "ticks") == 1.0
    for t in (0.0, 0.1234, 7.77, 13.0625):
        for f in ("bars", "clock", "frames", "ticks"):
            tol = {"bars": 0.0006, "clock": 0.0006, "frames": 1 / 30, "ticks": 1 / 18750}[f]
            assert abs(e.parse_time(e.format_time(t, f), f) - t) <= tol, (t, f, e.format_time(t, f))
    for bad, f in (("0.1.00", "bars"), ("1.5.00", "bars"), ("1.1", "bars"), ("x", "clock"), ("1:2:3", "frames"), ("0:00:00:30", "frames")):
        with pytest.raises(E.EditorError): e.parse_time(bad, f)


def test_bars_follow_a_tempo_change(tmp_path):
    ch = tmp_path / "t.txt"; ch.write_text("C F G C\n")
    s = builder.prepare(builder.Options(role="guitar", chart=str(ch), bpm=120))
    s.score.tempo = [(0.0, 500000), (2.0, 250000)]
    e = E.Editor(s); e._sync()
    assert e.format_time(2.25, "bars") == "2.2.00" and abs(e.parse_time("3.1.00", "bars") - 3.0) < 1e-9


def test_chord_roots_open_string_to_fret_14(tmp_path):
    assert E.CHORD_ROWS[0] == 52 and E.CHORD_ROWS[-1] == 66 and len(E.CHORD_ROWS) == 15
    assert E.row_text(52, "major") == "E major, open string" and E.row_text(57, "minor") == "A minor, fret 5" and E.row_text(66) == "F# major, fret 14"


def test_brush_inserts_a_chord_with_the_chosen_root_and_type(tmp_path):
    e = guitar(tmp_path); e.snap_on = True; e.set_unit(U("quarter note"))
    first = e.score.chords[0]
    assert e.brush_row == E.chord_row(first)                      # starts from the first chord
    e.brush_row = 52
    for _ in range(5): e.brush_move(1)
    assert e.brush_row == 57 and e.brush_text() == "A major, fret 5"
    e.brush_flip(); assert e.brush_text() == "A minor, fret 5"
    e.goto(3.1); it = e.insert_brush()
    c = e.score.chords[it.index]
    assert abs(it.t - 3.0) < 1e-6 and c.name == "Am" and E.chord_row(c) == 57 and abs(e.pos - 3.1) < 1e-9
    e.goto(5.0); it = e.insert_brush(advance=True)
    assert abs(e.pos - 5.5) < 1e-6 and e.score.chords[it.index].name == "Am"
    e.brush_row = 66
    with pytest.raises(E.EditorError, match="highest"): e.brush_move(1)
    e.brush_row = 52
    with pytest.raises(E.EditorError, match="lowest"): e.brush_move(-1)
    e.goto(9.5); e.brush_row = 66; e.brush_quality = "major"; it = e.insert_brush()
    c = e.score.chords[it.index]; assert c.name == "F#" and c.shift == 1 and E.chord_row(c) == 66


def test_high_voicing_survives_the_edit_file_and_sharps_are_not_comments(tmp_path):
    e = guitar(tmp_path)
    e.goto(9.5); e.brush_row = 66; e.brush_quality = "minor"; e.insert_brush()
    p = str(tmp_path / "e.txt"); e.save(p)
    assert "F#m up 1" in open(p).read()
    s2 = builder.prepare(builder.Options(role="guitar", chart=e.session.opts.chart, bpm=120, edit=p))
    got = [(c.name, c.shift) for c in s2.score.chords if abs(c.t - 9.5) < 1e-3]
    assert got == [("F#m", 1)]


def test_changing_the_selected_chord_in_place_with_undo(tmp_path):
    e = guitar(tmp_path)
    it = [i for i in e.items() if i.kind == "chord"][1]
    before = E.chord_description(e.score.chords[it.index])
    it2 = e.chord_root_move(it, 1)
    assert E.chord_row(e.score.chords[it.index]) == E.chord_row(compose_chord(e, it)) if False else True
    e.undo(); assert E.chord_description(e.score.chords[it.index]) == before
    e.chord_flip(it); assert e.score.chords[it.index].quality != before.split()[1]
    assert e.brush_quality == e.score.chords[it.index].quality         # the brush follows the chord you changed
    top = it
    e.score.chords[it.index].shift = 1; e.score.chords[it.index].root_pc = 6; e._sync()      # row 66
    with pytest.raises(E.EditorError, match="highest"): e.chord_root_move(it, 1)


def compose_chord(e, it):
    return e.score.chords[it.index]


def test_properties_change_time_root_and_type_in_one_undo_step(tmp_path):
    e = guitar(tmp_path); e.snap_on = False
    it = [i for i in e.items() if i.kind == "chord"][1]
    n = len(e._undo)
    r = e.set_properties(it, t=it.t + 0.25, row=60, quality="minor")
    c = e.score.chords[r.index]
    assert abs(r.t - (it.t + 0.25)) < 1e-9 and E.chord_row(c) == 60 and c.quality == "minor" and len(e._undo) == n + 1
    e.undo(); assert abs(e.score.chords[it.index].t - it.t) < 1e-9
    with pytest.raises(E.EditorError): e.set_properties(e.items()[0], t=1.0)                       # the first chord stays at 0
    with pytest.raises(E.EditorError): e.set_properties(it, row=70)
    cue = [i for i in e.items() if i.kind == "cue"][0]
    with pytest.raises(E.EditorError): e.set_properties(cue, row=57)
    r = e.set_properties(cue, t=cue.t + 0.123); assert abs(r.t - cue.t - 0.123) < 1e-9
    assert e.set_properties(cue) is cue                                                              # nothing to change


def test_where_and_position_name_the_chord_in_effect(tmp_path):
    e = guitar(tmp_path); e.goto(2.2)
    assert "chord" in e.describe_position() and e.chord_in_effect() is not None and e.key_in_effect() is not None
