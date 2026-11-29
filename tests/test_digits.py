"""Digit-template reading of the clock and gadget counters on labelled frames."""
from pathlib import Path

import cv2
import pytest

from r6playbook.detectors import read_clock, read_counter
from r6playbook.digits import load_templates
from r6playbook.layout import load_layout

SAMPLES = Path(__file__).parent.parent / "samples"

pytestmark = pytest.mark.skipif(not load_templates("clock"), reason="no clock templates built")


def frame(fname):
    p = SAMPLES / fname
    if not p.exists():
        pytest.skip(f"{fname} not in samples/")
    return cv2.imread(str(p))


@pytest.mark.parametrize("fname,layout,expected", [
    ("clipA_00s.png", "16x9", 101),            # 1:41
    ("clipA_04s.png", "16x9", 97),             # 1:37, bright sky behind the clock
    ("clipA_12s.png", "16x9", 89),             # 1:29
    ("clipA_20s.png", "16x9", None),           # death screen: clock hidden
    ("clipB_05s.png", "16x9", 36),             # 0:36, prep phase
    ("yt_16x9_attack.png", "16x9_margin", 176),   # 2:56, 1080p, other player
    ("yt_16x9_defense.png", "16x9_margin", 15),   # 0:15
])
def test_clock(fname, layout, expected):
    assert read_clock(frame(fname), load_layout(layout)) == expected


@pytest.mark.parametrize("fname,layout,expected", [
    ("clipA_00s.png", "16x9", (0, 1, 1)),               # dim grey 0 on the operator gadget
    ("clipA_12s.png", "16x9", (0, 1, 1)),
    ("yt_16x9_attack.png", "16x9_margin", (1, 2, 1)),
    ("yt_16x9_defense.png", "16x9_margin", (2, None, 1)),  # defense: no upper row
])
def test_counters(fname, layout, expected):
    f, lay = frame(fname), load_layout(layout)
    got = tuple(read_counter(f, lay, n) for n in ("unique", "row_upper", "row_lower"))
    assert got == expected
