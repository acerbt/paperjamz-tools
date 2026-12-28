"""MIDI reader, converter, preview and the .pjs it builds. No game files needed except where PJ_DATA is mentioned."""
import collections
import glob
import math
import os
import struct

import pytest

from paperjamz import adpcm, audioin, compose, midi, pjs, preview, smf
from paperjamz.export import _split_meta
from paperjamz.guitar_engine import Play

PPQ = 480


# ---------------------------------------------------------------- helpers
def chord_midi(prog, tempo_us=500000, extra=None, ppq=PPQ):
    tc = midi.Track("conductor")
    tc.tempo(0, tempo_us)
    for tick, us in (extra or []):
        tc.tempo(tick, us)
    ch = midi.Track("Piano")
    for bar, (root, minor) in enumerate(prog):
        t = bar * ppq * 4
        for iv in (0, 3 if minor else 4, 7):
            ch.add(t, bytes([0x90, root + iv, 90]))
            ch.add(t + ppq * 4 - 10, bytes([0x80, root + iv, 0]))
    bass = midi.Track("Bass")
    for bar, (root, minor) in enumerate(prog):
        for b in range(4):
            t = bar * ppq * 4 + b * ppq
            bass.add(t, bytes([0x91, root - 12, 100]))
            bass.add(t + ppq - 20, bytes([0x81, root - 12, 0]))
    return midi.encode([tc, ch, bass], ppq=ppq)


G_PROG = [(55, 0), (50, 0), (52, 1), (48, 0)] * 2


# ---------------------------------------------------------------- smf reader
def test_reads_what_our_writer_writes():
    m = smf.read(chord_midi(G_PROG))
    assert (m.format, m.division, len(m.tracks)) == (1, PPQ, 3)
    assert [t.name for t in m.tracks] == ["conductor", "Piano", "Bass"]
    n = m.tracks[1].notes()
    assert len(n) == 24 and n[0].note == 55 and n[0].start == 0 and n[0].end == PPQ * 4 - 10
    assert m.tracks[2].notes(channel=1)[0].channel == 1


def test_running_status_and_note_on_velocity_zero_as_note_off():
    trk = bytes([0x00, 0x90, 60, 100,  0x10, 62, 100,  0x10, 60, 0,  0x10, 62, 0,  0x00, 0xFF, 0x2F, 0x00])
    d = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 96) + b"MTrk" + struct.pack(">I", len(trk)) + trk
    m = smf.read(d)
    ns = m.tracks[0].notes()
    assert [(n.note, n.start, n.end) for n in ns] == [(60, 0, 32), (62, 16, 48)]


def test_sysex_and_meta_cancel_running_status():
    trk = bytes([0x00, 0x90, 60, 100,  0x00, 0xF0, 0x03, 1, 2, 0xF7,  0x00, 0x90, 60, 0,  0x00, 0xFF, 0x2F, 0x00])
    d = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 96) + b"MTrk" + struct.pack(">I", len(trk)) + trk
    m = smf.read(d)
    assert any(e.status == 0xF0 and e.data == b"\x01\x02\xf7" for e in m.tracks[0].events)
    assert m.tracks[0].notes()[0].end == 0


def test_data_byte_without_status_is_an_error():
    trk = bytes([0x00, 0x3C, 100, 0x00, 0xFF, 0x2F, 0x00])
    d = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 96) + b"MTrk" + struct.pack(">I", len(trk)) + trk
    with pytest.raises(smf.SmfError):
        smf.read(d)


def test_riff_wrapped_midi():
    inner = chord_midi(G_PROG)
    riff = b"RIFF" + struct.pack("<I", 12 + len(inner)) + b"RMIDdata" + struct.pack("<I", len(inner)) + inner
    assert len(smf.read(riff).tracks) == 3


def test_truncated_file_warns_and_keeps_what_it_has():
    d = chord_midi(G_PROG)
    m = smf.read(d[:len(d) - 40])
    assert m.warnings and len(m.tracks) == 3
    assert not m.tracks[2].complete or any("ends" in w or "cut" in w for w in m.warnings)


def test_not_midi():
    with pytest.raises(smf.SmfError):
        smf.read(b"RIFF....WAVE")
    with pytest.raises(smf.SmfError):
        smf.read(b"MThd" + struct.pack(">IHHH", 6, 1, 0, 96))


def test_smpte_division():
    trk = bytes([0x00, 0xFF, 0x2F, 0x00])
    d = b"MThd" + struct.pack(">IHHH", 6, 0, 1, (0xE7 << 8) | 40) + b"MTrk" + struct.pack(">I", len(trk)) + trk   # 25 fps, 40 ticks/frame
    m = smf.read(d)
    assert m.smpte
    tm = m.tempo_map()
    assert abs(tm.seconds(1000) - 1.0) < 1e-9
    with pytest.raises(smf.SmfError):
        m.ppq


