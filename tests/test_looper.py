import pytest

np = pytest.importorskip("numpy")
from paperjamz.sim import Looper  # noqa: E402


class FakeKit:
    def hit(self, note, vel=127, out_rate=1000):
        return np.full(10, note * vel / 127.0, dtype=np.float32)


def test_overdub_layers_and_wraps_into_the_loop():
    lp = Looper(FakeKit(), bpm=120.0, bars=2, out_rate=1000)      # 2 bars at 120 BPM = 4.0 s
    assert abs(lp.loop_seconds - 4.0) < 1e-9
    lp.record(0.0, 1)
    lp.record(1.0, 2)
    lp.record(4.0 + 1.0, 3)                                       # past the end: wraps to 1.0 s (overdub)
    out = lp.render(loops=2, tail=0.1)
    assert out[0] == 1 and out[1000] == 5                         # second pass layers hits 2 and 3 at 1.0 s
    assert out[4000] == 1 and out[5000] == 5                      # loop repeats
