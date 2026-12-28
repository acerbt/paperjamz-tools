import os
import struct

import pytest

from paperjamz import export, midi, pjs

DATA = os.environ.get("PJ_DATA")


def read_smf(blob):
    """Tiny SMF reader for tests: returns (ppq, [track -> [(abs_tick, bytes)]])."""
    assert blob[:4] == b"MThd"
    fmt, n, ppq = struct.unpack(">HHH", blob[8:14])
    pos, tracks = 14, []
    for _ in range(n):
        assert blob[pos:pos + 4] == b"MTrk"
        ln = struct.unpack(">I", blob[pos + 4:pos + 8])[0]
        body, pos = blob[pos + 8:pos + 8 + ln], pos + 8 + ln
        i, tick, evs, status = 0, 0, [], 0
        while i < len(body):
            d = 0
            while True:
                b = body[i]; i += 1
                d = (d << 7) | (b & 0x7F)
                if not b & 0x80:
                    break
            tick += d
            if body[i] == 0xFF:
                kind, ln2 = body[i + 1], body[i + 2]
                evs.append((tick, body[i:i + 3 + ln2])); i += 3 + ln2
            else:
                status = body[i]
                n2 = 2 if status & 0xF0 in (0xC0, 0xD0) else 3
                evs.append((tick, body[i:i + n2])); i += n2
        tracks.append(evs)
    read_smf.fmt = fmt
    return ppq, tracks


def test_vlq_and_track_ordering():
    assert midi.vlq(0) == b"\0" and midi.vlq(127) == b"\x7f" and midi.vlq(128) == b"\x81\x00" and midi.vlq(0x3FFF) == b"\xff\x7f"
    t = midi.Track("x")
    t.add(480, b"\x90\x3c\x40")
    t.add(0, b"\x90\x40\x40")
    ppq, tr = read_smf(midi.encode([t], 960))
    assert ppq == 960 and [e[0] for e in tr[0]] == [0, 0, 480, 480]      # name, note, note, end of track


def synthetic_song(tempo_us=500000):
    ev = [(0, 0xFF, 0x51, 0x03, tempo_us >> 16), (0, (tempo_us >> 8) & 0xFF, tempo_us & 0xFF, 0, 0),
          (0, 0xFF, 0x58, 0x04, 3), (0, 2, 0x18, 8, 0),
          (0, 0x90, 52, 100, 0), (0, 0x90, 56, 100, 0), (0, 0x90, 59, 100, 0),     # E major, root first
          (0, 0xB0, 85, 0, 0),
          (pjs.EVENT_RATE, 0x80, 52, 0, 0), (pjs.EVENT_RATE, 0x80, 56, 0, 0), (pjs.EVENT_RATE, 0x80, 59, 0, 0),
          (pjs.EVENT_RATE, 0x90, 57, 100, 0), (pjs.EVENT_RATE, 0x90, 60, 100, 0), (pjs.EVENT_RATE, 0x90, 64, 100, 0),  # A minor
          (0, 0x91, 64, 100, 0), (2 * pjs.EVENT_RATE, 0x81, 64, 0, 0)]
    ev.sort(key=lambda e: e[0])
    return pjs.make_song("PJSG", "Test", "Nobody", None, [dict(rate=9375, nsamples=507, data=b"")], ev)


def test_song_timing_follows_tempo_and_keeps_every_event():
    blob, st = export.song_to_midi(synthetic_song(500000))          # 120 BPM: one second = 2 quarters = 1920 ticks
    ppq, tracks = read_smf(blob)
    assert ppq == 960 and st["has_tempo"] and st["chords"] == 2
    cond = tracks[0]
    assert (0, bytes([0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20])) in cond
    assert (0, bytes([0xFF, 0x58, 0x04, 3, 2, 0x18, 8])) in cond
    chords = next(t for t in tracks[1:] if any(e[1][:1] == b"\x90" for e in t))
    assert [e[0] for e in chords if e[1][:1] == b"\x90"] == [0, 0, 0, 1920, 1920, 1920]
    labels = [e[1][3:].decode() for e in chords if e[1][:2] == b"\xff\x01"]
    assert labels == ["E", "Am"]
    key = tracks[-1]
    assert (3840, b"\x81\x40\x00") in key