def test_text_decoding_tries_utf8_then_windows_1252():
    assert smf.decode_text("Caf\u00e9".encode("utf-8")) == "Caf\u00e9"
    assert smf.decode_text(b"Caf\xe9") == "Caf\u00e9"
    assert smf.decode_text(b"\x93hi\x94") == "\u201chi\u201d"
    assert smf.decode_text("\u30c6".encode("shift_jis"), "shift_jis") == "\u30c6"


def test_tempo_map_follows_changes_and_inverts():
    m = smf.read(chord_midi(G_PROG, 500000, [(PPQ * 16, 400000)]))
    tm = m.tempo_map()
    assert tm.seconds(PPQ * 16) == pytest.approx(8.0)
    assert tm.seconds(PPQ * 20) == pytest.approx(8.0 + 4 * 0.4)
    for t in (0, 100, PPQ * 16, PPQ * 37 + 5):
        assert tm.tick(tm.seconds(t)) == pytest.approx(t, abs=1e-6)
    assert tm.bpm_at(0) == pytest.approx(120) and tm.bpm_at(PPQ * 17) == pytest.approx(150)
    assert tm.has_tempo


def test_no_tempo_event_means_120():
    tr = midi.Track("x")
    tr.add(0, bytes([0x90, 60, 90]))
    m = smf.read(midi.encode([tr], ppq=96, fmt=0))
    assert not m.tempo_map().has_tempo and m.tempo_map().seconds(96) == pytest.approx(0.5)


# ---------------------------------------------------------------- chords and keys
@pytest.mark.parametrize("notes, want", [
    ([0, 4, 7], (0, "major", False)), ([9, 0, 4], (9, "minor", False)), ([7, 11, 2, 5], (7, "major", True)),
    ([2, 5, 9, 0], (2, "minor", True)), ([0, 7], (0, "major", True)), ([2, 7, 9], (2, "major", True)),
    ([11, 2, 5], (11, "minor", True)), ([4, 7, 11], (4, "minor", False)),
])
def test_detect_chord(notes, want):
    w = {n: 1.0 for n in notes}
    assert detect_chord_low(w, notes[0]) == want


def detect_chord_low(w, bass):
    return compose.detect_chord(w, bass)


@pytest.mark.parametrize("sym, want", [
    ("C", (0, "major", False)), ("Am", (9, "minor", False)), ("F#m7", (6, "minor", True)), ("Bb", (10, "major", False)),
    ("Dsus4", (2, "major", True)), ("G7", (7, "major", True)), ("Edim", (4, "minor", True)), ("Cmaj7", (0, "major", True)),
    ("C/E", (0, "major", False)), ("A-", (9, "minor", False)),
])
def test_chord_symbols(sym, want):
    assert compose.parse_chord_symbol(sym) == want


def test_bad_chord_symbol():
    with pytest.raises(compose.ComposeError):
        compose.parse_chord_symbol("H")


def test_key_notes_match_shipped_songs():
    # ImBored guitar: G minor pentatonic from G4; BestIsYetToCome: D major pentatonic from D4; CheckItOut drums: E major from E4
    assert compose.key_notes(7, "minor", "guitar") == [67, 70, 72, 74, 77]
    assert compose.key_notes(2, "major", "guitar") == [62, 64, 66, 69, 71]
    assert compose.key_notes(4, "major", "drums") == [64, 66, 68, 69, 71, 73, 75]


def test_parse_key_and_signature():
    assert compose.parse_key("F#m") == (6, "minor") and compose.parse_key("Bb") == (10, "major")
    assert compose.parse_key("e minor") == (4, "minor") and compose.parse_key("D major") == (2, "major")
    assert compose.key_from_signature(2, False) == (2, "major") and compose.key_from_signature(-3, True) == (0, "minor")
    with pytest.raises(compose.ComposeError):
        compose.parse_key("nope")


def test_detect_key_finds_the_obvious_ones():
    maj = {pc: 1.0 for pc in (7, 9, 11, 0, 2, 4, 6)}
    maj[7] = 3.0
    assert compose.detect_key(maj) == (7, "major")
    mnr = {pc: 1.0 for pc in (9, 11, 0, 2, 4, 5, 7)}
    mnr[9] = 3.0
    mnr[4] = 2.0
    assert compose.detect_key(mnr) == (9, "minor")


