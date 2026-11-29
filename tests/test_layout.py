"""The layout model must reproduce every set of regions measured by hand so far."""
import pytest

from r6playbook.layout import available_layouts, load_layout

# Hand-measured regions from the 3:2 proof of concept (fractions of the frame).
POC_3X2 = {
    "clock": (0.470, 0.008, 0.530, 0.062),
    "callout": (0.420, 0.812, 0.580, 0.862),   # PoC box (0.815-0.852) made taller: it clipped the "g" in Garage
    "unique": (0.866, 0.822, 0.892, 0.872),
    "row_upper": (0.748, 0.887, 0.768, 0.920),   # was "secondary"
    "row_lower": (0.748, 0.920, 0.768, 0.955),   # was "drones"
    "popups": (0.790, 0.350, 0.975, 0.680),       # top raised from 0.440: room for 2 stacked kills
    "death": (0.068, 0.805, 0.270, 0.860),
    "drone_keys": (0.050, 0.775, 0.310, 0.805),
}
POC_3X2_ENEMY_CX = [0.6133, 0.6427, 0.6724, 0.7016, 0.7313]

# Hand-measured on the 16:9 YouTube screenshots (samples/yt_16x9_*.png).
YT_16X9 = {
    "clock": (0.477, 0.074, 0.524, 0.113),
    "unique": (0.826, 0.775, 0.847, 0.825),
    "row_upper": (0.729, 0.834, 0.746, 0.864),
    "row_lower": (0.729, 0.866, 0.746, 0.895),
    "drone_keys": (0.107, 0.732, 0.316, 0.760),
}
YT_16X9_ENEMY_CX = [0.5925, 0.6165, 0.6404, 0.6644, 0.6884]

# Slot centres of the "?" marks in the native 16:9 Outplayed clip (720p).
CLIP_16X9_ENEMY_CX = [762 / 1280, 794 / 1280, 826 / 1280, 857.5 / 1280, 889 / 1280]


def centres(layout, w=1920, h=1080):
    return [((x0 + x1) / 2) / w for x0, _, x1, _ in layout.slots("enemy", w, h)]


@pytest.mark.parametrize("name,expected", POC_3X2.items())
def test_3x2_matches_poc(name, expected):
    got = load_layout("3x2_stretched").frac(name)
    assert got == pytest.approx(expected, abs=0.003)


def test_3x2_roster():
    assert centres(load_layout("3x2_stretched")) == pytest.approx(POC_3X2_ENEMY_CX, abs=0.002)


def test_16x9_roster_matches_clip():
    assert centres(load_layout("16x9"), 1280, 720) == pytest.approx(CLIP_16X9_ENEMY_CX, abs=0.003)


@pytest.mark.parametrize("name,expected", YT_16X9.items())
def test_margin_profile_matches_screenshots(name, expected):
    got = load_layout("16x9_margin").frac(name)
    assert got == pytest.approx(expected, abs=0.012)


def test_margin_roster():
    assert centres(load_layout("16x9_margin")) == pytest.approx(YT_16X9_ENEMY_CX, abs=0.003)


def test_own_team_mirrors_enemy():
    lay = load_layout("16x9")
    own, enemy = lay.slots("own", 1920, 1080), lay.slots("enemy", 1920, 1080)
    for (a0, _, a1, _), (b0, _, b1, _) in zip(own, reversed(enemy)):
        assert (a0 + a1) / 2 == pytest.approx(1920 - (b0 + b1) / 2, abs=1)


def test_all_profiles_load():
    for name in available_layouts():
        lay = load_layout(name)
        for el in lay.elements:
            x0, y0, x1, y1 = lay.box(el, 1280, 720)
            assert 0 <= x0 < x1 <= 1280 and 0 <= y0 < y1 <= 720, (name, el)
