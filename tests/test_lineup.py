"""Lineup screen, roster icons and the loadouts read from them."""
from pathlib import Path

import cv2
import pytest

from r6playbook.layout import load_layout
from r6playbook.lineup import (auto_loadouts, classify_icon, final_pick, footage_sides, is_lineup,
                          match_operator, read_card, round_lineups, round_operators)
from r6playbook.roster_icons import read_team, templates

SAMPLES = Path(__file__).parent.parent / "samples"


@pytest.mark.parametrize("raw,slug", [
    ("THUNDERBIRD", "thunderbird"), ("� MAVERICK", "maverick"), ("~DOKKAEBI", "dokkaebi"),
    ("CAPITAG", "capitao"), ("SOLID SNAKE", "solid-snake"), ("_THORN", "thorn"),
    ("BS", None), ("", None), ("PME 7 8 -F", None)])
def test_match_operator(raw, slug):
    assert match_operator(raw) == slug


def test_final_pick_prefers_the_last_pick():
    assert final_pick(["maverick"] * 5 + ["brava"] * 3 + ["maverick"] * 4) == "maverick"
    assert final_pick(["grim"] * 8 + ["hibana"] * 2) == "hibana"     # switched late
    assert final_pick(["grim"] * 8 + ["hibana"]) == "grim"           # one read isn't enough
    assert final_pick([]) is None


def _row(t, rnd=None, lineup="", team="", **kw):
    return {"video_s": t, "round": rnd, "lineup": lineup, "team": team, "phase": "action", **kw}


def test_lineup_belongs_to_the_next_round():
    # the lineup shows while rows still carry the round that just ended (no clock on screen)
    rows = [_row(0, lineup=",,,,thorn"), _row(1, lineup="vigil,,,,thorn"), _row(5, 1),
            _row(100, 1), _row(101, 1, lineup="lesion,,,,goyo"),
            _row(102, 1), _row(103, 1, lineup="lesion,,,,goyo"), _row(130, 2)]
    lu = round_lineups(rows)
    assert lu[1] == ["vigil", None, None, None, "thorn"]
    assert lu[2] == ["lesion", None, None, None, "goyo"]


def test_roster_icons_beat_the_lineup():
    rows = [_row(0, lineup=",,,,maverick"), _row(1, lineup=",,,,maverick"), _row(10, 1),
            _row(11, 1, team="thermite,,,,grim"), _row(12, 1, team="thermite,,,,grim")]
    assert round_operators(rows)[1] == ["thermite", None, None, None, "grim"]


def test_auto_loadouts_vote_within_the_operators_options():
    rows = [_row(0, lineup=",,,,grim"), _row(1, lineup=",,,,grim")]
    for t in range(10, 20):   # G row icon reads; 'Barbed Wire' is a misread Grim can't take
        rows.append(_row(t, 1, secondary_row="row_upper", drone_view=0,
                         icon_upper="Barbed Wire" if t < 13 else "Impact EMP Grenade"))
    lo, team = auto_loadouts(rows)
    assert lo[1].name == "Grim" and lo[1].gadget == "Impact EMP Grenade"
    assert footage_sides(rows) == {1: "attack"}


def _sample(name):
    p = SAMPLES / name
    if not p.exists():
        pytest.skip(f"{name} not in samples/")
    return cv2.imread(str(p))


def test_read_lineup_screen():
    f = _sample("lineup_outback_3x2_720p.png")
    assert is_lineup(f)
    assert [read_card(f, i) for i in range(5)] == ["thatcher", "maverick", None, "glaz", "hibana"]
    assert not is_lineup(_sample("ingame_hibana_outback_3x2_720p.png"))


@pytest.mark.parametrize("name,own", [
    ("ingame_hibana_outback_3x2_720p.png", "hibana"),
    ("ingame_grim_outback_3x2_720p.png", "grim"),       # the lineup's last read said Maverick
    ("ingame_goyo_villa_3x2_720p.png", "goyo")])
def test_own_operator_from_roster_icon(name, own):
    if not templates():
        pytest.skip("no operator icon templates")
    assert read_team(_sample(name), load_layout("3x2_stretched")).split(",")[-1] == own


def test_gadget_icon():
    f = _sample("ingame_grim_outback_3x2_720p.png")
    lay = load_layout("3x2_stretched")
    from r6playbook.layout import crop
    roi = crop(f, lay.box("icon_upper", f.shape[1], f.shape[0]))
    name, score = classify_icon(roi, ["Claymore", "Hard Breach Charge", "Impact EMP Grenade"])
    assert name == "Impact EMP Grenade" and score > 0.6


def test_no_operator_twice_on_a_team():
    rows = [_row(0, lineup="frost,,,,thorn"), _row(1, lineup="frost,,,,thorn"), _row(10, 1),
            _row(11, 1, team=",frost,,,thorn"), _row(12, 1, team=",frost,,,thorn")]
    assert round_operators(rows)[1] == [None, "frost", None, None, "thorn"]


def test_roster_icon_read_twice_keeps_the_stronger_slot():
    rows = [_row(10, 1, team="frost,frost,,,thorn"), _row(11, 1, team="frost,frost,,,thorn"),
            _row(12, 1, team=",frost,,,thorn")]
    assert round_operators(rows)[1] == [None, "frost", None, None, "thorn"]


def test_round_enemies_vote_and_no_duplicates():
    from r6playbook.lineup import round_enemies
    rows = [{"round": 2, "phase": "action", "enemy_ops": e} for e in
            ["twitch,,finka,,", "twitch,,finka,,", "twitch,twitch,finka,,", "twitch,ash,,,", "mute,,smoke,,", ",,smoke,,"]]
    got = round_enemies(rows)[2]
    assert got[0] == "twitch" and got[1] == "ash"           # slot 2's twitch loses to slot 1's 4 votes
    assert got[2] == "finka" and got.count("twitch") == 1


def test_round_enemies_drops_own_side_operators():
    from r6playbook.lineup import round_enemies
    # you're defending, so the enemies attack: a Mute read in slot 1 is a misread
    rows = [{"round": 1, "phase": "action", "side": "defense", "enemy_ops": e} for e in
            ["mute,finka,,,", "mute,finka,,,", "ash,finka,,,"]]
    got = round_enemies(rows)[1]
    assert got[0] == "ash" and got[1] == "finka"