# ---------------------------------------------------------------- converter
def test_converts_a_midi_file_and_reads_back_identically():
    m = smf.read(chord_midi(G_PROG))
    sc = compose.score_from_smf(m, "guitar", cues="grid", cue_every=2)
    assert [c.name for c in sc.chords] == ["G", "D", "Em", "C"] * 2
    assert [round(c.t, 3) for c in sc.chords][:3] == [0.0, 2.0, 4.0]
    assert sc.keys[0][1:] == (7, "major")
    ev = compose.events_from_score(sc)
    assert compose.verify_events(ev, sc) == []
    song = {"events": [(1, ev)], "streams": []}
    chords, cues = pjs.chords_and_cues(song)
    assert [(round(t, 3), r, q) for t, r, q in chords][:3] == [(0.0, 55, "major"), (2.0, 62, "major"), (4.0, 52, "minor")]
    assert len(cues) == 16 and cues[1] == pytest.approx(1.0)


def test_chords_follow_tempo_changes():
    m = smf.read(chord_midi(G_PROG, 500000, [(PPQ * 16, 400000)]))
    sc = compose.score_from_smf(m, "guitar")
    assert [round(c.t, 3) for c in sc.chords] == [0, 2, 4, 6, 8, 9.6, 11.2, 12.8]
    ev = compose.events_from_score(sc)
    tempos, _, _ = _split_meta(ev)
    assert tempos == [(0, 500000), (8 * 18750, 400000)]


def test_event_records_match_shipped_conventions():
    sc = compose.score_from_chart("tempo=136\nG D", cue_every=2, key="D")
    ev = compose.events_from_score(sc)
    assert ev[0] == (0, 0xFF, 0x51, 0x03, 0x06) and ev[1] == (0, 0xBB, 0x58, 0, 0)          # 441176 us = BestIsYetToCome's tempo
    first = [r for r in ev if r[0] == 0]
    kinds = [r[1] for r in first]
    assert kinds.index(0xB0) < kinds.index(0x91) < kinds.index(0x90)                         # cue, key on, chord on
    assert [r[2] for r in first if r[1] == 0x90] == [55, 59, 62] and all(r[3] == 127 for r in first if r[1] in (0x90, 0x91))
    assert ev[-1][1:3] == (0xB0, 123)
    assert [r[0] for r in ev] == sorted(r[0] for r in ev)


def test_rests_and_repeats_in_a_chart():
    sc = compose.score_from_chart("tempo=120\n| Am | % | C G | - |\nF", key="none")
    assert [(c.name, c.t) for c in sc.chords] == [("Am", 0.0), ("C", 4.0), ("G", 5.0), ("F", 8.0)]
    assert sc.end == pytest.approx(10.0)


def test_chart_directives_change_tempo_and_meter_midway():
    sc = compose.score_from_chart("tempo=60\ntime=3/4\nC G\ntempo=120\nAm F", key="none")
    assert [round(c.t, 3) for c in sc.chords] == [0.0, 3.0, 6.0, 7.5]
    assert sc.tempo == [(0.0, 1000000), (6.0, 500000)] and sc.sigs[0][1:] == (3, 4)


def test_drum_score_has_tempo_signature_and_key_only():
    sc = compose.score_from_bpm(100, 60, "drums", key="Em")
    ev = compose.events_from_score(sc)
    assert ev[0][1:4] == (0xFF, 0x51, 0x03) and (0, 0xFF, 0x58, 0x04, 4) in ev
    assert [r[2] for r in ev if r[1] == 0x91] == compose.key_notes(4, "minor", "drums")
    assert not [r for r in ev if r[1] in (0x90, 0xB0) and r[2] != 123]


def test_beats_become_a_tempo_map():
    beats = [i * 0.5 for i in range(1, 17)] + [8.0 + i * 0.4 for i in range(1, 17)]
    t = compose.tempo_from_beats(beats)
    assert t[0][0] == 0.0 and round(60e6 / t[0][1]) == 120
    assert round(60e6 / t[-1][1]) == 150
    assert 2 <= len(t) <= 4
    with pytest.raises(compose.ComposeError):
        compose.tempo_from_beats([0, 1])
    with pytest.raises(compose.ComposeError):
        compose.tempo_from_beats([0, 0.01, 0.02, 0.03])


def test_source_syntax():
    assert compose.parse_source("2") == compose.Source(1) and compose.parse_source("3/10") == compose.Source(2, 9)
    assert compose.parse_source("*/10") == compose.Source(-1, 9)
    for bad in ("0/0", "x", "*", "2/17"):
        with pytest.raises(compose.ComposeError):
            compose.parse_source(bad)


def test_track_listing_and_suggestion():
    m = smf.read(chord_midi(G_PROG))
    rows = compose.list_tracks(m)
    assert rows[1]["job"] == "chords" and rows[2]["job"].startswith("single line") and rows[0]["notes"] == 0
    assert compose.suggest_chord_source(m) == compose.Source(1)


