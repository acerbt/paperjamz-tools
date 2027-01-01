"""Which column is which strum. Settled by the user, by ear, 2027-01-01: in the garage instrument, stream 16 (0-based) is the up strum and stream 23 the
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
