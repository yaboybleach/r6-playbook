"""Frames by their real time on a variable-frame-rate video (as the recorder makes: it skips
frames while the screen doesn't change), where counting frames drifts from the real time."""
from fractions import Fraction

import numpy as np
import pytest

av = pytest.importorskip("av")
from r6playbook.frames import FrameReader, frames_at  # noqa: E402
from r6playbook.source import VideoSource  # noqa: E402

# a burst at 20 fps, a 3 s still screen (no frames), then 20 fps again, then a long still
TIMES = [0.25 + i / 20 for i in range(20)] + [4.0 + i / 20 for i in range(60)] + [12.0]


def _vfr(path):
    c = av.open(str(path), "w")
    s = c.add_stream("libx264", rate=20)
    s.width, s.height, s.pix_fmt = 64, 48, "yuv420p"
    s.codec_context.time_base = Fraction(1, 1000)
    s.options = {"g": "10", "bf": "0"}
    for n, t in enumerate(TIMES):
        img = np.full((48, 64, 3), 10 + n * 3, np.uint8)
        f = av.VideoFrame.from_ndarray(img, format="bgr24")
        f.pts, f.time_base = round(t * 1000), Fraction(1, 1000)
        for p in s.encode(f):
            c.mux(p)
    for p in s.encode():
        c.mux(p)
    c.close()


_MEANS: dict = {}


def _n(img):
    """Which frame (its number in TIMES) an image is: the one with the nearest brightness."""
    return min(range(len(_MEANS["m"])), key=lambda i: abs(_MEANS["m"][i] - float(img.mean())))


@pytest.fixture(autouse=True)
def _frame_means(tmp_path):
    v = tmp_path / "vfr.mp4"
    _vfr(v)
    with av.open(str(v)) as c:
        _MEANS["m"] = [float(f.to_ndarray(format="bgr24").mean()) for f in c.decode(c.streams.video[0])]
    assert len(_MEANS["m"]) == len(TIMES)


def test_the_frame_at_a_time_is_the_one_on_screen(tmp_path):
    v = tmp_path / "vfr.mp4"
    with FrameReader(str(v)) as r:
        assert _n(r.at(0.0)) == 0 and _n(r.at(0.52)) == 5   # before the first frame (0.25 s): that frame
        assert _n(r.at(2.5)) == 19                      # the still screen: the last frame before it
        assert _n(r.at(4.0)) == 20 and _n(r.at(6.0)) == 60
        assert _n(r.at(0.52)) == 5                      # going back seeks (to before the first keyframe too)
        assert _n(r.at(0.1)) == 0
        assert _n(r.at(11.0)) == 79 and r.time == pytest.approx(6.95)
        assert _n(r.at(12.0)) == 80
    # counting frames would have said frame 60 (6.0 s here) is at 60 / avg fps


def test_samples_are_on_real_time(tmp_path):
    v = tmp_path / "vfr.mp4"
    got = [(t, _n(f)) for t, f in VideoSource(str(v), fps=1, start=0, end=7)]
    assert got == [(0.0, 0), (1.0, 15), (2.0, 19), (3.0, 19), (4.0, 20), (5.0, 40), (6.0, 60), (7.0, 79)]
    part = [(t, _n(f)) for t, f in VideoSource(str(v), fps=1, start=5, end=7)]
    assert part == got[5:]                              # a part starting mid-video agrees
    assert [(t, _n(f)) for t, f in frames_at(str(v), [6.0, 0.52])] == [(0.52, 5), (6.0, 60)]
    assert [(t, _n(f)) for t, f in VideoSource(str(v), fps=1, start=0, end=1)] == got[:2]   # seeking to 0 works


def test_motion_pairs_use_the_frame_on_screen_a_moment_later(tmp_path):
    v = tmp_path / "vfr.mp4"
    pairs = {}
    list(VideoSource(str(v), fps=1, start=4, end=6, pair_gap=0.1,
                     on_pair=lambda t, a, b: pairs.__setitem__(t, (_n(a), _n(b)))))
    assert pairs == {4.0: (20, 22), 5.0: (40, 42), 6.0: (60, 62)}