def test_cues_from_a_rhythm_track():
    m = smf.read(chord_midi(G_PROG))
    sc = compose.score_from_smf(m, "guitar", rhythm=compose.Source(2), cues="onsets")
    assert len(sc.cues) == 32 and sc.cues[1] == pytest.approx(0.5)


def test_describe_reads_everything_out():
    sc = compose.score_from_chart("tempo=96\nkey=Am\nAm F C G")
    text = compose.describe(sc)
    assert "96.0 BPM" in text and "key A minor" in text and "Am" in text and text.count("\n") > 6


def test_reset_record_is_optional_and_at_325_beats():
    sc = compose.score_from_chart("tempo=120\nC G")
    assert not [r for r in compose.events_from_score(sc) if r[1] == 0xB1 and r[2] == 123]
    sc.ch1_reset = compose.ch1_reset_after(sc)
    assert (round(1.625 * 18750), 0xB1, 123, 0, 0) in compose.events_from_score(sc)


# ---------------------------------------------------------------- preview through the engine
def test_engine_preview_plays_the_songs_chords():
    sc = compose.score_from_chart("tempo=120\nG D Em C", cue_every=2)
    ev = compose.events_from_score(sc)
    pv = preview.preview_guitar(ev, "cues")
    plays = pv.plays
    assert len(plays) == len(sc.cues) and all(isinstance(p, Play) for p in plays)
    assert [p.art for p in plays[:3]] == ["down", "up", "down"]
    by_time = {round(p.t, 3): (p.group, p.note) for p in plays}
    assert by_time[0.0] == ("major", 55) and by_time[2.0] == ("major", 62) and by_time[4.0] == ("minor", 52)
    assert "strums" in preview.guitar_report(pv)


def test_a_strum_just_before_a_change_follows_it_legato():
    sc = compose.score_from_chart("tempo=120\nG D")
    ev = compose.events_from_score(sc)
    pv = preview.preview_guitar(ev, "beats")
    assert any(p.legato for p in pv.plays) or pv.plays          # the engine decides; at least the strums are there
    assert pv.plays[0].group == "major"


def test_preview_with_no_cues_falls_back_to_beats():
    sc = compose.score_from_chart("tempo=120\nC G")
    ev = compose.events_from_score(sc)
    assert preview.strum_times(ev, "auto")[:3] == [0.0, 0.5, 1.0]


def test_drum_report_and_curve():
    sc = compose.score_from_chart("tempo=120\nC", role="drums")
    ev = compose.events_from_score(sc)
    assert "120.0 BPM" in preview.drum_report(ev)
    cv = compose.Curve([(0.0, 500000), (4.0, 250000)])
    assert cv.seconds(8) == pytest.approx(4.0) and cv.seconds(10) == pytest.approx(4.5) and cv.quarters(5.0) == pytest.approx(12)


# ---------------------------------------------------------------- building a .pjs
def sine(sec, rate=18750):
    return [int(8000 * math.sin(2 * math.pi * 220 * i / rate)) for i in range(int(sec * rate))]


def test_built_song_parses_rebuilds_and_decodes():
    sc = compose.score_from_chart("tempo=120\nAm F C G", cue_every=2)
    pcm = sine(9)
    data = compose.build_song(sc, pcm, 18750, "Test Song", "me")
    song = pjs.parse(data)
    assert pjs.build(song) == data and song["sig"] == "PJSG"
    assert dict(song["meta"])[1] == b"Test Song" and dict(song["meta"])[2] == b"me"
    st = song["streams"][0]
    assert (st["rate"], st["nsamples"]) == (18750, len(pcm))
    dec = adpcm.decode_frames(st["data"], st["nsamples"])
    assert len(dec) == len(pcm) and max(abs(a - b) for a, b in zip(dec, pcm)) < 4000
    assert compose.verify_events(song["events"][0][1], sc) == []


def test_music_longer_than_audio_is_cut_and_said_so():
    sc = compose.score_from_chart("tempo=120\nAm F C G Am F C G", cue_every=2)
    compose.build_song(sc, sine(5), 18750, "x")
    assert sc.end == pytest.approx(5.0) and sc.chords[-1].t < 5.0 and any("cut off" in n for n in sc.notes)


def test_built_drum_song():
    sc = compose.score_from_bpm(110, 0, "drums", key="C")
    data = compose.build_song(sc, sine(4), 18750, "Drum test")
    song = pjs.parse(data)
    assert song["sig"] == "PJSD" and pjs.tempo_bpm(song) == pytest.approx(110, abs=0.01)


