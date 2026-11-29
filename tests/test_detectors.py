"""Detectors on hand-labelled frames (samples/ is local only, so tests skip without it).

Labels: U unknown "?", K known and alive, D dead. Enemy colours: clip = red, YouTube = blue."""
from pathlib import Path

import cv2
import pytest

from r6playbook.calibrate import detect_layout
from r6playbook.detectors import is_drone_lost, is_drone_view, is_lion_scan, read_roster
from r6playbook.layout import load_layout

SAMPLES = Path(__file__).parent.parent / "samples"

CASES = [
    ("clipA_00s.png", "16x9", "KDKUK"),
    ("clipA_04s.png", "16x9", "KDKDK"),   # slot 4 died while still unidentified
    ("clipA_12s.png", "16x9", "DDKDK"),
    ("clipB_05s.png", "16x9", "UUUUU"),
    ("yt_16x9_defense.png", "16x9_margin", "UUUUU"),
    ("yt_16x9_attack.png", "16x9_margin", "KKUUK"),   # slot 5: red-orange icon, alive
    ("yt_16x9_drone.png", "16x9_margin", "DKUKU"),    # slot 1: blue X
]


@pytest.mark.parametrize("fname,layout,expected", CASES)
def test_enemy_roster(fname, layout, expected):
    p = SAMPLES / fname
    if not p.exists():
        pytest.skip(f"{fname} not in samples/")
    assert read_roster(cv2.imread(str(p)), load_layout(layout), "enemy") == expected


DRONE_CASES = [
    ("yt_16x9_drone.png", "16x9_margin", True),
    ("yt_16x9_attack.png", "16x9_margin", False),
    ("yt_16x9_defense.png", "16x9_margin", False),
    ("clipA_00s.png", "16x9", False),
    ("clipA_12s.png", "16x9", False),
    ("clipB_05s.png", "16x9", True),
]


@pytest.mark.parametrize("fname,layout,expected", DRONE_CASES)
def test_drone_view(fname, layout, expected):
    p = SAMPLES / fname
    if not p.exists():
        pytest.skip(f"{fname} not in samples/")
    assert is_drone_view(cv2.imread(str(p)), load_layout(layout)) is expected


@pytest.mark.parametrize("fname,expected", [
    ("clipA_00s.png", "16x9"), ("clipA_12s.png", "16x9"), ("clipB_05s.png", "16x9"),
    ("yt_16x9_defense.png", "16x9_margin"), ("yt_16x9_attack.png", "16x9_margin"),
    ("yt_16x9_drone.png", "16x9_margin"),
])
def test_detect_layout(fname, expected):
    p = SAMPLES / fname
    if not p.exists():
        pytest.skip(f"{fname} not in samples/")
    layout, scores = detect_layout([(0, cv2.imread(str(p)))])
    assert layout.name == expected, scores


@pytest.mark.parametrize("fname,expected", [
    ("opselect_bank_3x2_720p.png", "bank"),
    ("opselect_nighthavenlabs_3x2_1080p.png", "nighthavenlabs"),
    ("clipA_00s.png", None),   # in-game frame: no map name
])
def test_read_map_name(fname, expected):
    from r6playbook.detectors import read_map_name
    p = SAMPLES / fname
    if not p.exists():
        pytest.skip(f"{fname} not in samples/")
    lay = "16x9" if fname.startswith("clip") else "3x2_stretched"
    assert read_map_name(cv2.imread(str(p)), load_layout(lay)) == expected


# The watched drone destroyed: red X over its indicator in the switcher (Kanal R4, 15:34).
LOST_CASES = [
    ("drone_alive_kanal_3x2_720p.png", "3x2_stretched", False),
    ("drone_lost_kanal_3x2_720p.png", "3x2_stretched", True),
    ("ingame_kanal_3x2_720p.png", "3x2_stretched", False),
    ("yt_16x9_attack.png", "16x9_margin", False),
]


@pytest.mark.parametrize("fname,layout,expected", LOST_CASES)
def test_drone_lost(fname, layout, expected):
    p = SAMPLES / fname
    if not p.exists():
        pytest.skip(f"{fname} not in samples/")
    assert is_drone_lost(cv2.imread(str(p)), load_layout(layout)) is expected


# Lion scan icon under the round header (Kanal R5 21:30 attack; R1 3:39 defense, enemy Lion).
LION_CASES = [
    ("lion_scan_kanal_3x2_720p.png", "3x2_stretched", True),
    ("lion_scan_defense_kanal_3x2_720p.png", "3x2_stretched", True),
    ("drone_alive_kanal_3x2_720p.png", "3x2_stretched", False),
    ("ingame_kanal_3x2_720p.png", "3x2_stretched", False),
    ("yt_16x9_attack.png", "16x9_margin", False),
]


@pytest.mark.parametrize("fname,layout,expected", LION_CASES)
def test_lion_scan(fname, layout, expected):
    p = SAMPLES / fname
    if not p.exists():
        pytest.skip(f"{fname} not in samples/")
    assert is_lion_scan(cv2.imread(str(p)), load_layout(layout)) is expected