def test_missing_tempo_gets_placeholder_but_timing_stays_in_seconds():
    song = synthetic_song()
    song["events"][0][1][:] = [e for e in song["events"][0][1] if e[1] != 0xFF and e[0] != 0 or e[1] in (0x90, 0xB0, 0x91)]
    blob, st = export.song_to_midi(song)
    assert not st["has_tempo"]
    _, tracks = read_smf(blob)
    assert any(e[1][:3] == b"\xff\x51\x03" for e in tracks[0])


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_export_all_creates_one_folder_per_song_and_instrument(tmp_path):
    rep = export.export_all([DATA], str(tmp_path), samples=False, song_audio="none")
    songs = sorted(os.listdir(tmp_path / "songs"))
    assert len(songs) == 10 and "CheckItOut" in songs                           # 10 songs, each folder holds its parts
    assert sorted(os.listdir(tmp_path / "songs" / "CheckItOut")) == ["CheckItOut_drums.mid", "CheckItOut_guitar.mid", "CheckItOut_microphone.mid"]
    assert sum(len(os.listdir(tmp_path / "songs" / s)) for s in songs) == 26     # 29 parts, 3 with no events at all
    ins = sorted(os.listdir(tmp_path / "instruments"))
    assert len(ins) == 22 and all((tmp_path / "instruments" / n / (n + ".sfz")).exists() for n in ins)
    assert not any((tmp_path / "instruments" / n / "samples").exists() for n in ins)   # --no-samples: definitions only
    kits = [n for n in ins if "kit" in n]
    assert len(kits) == 9
    names = sorted(os.listdir(tmp_path / "instruments" / "jamcaster_kit_2" / "grooves"))
    assert names == sorted(["metronome.mid"] + ["groove_%d.mid" % i for i in range(1, 5)]
                           + ["groove_%d_fill_%d.mid" % (i, j) for i in range(1, 5) for j in (1, 2)])
    assert not os.path.exists(tmp_path / "instruments" / "garage" / "grooves")      # guitars have no grooves
    assert (tmp_path / "README.txt").exists() and any("no event data" in r for r in rep)


def test_song_folder_groups_the_three_parts():
    assert export.song_folder("CheckItOut_guitar") == "CheckItOut" == export.song_folder("CheckItOut_drums")
    assert export.song_folder("Odd") == "Odd"


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_real_songs_keep_every_note_and_chord(tmp_path):
    import glob
    for f in sorted(glob.glob(os.path.join(DATA, "songs", "*.pjs"))):
        song = pjs.parse(open(f, "rb").read())
        recs = song["events"][0][1]
        if not recs:
            continue
        blob, st = export.song_to_midi(song)
        _, tracks = read_smf(blob)
        used = export._split_meta(recs)[2]       # tempo / time-signature continuation records look like notes but are not
        notes_in = sum(1 for i, r in enumerate(recs) if i not in used and r[1] & 0xF0 in (0x80, 0x90))
        notes_out = sum(1 for t in tracks for e in t if e[1][0] & 0xF0 in (0x80, 0x90) and e[1][0] < 0xF0)
        assert notes_in == notes_out, f
        if song["sig"] == "PJSG":
            assert sum(1 for t in tracks[1:] for e in t if e[1][:2] == b"\xff\x01" and e[1][3:4].isalpha()) == st["chords"], f
    # Check It Out is 164 BPM
    blob, _ = export.song_to_midi(pjs.parse(open(os.path.join(DATA, "songs", "CheckItOut_guitar.pjs"), "rb").read()))
    _, tracks = read_smf(blob)
    us = next(e[1] for e in tracks[0] if e[1][:3] == b"\xff\x51\x03")
    assert abs(60e6 / int.from_bytes(us[3:6], "big") - 164) < 0.5


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_each_groove_and_fill_is_its_own_single_track_file():
    from paperjamz import pji
    m = pji.pjid_model(open(os.path.join(DATA, "instruments", "jamcaster_kit_2.pji"), "rb").read())
    files = dict(export.kit_groove_files(m))
    assert len(files) == 1 + 4 * 3
    ppq, tracks = read_smf(files["groove_1.mid"])
    assert ppq == 960 and read_smf.fmt == 0 and len(tracks) == 1
    on = [(t, e[1], e[2]) for t, e in tracks[0] if e[0] == 0x99]
    assert on == [(t, b, c) for t, a, b, c, d in m["patterns"][0]["main"] if a == 0x99]
    assert max(t for t, _ in tracks[0]) == m["pat_ticks"]                          # exactly 2 bars
    _, fill = read_smf(files["groove_1_fill_2.mid"])
    assert max(t for t, _ in fill[0]) >= m["patterns"][0]["subs"][1][0]            # fill length (1 bar) is kept
    assert all(read_smf(b) is not None for b in files.values())


