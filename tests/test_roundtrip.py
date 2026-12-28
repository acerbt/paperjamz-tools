"""Byte-exact rebuild of every shipped song and instrument.

The game files are NOT part of this repository.  Point PJ_DATA at a folder containing
songs/*.pjs and instruments/*.pji (for example "Documents/Paper Jamz" after installing the
official desktop software); otherwise these tests are skipped.
"""
import glob
import os

import pytest

from paperjamz import api, pjs

DATA = os.environ.get("PJ_DATA", "")
FILES = sorted(glob.glob(os.path.join(DATA, "songs", "*.pjs")) + glob.glob(os.path.join(DATA, "instruments", "*.pji"))) if DATA else []
pytestmark = pytest.mark.skipif(not FILES, reason="set PJ_DATA to a folder with songs/ and instruments/")


@pytest.mark.parametrize("path", FILES, ids=[os.path.basename(f) for f in FILES])
def test_rebuild_is_byte_identical(path):
    data = open(path, "rb").read()
    assert api.rebuild(data) == data


@pytest.mark.parametrize("path", [f for f in FILES if f.endswith(".pjs")], ids=lambda p: os.path.basename(p))
def test_stream_lengths_follow_the_formula(path):
    from paperjamz import adpcm
    for st in pjs.parse(open(path, "rb").read())["streams"]:
        assert len(st["data"]) == adpcm.stream_bytes_for(st["nsamples"])
