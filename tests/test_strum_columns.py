"""Which column is which strum (the stream numbers below are garage's; other instruments number their streams differently). Settled by the user, by ear, 2027-01-01: in the garage instrument, stream 16 (0-based) is the up strum and stream 23 the
down strum.  The instrument tables put them in columns 4 and 5 (major chords, strum 1 and strum 2)."""
import glob
import os

import pytest

from paperjamz import pji, sim


def test_the_simulator_reads_strum_1_as_up_and_strum_2_as_down():
    assert sim.ART["up"] == 0 and sim.ART["down"] == 1
    assert sim.ART["palm_up"] == 2 and sim.ART["palm_down"] == 3


DATA = os.environ.get("PJ_DATA", "")


@pytest.mark.skipif(not DATA, reason="needs the stock instruments (set PJ_DATA to the Paper Jamz folder)")
@pytest.mark.parametrize("name", ["garage", "jamcaster"])
def test_up_and_down_strum_streams_sit_in_columns_4_and_5(name):
    path = glob.glob(os.path.join(DATA, "instruments", name + ".pji"))
    if not path:
        pytest.skip(name + " not in the folder")
    m = pji.pjig_model(open(path[0], "rb").read())
    e, lo = m["entries"], m["lo"]
    row = 45 - lo                                    # A2, the sample's own pitch (ratio 1)
    assert e[row * 12 + 4][0] == 16                  # strum 1 = the up strum
    assert e[row * 12 + 5][0] == 23                  # strum 2 = the down strum


def _partition(m, col):
    seen, out = {}, []
    for r in range(m["hi"] - m["lo"] + 1):
        s, ratio, flags = m["entries"][r * 12 + col]
        out.append((seen.setdefault(s, len(seen)), ratio, flags))
    return out


@pytest.mark.skipif(not DATA, reason="needs the stock instruments (set PJ_DATA to the Paper Jamz folder)")
def test_every_stock_guitar_instrument_has_the_same_layout_but_its_own_stream_numbers():
    files = [f for f in sorted(glob.glob(os.path.join(DATA, "instruments", "*.pji"))) if "_kit_" not in f]
    models = []
    for f in files:
        data = open(f, "rb").read()
        models.append(pji.pjig_model(data))
    assert len(models) >= 5
    ref = models[0]
    for m in models[1:]:
        assert (m["lo"], m["hi"]) == (ref["lo"], ref["hi"])
        for col in range(12):
            assert _partition(m, col) == _partition(ref, col), col
    row = 45 - ref["lo"]
    assert len({m["entries"][row * 12 + 4][0] for m in models}) > 1          # ... but the stream numbers are not shared


@pytest.mark.skipif(not DATA, reason="needs the stock instruments (set PJ_DATA to the Paper Jamz folder)")
def test_every_stock_drum_kit_has_the_same_layout_but_its_own_stream_numbers():
    files = sorted(glob.glob(os.path.join(DATA, "instruments", "*_kit_*.pji")))
    assert len(files) >= 3

    def layout(f):
        m = pji.parse(open(f, "rb").read())
        nc, n = m["ncols"], m["hi"] - m["lo"] + 1
        seen, part, kick = {}, [], None
        for r in range(n):
            ents = [m["entries"][r * nc + c] for c in range(nc)]
            part.append(tuple(seen.setdefault(e[0], len(seen)) for e in ents) + tuple(e[1:] for e in ents))
        kick = m["by_off"][m["entries"][(36 - m["lo"]) * nc][0]]
        return part, kick

    layouts = [layout(f) for f in files]
    assert all(p == layouts[0][0] for p, _ in layouts)
    assert len({k for _, k in layouts}) > 1                  # the kick is not the same stream number in every kit