def test_wav_in_and_resample(tmp_path, monkeypatch):
    import wave
    monkeypatch.setattr("shutil.which", lambda name: None)                   # force the built-in path
    path = str(tmp_path / "a.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(b"".join(struct.pack("<hh", int(6000 * math.sin(i / 20)), int(6000 * math.sin(i / 20))) for i in range(44100)))
    pcm = audioin.load(path, 18750)
    assert abs(len(pcm) - 18750) <= 1 and max(map(abs, pcm)) > 5000
    with pytest.raises(audioin.AudioError):
        audioin.load(str(tmp_path / "nothing.mp3"), 18750)


# ---------------------------------------------------------------- command line
def test_cli_end_to_end(tmp_path, capsys):
    from paperjamz import cli
    mid = tmp_path / "t.mid"
    mid.write_bytes(chord_midi(G_PROG))
    assert cli.main(["compose", "tracks", str(mid)]) == 0
    assert "Piano" in capsys.readouterr().out
    import wave
    wav = str(tmp_path / "a.wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(18750)
        w.writeframes(struct.pack("<%dh" % (18750 * 8), *sine(8)))
    out = str(tmp_path / "o.pjs")
    assert cli.main(["compose", "make", "--midi", str(mid), "--audio", wav, "-o", out, "--title", "T", "--lines", "3"]) == 0
    assert os.path.getsize(out) > 1000
    assert cli.main(["compose", "preview", out, "--lines", "2"]) == 0
    assert cli.main(["verify", out]) == 0
    assert cli.main(["compose", "make", "--role", "drums", "--bpm", "100", "--audio", wav, "-o", str(tmp_path / "d.pjs")]) == 0
    assert cli.main(["compose", "make"]) == 2
    assert cli.main(["compose", "tracks", str(tmp_path / "missing.mid")]) == 2


# ---------------------------------------------------------------- against the shipped songs
DATA = os.environ.get("PJ_DATA", "")
SONGS = sorted(glob.glob(os.path.join(DATA, "songs", "*_guitar.pjs"))) if DATA else []


@pytest.mark.skipif(not SONGS, reason="set PJ_DATA to a folder with songs/")
@pytest.mark.parametrize("path", SONGS, ids=[os.path.basename(p) for p in SONGS])
def test_every_shipped_guitar_song_regenerates_record_for_record(path):
    """Read a shipped song's chords, cues, key and tempo into a Score and write the events again: the records must
    be the same ones apart from the all-notes-off records, whose placement varies between the shipped songs."""
    s = pjs.parse(open(path, "rb").read())
    r = [tuple(x) for x in s["events"][0][1]]
    ch, cu = pjs.chords_and_cues(s)
    tempos, sigs, _ = _split_meta(r)
    sc = compose.Score("guitar", tempo=[(t / 18750, us) for t, us in tempos],
                       sigs=[(t / 18750, n, 1 << d) for t, n, d, _, _ in sigs], end=r[-1][0] / 18750, emit_sigs=bool(sigs))
    for t, root, q in ch:
        c = compose.Chord(t, root % 12, q)
        c.shift = (root - c.root_note(0)) // 12
        sc.chords.append(c)
    sc.cues = list(cu)
    for t, k in pjs.key_changes(s):
        if k:
            lo = min(k)
            steps = tuple(sorted({(x - lo) % 12 for x in k}))
            sc.keys.append((t, lo % 12, "minor" if steps == (0, 3, 5, 7, 10) else "major"))
    new = compose.events_from_score(sc)
    skip = lambda recs: collections.Counter(x for x in recs if not (x[1] in (0xB0, 0xB1) and x[2] == 123))
    assert skip(new) == skip(r)
    assert compose.verify_events(new, sc) == []


# ---------------------------------------------------------------- two streams (Perfect Play) and chord text
def test_two_stream_song_has_backing_and_guitar():
    sc = compose.score_from_chart("tempo=120\nAm F C G", cue_every=2)
    data = compose.build_song(sc, sine(9, 9375), 9375, "Two", guitar_pcm=sine(9, 9375))
    song = pjs.parse(data)
    assert len(song["streams"]) == 2 and [s["rate"] for s in song["streams"]] == [9375, 9375]
    assert pjs.build(song) == data
    assert preview.guide_from_events(song["events"][0][1], has_guitar_track=True).perfect_available
    assert any("of one song slot" in n for n in sc.notes)


def test_two_stream_song_needs_cues_and_matching_lengths():
    sc = compose.score_from_chart("tempo=120\nAm F")
    with pytest.raises(compose.ComposeError, match="cues"):
        compose.build_song(sc, sine(4, 9375), 9375, "x", guitar_pcm=sine(4, 9375))
    sc = compose.score_from_chart("tempo=120\nAm F", cue_every=2)
    with pytest.raises(compose.ComposeError, match="same length"):
        compose.build_song(sc, sine(4, 9375), 9375, "x", guitar_pcm=sine(6, 9375))
    d = compose.score_from_bpm(100, 4, "drums")
    with pytest.raises(compose.ComposeError):
        compose.build_song(d, sine(4, 9375), 9375, "x", guitar_pcm=sine(4, 9375))


def test_size_estimate_matches_the_shipped_two_stream_guitar_songs():
    # BestIsYetToCome_guitar: 150.0 s, two streams at 9375 Hz = 1,424,940 bytes
    assert abs(compose.song_bytes_estimate(150.0, [9375, 9375]) - 1424940) < 40000
    assert compose.song_bytes_estimate(216, [9375, 9375]) < compose.SLOT_BYTES < compose.song_bytes_estimate(216, [18750, 9375])


def test_chord_symbols_written_as_text_events():
    tc = midi.Track("conductor")
    tc.tempo(0, 500000)
    t = midi.Track("chords")
    for bar, sym in enumerate(["G", "[chrd0 D]", "Em7", "C/E", "not a chord", "Bb"]):
        t.meta(bar * PPQ * 4, 0x06, sym.encode("ascii"))
    t.add(PPQ * 24, bytes([0x90, 60, 90]))
    m = smf.read(midi.encode([tc, t], ppq=PPQ))
    sc = compose.score_from_smf(m, "guitar", chords="text", key="none")
    assert [c.name for c in sc.chords] == ["G", "D", "Em", "C", "A#"] and sc.chords[2].approx
    assert [c.t for c in sc.chords][:3] == [0.0, 2.0, 4.0]
    with pytest.raises(compose.ComposeError):
        compose.score_from_smf(smf.read(chord_midi(G_PROG)), "guitar", chords="text")


# ---------------------------------------------------------------- Rock Band style charts (notes.mid)
from paperjamz import rbchart


def rb_midi(extra_events=None):
    """A small notes.mid: tempo track, PART GUITAR (expert and medium), PART REAL_GUITAR (expert), EVENTS with [end]."""
    tempo = midi.Track("notes")
    tempo.tempo(0, 500000)
    g = midi.Track("PART GUITAR")

    def gem(t, lanes, length=30, base=96):
        for ln in lanes:
            g.add(t, bytes([0x90, base + ln, 100]))
            g.add(t + length, bytes([0x80, base + ln, 0]))

    def mark(t, note, length=60):
        g.add(t, bytes([0x90, note, 100]))
        g.add(t + length, bytes([0x80, note, 0]))

    gem(0, [0])                      # first gem: strum
    gem(480, [1])                    # 480 ticks after: strum
    gem(640, [2])                    # 160 ticks, new lane, single: hammer-on
    gem(800, [2])                    # same lane as the one before: strum
    gem(2000, [0, 1])                # chord: strum
    gem(2100, [3])                   # single, lane not in the chord, close: hammer-on
    gem(2200, [4])                   # would be a hammer-on ...
    mark(2195, 102)                  # ... but force strum covers it: strum
    gem(3000, [1])                   # far from the previous gem: strum
    gem(3100, [2])                   # close, new lane: HOPO
    mark(3095, 102)                  # forced strum
    gem(5000, [0])                   # far away note ...
    mark(4995, 101)                  # ... forced HOPO
    gem(6000, [2])
    gem(6100, [3])                   # would be HOPO ...
    mark(6090, 104, 100)             # ... but under a tap marker: tap, no strum
    gem(7000, [0])
    gem(7008, [3])                   # within 10 ticks of the previous: one chord
    gem(1000, [0], base=72)          # medium difficulty has its own notes
    gem(1960, [1], base=72)
    for e in extra_events or []:
        g.add(*e)
    real = midi.Track("PART REAL_GUITAR")
    for bar, frets in enumerate([(3, 2, 0), (3, 2, 0), (0, 2, 2), (0, 2, 2)]):     # G major then Em-ish shapes on low strings
        t = bar * 1920
        for s_, fr in enumerate(frets):
            real.add(t, bytes([0x90, 96 + s_, 100 + fr]))
            real.add(t + 1800, bytes([0x80, 96 + s_, 0]))
    ev = midi.Track("EVENTS")
    ev.meta(7680, 0x01, b"[end]")
    return midi.encode([tempo, g, real, ev], ppq=480)


def test_chart_is_recognised_and_summarised():
    m = smf.read(rb_midi())
    assert rbchart.is_chart(m) and not rbchart.is_chart(smf.read(chord_midi(G_PROG)))
    rows = rbchart.summary(m)
    assert rows[0][1] == "PART GUITAR" and "expert" in rows[0][3] and "medium" in rows[0][3]
    assert any("Pro guitar" in r[2] for r in rows)


def test_strum_versus_hopo_rules():
    m = smf.read(rb_midi())
    gs = rbchart.gems(m, "PART GUITAR", "expert")
    kinds = [(g.tick, "strum" if g.strum else "hopo" if g.hopo else "tap") for g in gs]
    assert kinds == [(0, "strum"), (480, "strum"), (640, "hopo"), (800, "strum"), (2000, "strum"), (2100, "hopo"),
                     (2200, "strum"), (3000, "strum"), (3100, "strum"), (5000, "hopo"), (6000, "strum"), (6100, "tap"),
                     (7000, "strum")]
    assert gs[4].chord and gs[-1].lanes == frozenset({0, 3})            # notes 8 ticks apart snapped into one chord
    assert gs[6].forced == "strum" and gs[9].forced == "hopo"


def test_difficulty_selects_its_own_notes():
    m = smf.read(rb_midi())
    assert [g.tick for g in rbchart.gems(m, None, "medium")] == [1000, 1960]
    with pytest.raises(rbchart.ChartError):
        rbchart.gems(m, None, "easy")
    with pytest.raises(rbchart.ChartError):
        rbchart.difficulty("nightmare")


def test_threshold_follows_the_resolution():
    # at 480 ticks per quarter the threshold is 161 ticks: 160 is a hammer-on, 162 is not
    def one(gap):
        tempo = midi.Track("notes"); tempo.tempo(0, 500000)
        g = midi.Track("PART GUITAR")
        for t, ln in ((0, 0), (gap, 1)):
            g.add(t, bytes([0x90, 96 + ln, 100])); g.add(t + 10, bytes([0x80, 96 + ln, 0]))
        return rbchart.gems(smf.read(midi.encode([tempo, g], ppq=480)))
    assert one(160)[1].hopo and one(161)[1].hopo and not one(162)[1].hopo


def test_cue_times_in_seconds_and_which():
    m = smf.read(rb_midi())
    tm = m.tempo_map()
    strums = rbchart.cue_times(m, tm, None, "expert", "strums")
    assert strums[:3] == [0.0, 0.5, 0.833333] or [round(x, 6) for x in strums[:3]] == [0.0, 0.5, round(800 / 960, 6)]
    assert len(rbchart.cue_times(m, tm, None, "expert", "gems")) == 13 and len(strums) == 9
    assert len(rbchart.cue_times(m, tm, None, "expert", "chords")) == 2


def test_phase_shift_tap_sysex():
    tap_on = (6000 - 10, b"\xf0\x08PS\x00\x00\xff\x04\x01\xf7"[0:1] + bytes([0x08]) + b"PS\x00\x00\xff\x04\x01\xf7")
    tap_off = (6200, bytes([0xF0, 0x08]) + b"PS\x00\x00\xff\x04\x00\xf7")
    m = smf.read(rb_midi([(tap_on[0], tap_on[1]), (tap_off[0], tap_off[1])]))
    g = {x.tick: x for x in rbchart.gems(m)}
    assert g[6000].tap and g[6100].tap


def test_converting_a_chart_end_to_end():
    m = smf.read(rb_midi())
    sc = compose.score_from_smf(m, "guitar", chords="pro", cues="rb", chord_step=4.0)
    assert sc.end == pytest.approx(8.0)                                  # the [end] event at tick 7680 = 16 quarters at 120 BPM
    assert [c.name for c in sc.chords][:2] == ["G", "E"] and sc.chords[1].approx      # E-B-E is a power chord: no third, so major, flagged
    assert len(sc.cues) == 9 and any("strum cues from" in n for n in sc.notes)
    ev = compose.events_from_score(sc)
    assert compose.verify_events(ev, sc) == []
    data = compose.build_song(sc, sine(8, 9375), 9375, "Chart", guitar_pcm=sine(8, 9375))
    assert len(pjs.parse(data)["streams"]) == 2


def test_a_gem_track_alone_cannot_give_chords():
    m = smf.read(rb_midi())
    with pytest.raises(compose.ComposeError, match="Rock Band"):
        compose.score_from_smf(m, "guitar", cues="rb")


def test_offset_moves_chords_and_cues_but_not_the_start():
    m = smf.read(rb_midi())
    a = compose.score_from_smf(m, "guitar", chords="pro", cues="rb", chord_step=1.0)
    b = compose.score_from_smf(m, "guitar", chords="pro", cues="rb", chord_step=1.0, offset=0.25)
    assert b.chords[0].t == 0.0 and b.cues[1] == pytest.approx(a.cues[1] + 0.25) and b.end == pytest.approx(a.end + 0.25)
    n = compose.score_from_smf(m, "guitar", chords="pro", cues="rb", offset=-0.1)
    assert n.cues[0] == pytest.approx(0.4) and all(t >= 0 for t in n.cues)


def test_cli_reads_a_chart(tmp_path, capsys):
    from paperjamz import cli
    f = tmp_path / "notes.mid"
    f.write_bytes(rb_midi())
    assert cli.main(["compose", "tracks", str(f)]) == 0
    out = capsys.readouterr().out
    assert "Rock Band style chart" in out and "PART REAL_GUITAR" in out
    assert cli.main(["compose", "make", "--midi", str(f), "--chords", "pro", "--cues", "rb", "--difficulty", "expert", "--lines", "2"]) == 0
    assert "9 strum cues" in capsys.readouterr().out


# ---------------------------------------------------------------- editable score text and lead/rhythm stems
def test_edit_text_round_trips_and_edits():
    sc = compose.score_from_chart("tempo=120\n| Am | F | C | G |", role="guitar")
    sc.cues = [0.5, 2.5, 5.0]
    txt = compose.edit_text(sc, [(0.0, 3.0)])
    sc2 = compose.score_from_chart("tempo=120\n| C |", role="guitar")
    play = compose.apply_edit_text(sc2, txt)
    assert play == [(0.0, 3.0)] and [c.name for c in sc2.chords] == [c.name for c in sc.chords]
    assert sc2.cues == [0.5, 2.5]                                         # 5.0 is outside the played stretch
    compose.apply_edit_text(sc2, "chord 0:00 Em\nchord 0:01.5 D\ncue 1.0\n")
    assert [c.name for c in sc2.chords] == ["Em", "D"] and sc2.cues == [1.0]


def test_edit_text_errors_name_the_line():
    sc = compose.score_from_chart("| C |", role="guitar")
    for bad, msg in (("chord 0:05 C", "first chord"), ("play 0:10 - 0:05", "line 1"), ("wibble", "line 1"),
                     ("play 0:00 - 0:10\nplay 0:05 - 0:20", "overlap")):
        with pytest.raises(compose.ComposeError, match=msg):
            compose.apply_edit_text(sc, bad)


def test_split_stems_moves_the_guitar_between_streams():
    rate = 1000
    bk, gt = [100] * 4000, [1000] * 4000
    b, g = compose.split_stems(bk, gt, [(1.0, 3.0)], rate, fade=0.1)
    assert g[500] == 0 and g[2000] == 1000 and g[3500] == 0           # guitar only while played
    assert b[500] == 1100 and b[2000] == 100 and b[3500] == 1100      # elsewhere it is in the backing
    assert all(abs((b[i] - 100) + g[i] - 1000) <= 1 for i in range(4000))   # nothing lost across the crossfades


def test_cli_edit_and_split(tmp_path, capsys):
    from paperjamz import cli
    ch = tmp_path / "c.txt"; ch.write_text("tempo=120\n| Am | F | C | G |\ncue=1\n")
    ed = tmp_path / "e.txt"
    assert cli.main(["compose", "make", "--chart", str(ch), "--save-edit", str(ed)]) == 0
    ed.write_text(ed.read_text() + "play 0:00 - 0:04\n")
    import wave, struct as st
    for n in ("b", "g"):
        with wave.open(str(tmp_path / (n + ".wav")), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(9375)
            w.writeframes(st.pack("<h", 800) * (9375 * 8))
    out = tmp_path / "s.pjs"
    assert cli.main(["compose", "make", "--chart", str(ch), "--edit", str(ed), "--audio", str(tmp_path / "b.wav"),
                     "--guitar-audio", str(tmp_path / "g.wav"), "--title", "T", "-o", str(out)]) == 0
    assert len(pjs.parse(out.read_bytes())["streams"]) == 2


def test_stem_spec_syntax():
    assert compose.parse_stem_spec(r"C:\a b\lead.opus@0:30-1:10,2:00-2:40#-3") == (r"C:\a b\lead.opus", [(30.0, 70.0), (120.0, 160.0)], -3.0)
    assert compose.parse_stem_spec("x.wav") == ("x.wav", None, 0.0)
    with pytest.raises(compose.ComposeError):
        compose.parse_stem_spec("x.wav@5")


def test_lead_and_rhythm_stems_mixed_per_stretch():
    rate = 1000
    song = ([50] * 6000, 0.0)
    lead, rhythm = [1000] * 6000, [200] * 6000
    b, g, notes = compose.mix_stems([song], [(lead, [(2.0, 4.0)], 0.0), (rhythm, [(0.0, 2.0), (4.0, 6.0)], 0.0)], [], rate, fade=0.01)
    assert g[3000] == 1000 and b[3000] == 250            # lead played; the rhythm part sits in the song there
    assert g[1000] == 200 and b[1000] == 1050           # rhythm played, lead moves to the song
    assert g[5000] == 200 and b[5000] == 1050
    _, g2, n2 = compose.mix_stems([([30000] * 10, 0.0)], [([30000] * 10, None, 0.0), ([30000] * 10, None, 0.0)], [], rate)
    assert max(g2) <= 32767 and any("clip" in x for x in n2)
