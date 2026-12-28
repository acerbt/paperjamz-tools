import os

import pytest

from paperjamz import api, pji

DATA = os.environ.get("PJ_DATA")


def fake_kit(groups):
    """A minimal kit model: groups = {stream index: [notes]}; entries keyed by a fake file offset per stream."""
    entries, by_off, note_stream = [], {}, {}
    for si, notes in groups.items():
        by_off[1000 + si] = si
        for n in notes:
            note_stream[n] = si
    lo, hi = min(note_stream), max(note_stream)
    by_off[1999] = 99                                   # filler sample for notes the test does not care about
    for n in range(lo, hi + 1):
        off = 1000 + note_stream[n] if n in note_stream else 1999
        entries += [(off, 65536, 4096)] * 2
    return dict(lo=lo, hi=hi, ncols=2, entries=entries, by_off=by_off)


def test_shared_samples_are_named_for_what_plays():
    ins = fake_kit({0: [35, 36], 1: [37, 38, 39, 40], 2: [49], 3: [52], 4: [55, 57], 5: [41, 43]})
    notes, streams = api.kit_labels(ins)
    assert notes[38] == "Snare" and notes[37] == "Snare (GM Side Stick key)" and notes[39] == "Snare (GM Hand Clap key)"
    assert notes[55] == "Crash 2 (GM Splash Cymbal key)" and notes[57] == "Crash 2"
    assert notes[40] == "Snare" and notes[41] == "Floor tom" and notes[35] == "Kick"
    assert notes[49] == "Crash Cymbal 1" and notes[52] == "Chinese Cymbal"          # crash 1 and china were already right
    assert streams[1] == "Snare" and streams[4] == "Crash 2" and streams[0] == "Kick" and streams[5] == "Floor tom"


def test_unknown_sharing_is_described_not_guessed():
    notes, streams = api.kit_labels(fake_kit({0: [42, 44]}))
    assert streams[0] == "Closed Hi-Hat / Pedal Hi-Hat"


@pytest.mark.skipif(not DATA, reason="set PJ_DATA to the Paper Jamz folder")
def test_all_nine_kits_share_samples_the_same_way_and_the_shorter_click_is_the_metronome(tmp_path):
    import glob
    from paperjamz import sfz, sim
    for f in sorted(glob.glob(os.path.join(DATA, "instruments", "*kit*.pji"))):
        doc = api.Doc(f)
        notes, streams = api.kit_labels(doc.ins)
        assert all(notes[n].startswith("Snare") for n in (37, 38, 39, 40)), f
        assert notes[55].startswith("Crash 2") and notes[57].startswith("Crash 2"), f
        on_i, off_i = doc.ins["clicks"]
        dur = lambda i: doc.streams[i]["nsamples"] / doc.streams[i]["rate"]
        assert dur(off_i) < dur(on_i), f                           # table: ON-style first (longer), OFF-style second (shorter)
        assert any("metronome tick" in s["label"] and "shorter" in s["label"] for s in doc.streams), f
        m = pji.pjid_model(open(f, "rb").read())
        kit_stream = lambda i: m["streams"][i]
        # the sim's metronome sample is the shorter click whatever order the streams are stored in
        shorter = min((c[0] for c in m["clicks"]), key=lambda i: kit_stream(i)["nsamples"])
        assert shorter == off_i, f
        sfz_path = sfz.export_sfz(f, str(tmp_path))[0]
        names = os.listdir(os.path.join(os.path.dirname(sfz_path), "samples"))
        assert any(n.startswith("s%02d_click_off_metronome" % off_i) for n in names), (f, names)
        assert any(n.startswith("s%02d_click_on_unused" % on_i) for n in names), f
        assert any(n.endswith("_snare.wav") for n in names) and any(n.endswith("_crash_2.wav") for n in names)
    # both stored orders exist in the shipped kits (short-then-long and long-then-short)
    orders = set()
    for f in glob.glob(os.path.join(DATA, "instruments", "*kit*.pji")):
        d = api.Doc(f)
        n = len(d.streams)
        orders.add(d.streams[n - 2]["nsamples"] < d.streams[n - 1]["nsamples"])
    assert orders == {True, False}
