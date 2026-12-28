import math

from paperjamz import adpcm, pjs


def _song():
    pcm = [int(9000 * math.sin(2 * math.pi * 220 * i / 18750)) for i in range(18750 * 2)]
    data = adpcm.encode_frames(pcm)
    ev = [(0, 0xFF, 0x51, 0x03, 0x07), (0, 0xA1, 0x20, 0, 0),
          (0, 0x91, 0x40, 0x7F, 0), (0, 0x91, 0x42, 0x7F, 0),
          (0, 0x90, 52, 0x7F, 0), (0, 0x90, 56, 0x7F, 0), (0, 0x90, 59, 0x7F, 0),
          (0, 0xB0, 0x55, 0, 0),
          (18750, 0x80, 52, 0, 0), (18750, 0x80, 56, 0, 0), (18750, 0x80, 59, 0, 0),
          (18750, 0x90, 57, 0x7F, 0), (18750, 0x90, 60, 0x7F, 0), (18750, 0x90, 64, 0x7F, 0),
          (18750, 0xB0, 0x55, 0, 0)]
    return pjs.make_song("PJSD", "Synthetic", "Nobody", b"0123456789abcdef",
                         [dict(rate=18750, nsamples=len(pcm), data=data)], ev)


def test_built_song_parses_back_identically():
    song = _song()
    blob = pjs.build(song)
    again = pjs.parse(blob)
    assert pjs.build(again) == blob                       # stable under parse/build
    assert again["sig"] == "PJSD"
    assert dict(again["meta"])[1] == b"Synthetic"
    assert dict(again["meta"])[0x10000] == len(blob).to_bytes(4, "little")   # file-size field is recomputed
    assert again["streams"][0]["nsamples"] == song["streams"][0]["nsamples"]
    assert len(again["streams"][0]["data"]) == adpcm.stream_bytes_for(again["streams"][0]["nsamples"])


def test_event_helpers():
    song = pjs.parse(pjs.build(_song()))
    assert round(pjs.tempo_bpm(song)) == 120
    chords, cues = pjs.chords_and_cues(song)
    assert [(round(t, 3), r, q) for t, r, q in chords] == [(0.0, 52, "major"), (1.0, 57, "minor")]   # E major, A minor
    assert cues == [0.0, 1.0]
    assert pjs.key_changes(song)[0][1] == [64, 66]
