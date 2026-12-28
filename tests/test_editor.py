import os, wave
import pytest
np = pytest.importorskip("numpy")
from paperjamz import builder, editor as E, compose

R = builder.RATE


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
    e.snap_on = True; e.set_unit(2); assert abs(e.snap(1.12) - 1.0) < 1e-6 and abs(e.snap(1.4) - 1.5) < 1e-6
    e.set_unit(3); assert abs(e.snap(1.2) - 1.25) < 1e-6
    e.set_unit(4); assert abs(e.snap(1.12) - 1.125) < 1e-6
    e.set_unit(0); assert abs(e.snap(1.9) - 2.0) < 1e-6 and abs(e.snap(4.9) - 4.0) < 1e-6 or abs(e.snap(4.9) - 4.0) < 1e-6   # whole note: every 4 beats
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
    e.snap_on = True; e.set_unit(2)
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


def test_unit_lengths_and_grid_moves(tmp_path):
    e = guitar(tmp_path)            # 120 BPM: a beat is 0.5 s
    assert [u[0] for u in E.UNITS][:3] == ["whole note", "half note", "quarter note"] and e.unit_name() == "quarter note"
    e.goto(0); e.set_unit(4); e.move_unit(1); assert abs(e.pos - 0.125) < 1e-6          # sixteenth
    e.move_unit(1); assert abs(e.pos - 0.25) < 1e-6
    e.move_unit(-1); assert abs(e.pos - 0.125) < 1e-6
    e.set_unit(0); e.goto(0.3); e.move_unit(1); assert abs(e.pos - 2.0) < 1e-6          # whole note: four beats
    e.move_unit(-1); assert abs(e.pos - 0.0) < 1e-6
    e.set_unit(2); e.goto(0.3); e.move_unit(1); assert abs(e.pos - 0.5) < 1e-6          # from between grid lines onto the next
    e.set_unit(6); e.goto(0); e.move_unit(1); assert abs(e.pos - 0.03125) < 1e-6        # 64th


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
    e.set_unit(4)
    it = e.move_selected_unit(it, 1); assert abs(it.t - 7.875) < 1e-6
    e.goto(8.2345); it = e.move_here(it); assert abs(it.t - 8.2345) < 1e-6 and abs(e.pos - 8.2345) < 1e-9
    e.undo(); e.undo(); e.undo(); e.undo()
    assert not e.find("cue", 8.2345)


def test_tick_floor_for_each_step_move_never_zero(tmp_path):
    e = guitar(tmp_path)
    while e.zoom_in(): pass
    e.goto(1.0); p = e.pos; e.move_step(1); assert e.pos > p and abs(e.pos - p - 1 / 18750) < 1e-12