def _tree(root):
    return sorted(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/") for d, _, fs in os.walk(root) for f in fs)


def test_audio_format_argument():
    assert [export._audio_format(v) for v in ("flac", "WAV", "none", None, False, True)] == ["flac", "wav", "none", "none", "none", "wav"]
    with pytest.raises(ValueError):
        export._audio_format("mp3")


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_default_export_includes_flac_song_audio_with_tags(tmp_path):
    from test_flac import decode
    export.export_all([os.path.join(DATA, "songs", "CheckItOut_guitar.pjs")], str(tmp_path), samples=False)
    files = _tree(tmp_path / "songs")
    assert files == ["CheckItOut/CheckItOut_guitar.mid", "CheckItOut/audio/CheckItOut_guitar_backing_track.flac",
                     "CheckItOut/audio/CheckItOut_guitar_guitar_track.flac"]
    pcm, rate, tags = decode(open(tmp_path / "songs" / files[1], "rb").read())
    assert rate == 9375 and len(pcm) > 9375 * 100                                    # the whole song, not a stub
    assert tags["TITLE"] and tags["COMMENT"] == "backing track (no guitar)" and tags["ALBUM"] == "Paper Jamz Pro"
    from paperjamz import api
    assert pcm == list(api.Doc(os.path.join(DATA, "songs", "CheckItOut_guitar.pjs")).pcm(0))      # lossless


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_categories_and_formats_are_independent(tmp_path):
    song = os.path.join(DATA, "songs", "CheckItOut_microphone.pjs")
    kit = os.path.join(DATA, "instruments", "garage_kit_1.pji")

    a = tmp_path / "wav"
    export.export_all([song, kit], str(a), samples=False, song_audio="wav", song_midi=False)
    assert _tree(a / "songs") == ["CheckItOut/audio/CheckItOut_microphone_full_mix.wav"]       # no MIDI, WAV audio
    assert (a / "instruments" / "garage_kit_1" / "garage_kit_1.sfz").exists()

    b = tmp_path / "songs_only"
    export.export_all([song, kit], str(b), instruments=False, song_audio="none")
    assert _tree(b) == ["README.txt", "songs/CheckItOut/CheckItOut_microphone.mid"]            # no instruments folder at all

    c = tmp_path / "instruments_only"
    export.export_all([song, kit], str(c), songs=False, samples=False)
    assert not (c / "songs").exists() and (c / "instruments" / "garage_kit_1" / "grooves").is_dir()

    d = tmp_path / "audio_only"
    export.export_all([song], str(d), song_midi=False)
    assert _tree(d / "songs") == ["CheckItOut/audio/CheckItOut_microphone_full_mix.flac"]


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_a_song_with_no_events_still_gets_its_audio(tmp_path):
    export.export_all([os.path.join(DATA, "songs", "LoveKaraoke_drums.pjs")], str(tmp_path))
    assert _tree(tmp_path / "songs") == ["LoveKaraoke/audio/LoveKaraoke_drums_full_mix.flac"]


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_extract_names_and_formats(tmp_path):
    from paperjamz import api
    d = api.Doc(os.path.join(DATA, "songs", "CheckItOut_guitar.pjs"))
    assert [d.stream_filename(i, "flac") for i in (0, 1)] == ["CheckItOut_guitar_backing_track.flac", "CheckItOut_guitar_guitar_track.flac"]
    k = api.Doc(os.path.join(DATA, "instruments", "garage_kit_1.pji"))
    assert k.stream_filename(7) == "garage_kit_1_stream07.wav"
    assert len(k.export_all(str(tmp_path), "flac")) == 18
    with pytest.raises(ValueError):
        k.write_audio(0, str(tmp_path / "x.mp3"), "mp3")
