"""Status effects and the detection scoring rules (r6playbook.status, events.status_events,
score.score_detections; docs/plan_detection_scoring.md).

The scenarios here are also the TypeScript port's test: their inputs and the items Python gives
are kept in desktop/test/fixtures/detections.json (rewrite it with R6PB_WRITE_FIXTURES=1), and
desktop/test/status.test.ts checks TypeScript gives the same items."""
import json
import os
from pathlib import Path

import pytest

from r6playbook.events import status_events
from r6playbook.score import score_detections
from r6playbook.status import alert_key

FIXTURE = Path(__file__).resolve().parents[1] / "desktop" / "test" / "fixtures" / "detections.json"


def rows_for(rnd, t0, t1, side="defense", **cols):
    """0.5 s rows of one round; cols: name -> value, or [(from, to, value), ...] spans."""
    out, t = [], t0
    while t <= t1 + 1e-9:
        r = {"video_s": round(t, 2), "round": rnd, "side": side, "phase": "action", "clock_s": 120,
             "health": 100, "health_stable": 100, "status": "", "alert": "", "motion": "still",
             "enemies": "UUUUU", "enemy_ops": ",,,,"}
        for k, v in cols.items():
            if isinstance(v, list):
                for a, b, x in v:
                    if a <= t <= b:
                        r[k] = x
            else:
                r[k] = v
        out.append(r)
        t += 0.5
    return out


def ev(t, rnd, name, detail=""):
    return {"video_s": t, "clock_s": 120, "round": rnd, "phase": "action", "event": name, "detail": detail}


def cases():
    """name -> (rows, extra events, fights, sides, lineups, won)."""
    c = {}
    # Lion: pinged with no damage before it / pinged after damage / never pinged
    lion = dict(status=[(101, 104, "lion:r")], alert=[(102.5, 103, "lion_pinged")])
    c["lion_unforced"] = (rows_for(1, 100, 106, **lion), [], [], {1: "defense"}, {}, {})
    c["lion_forced"] = (rows_for(1, 100, 106, **lion), [ev(102.0, 1, "damage", "100->80")], [], {1: "defense"}, {}, {})
    c["lion_held"] = (rows_for(1, 100, 106, status=[(101, 104, "lion:r")]), [], [], {1: "defense"}, {}, {})
    # Snake: the kill pop-up while Snake's roster slot turns dead / still and died / survived
    c["snake_killed"] = (rows_for(2, 200, 212, status=[(200, 202, "snake:r")],
                                  enemies=[(200, 204.5, "KKUUU"), (205, 212, "DKUUU")],
                                  enemy_ops="solid-snake,ace,,,"),
                         [ev(205.0, 2, "popup", "Kill")], [], {2: "defense"}, {}, {})
    c["snake_other_kill"] = (rows_for(2, 200, 212, status=[(200, 202, "snake:r")],
                                      enemies=[(200, 204.5, "KKUUU"), (205, 212, "KDUUU")],
                                      enemy_ops="solid-snake,ace,,,"),
                             [ev(205.0, 2, "popup", "Kill")], [], {2: "defense"}, {}, {})
    c["snake_still_died"] = (rows_for(3, 300, 308, status=[(300, 302, "snake:r")]),
                             [ev(306.0, 3, "death", "killed by x")], [], {3: "defense"}, {}, {})
    c["snake_survived"] = (rows_for(3, 300, 315, status=[(300, 302, "snake:r")]), [], [], {3: "defense"}, {}, {})
    # Dokkaebi: hung up / blew at 100 HP, survived and won a fight / blew at 50 HP / blew and died unhealed
    dok = dict(status=[(400, 404, "dokkaebi:r")])
    c["dokk_hung_up"] = (rows_for(4, 398, 410, **dok), [], [], {4: "defense"}, {}, {})
    c["dokk_survived_won"] = (rows_for(4, 398, 430, **dok, health_stable=[(398, 404, 100), (404.5, 430, 60)]),
                              [ev(404.5, 4, "damage", "100->60")],
                              [{"round": 4, "outcome": "won", "start_s": 412.0}], {4: "defense"},
                              {4: ["doc", "mute", "rook", "jager", "smoke"]}, {})
    c["dokk_low"] = (rows_for(4, 398, 430, **dok, health_stable=[(398, 404, 50), (404.5, 430, 10)]),
                     [ev(404.5, 4, "damage", "50->10")], [], {4: "defense"}, {}, {})
    c["dokk_died_unhealed"] = (rows_for(4, 398, 420, **dok, health_stable=[(398, 404, 100), (404.5, 420, 60)]),
                               [ev(404.5, 4, "damage", "100->60"), ev(418.0, 4, "death", "killed by x")],
                               [], {4: "defense"}, {}, {})
    c["dokk_round_won"] = (rows_for(4, 398, 420, **dok, health_stable=[(398, 404, 90), (404.5, 420, 50)]),
                           [ev(404.5, 4, "damage", "90->50")], [], {4: "defense"}, {}, {4: True})
    # Mute's jammers: Snake's radar hit you, Snake already on the enemy roster, Mute on your team
    c["mute_jammer"] = (rows_for(5, 498, 506, status=[(500, 501, "snake:r")], motion=[(501, 503, "moving")],
                                 enemies="KUUUU", enemy_ops="solid-snake,,,,"),
                        [ev(503.0, 5, "death", "killed by x"), ev(503.5, 5, "killer", "solid-snake")], [],
                        {5: "defense"}, {5: ["mute", "rook", "jager", "smoke", "bandit"]}, {})
    c["mute_no_detection"] = (rows_for(5, 498, 506, enemies="KUUUU", enemy_ops="solid-snake,,,,"),
                              [ev(503.0, 5, "death", "killed by x"), ev(503.5, 5, "killer", "solid-snake")], [],
                              {5: "defense"}, {5: ["mute", "rook", "jager", "smoke", "bandit"]}, {})
    # spotted by scan: shot and moved / did neither and died / did neither and lived
    c["spotted_both"] = (rows_for(6, 599, 620, alert=[(600, 600.5, "spotted_by_scan")],
                                  motion=[(601, 603, "moving")]),
                         [ev(601.0, 6, "shots", "weapon 1: 30->27")], [], {6: "defense"}, {}, {})
    c["spotted_died"] = (rows_for(6, 599, 620, alert=[(600, 600.5, "spotted_by_scan")]),
                         [ev(610.0, 6, "death", "killed by x")], [], {6: "defense"}, {}, {})
    c["spotted_lived"] = (rows_for(6, 599, 620, alert=[(600, 600.5, "spotted_by_scan")]), [], [], {6: "defense"}, {}, {})
    # Jackal: like Lion, keep moving while tracked. A buff (Doc's heal, healing or targeting) gives no item
    jk = dict(status=[(801, 806, "jackal:r")])
    c["jackal_still_died"] = (rows_for(8, 800, 812, **jk), [ev(808.0, 8, "death", "killed by x")], [], {8: "defense"}, {}, {})
    c["jackal_moved_died"] = (rows_for(8, 800, 812, **jk, motion=[(802, 804, "moving")]), [ev(808.0, 8, "death", "killed by x")],
                              [], {8: "defense"}, {}, {})
    c["jackal_moved_lived"] = (rows_for(8, 800, 812, **jk, motion=[(802, 804, "moving")]), [], [], {8: "defense"}, {}, {})
    c["jackal_still_lived"] = (rows_for(8, 800, 812, **jk), [], [], {8: "defense"}, {}, {})
    c["doc_heal"] = (rows_for(8, 800, 806, status=[(801, 802, "doc:w"), (802.5, 804, "doc:b")]), [], [], {8: "defense"}, {}, {})
    # Grim's bees: on site is fine (killing Grim while marked +1); off site costs 1 outside a fight,
    # 2 for starting one, nothing when they start it
    site = {9: ("2F Vault", "2F Office")}
    grim = dict(status=[(901, 905, "grim:r")])
    c["grim_on_site"] = (rows_for(9, 899, 910, room_stable="2F Vault", **grim), [], [], {9: "defense"}, {}, {}, site)
    c["grim_on_site_killed"] = (rows_for(9, 899, 910, room_stable="2F Office", **grim, enemies=[(899, 903.5, "KUUUU"), (904, 910, "DUUUU")],
                                         enemy_ops="grim,,,,"),
                                [ev(904.0, 9, "popup", "Kill")], [], {9: "defense"}, {}, {}, site)
    c["grim_roam_no_fight"] = (rows_for(9, 899, 910, room_stable="1F Lobby", **grim), [], [], {9: "defense"}, {}, {}, site)
    c["grim_roam_started_fight"] = (rows_for(9, 899, 910, room_stable="1F Lobby", **grim), [],
                                    [{"round": 9, "start_s": 903.0, "end_s": 906.0, "initiated": "player", "outcome": "died"}],
                                    {9: "defense"}, {}, {}, site)
    c["grim_roam_they_came"] = (rows_for(9, 899, 910, room_stable="1F Lobby", **grim), [],
                                [{"round": 9, "start_s": 903.0, "end_s": 906.0, "initiated": "enemy", "outcome": "won"}],
                                {9: "defense"}, {}, {}, site)
    c["grim_room_unknown"] = (rows_for(9, 899, 910, **grim), [], [], {9: "defense"}, {}, {}, site)
    # the spectator screen: icons read with no health bar on screen don't count
    c["no_hud"] = (rows_for(7, 700, 706, status=[(701, 704, "lion:r")], health=None), [], [], {7: "defense"}, {}, {})
    return c


def run(case):
    rows, extra, fights, sides, lineups, won = case[:6]
    sites = case[6] if len(case) > 6 else {}
    events = sorted(status_events(rows) + extra, key=lambda e: e["video_s"])
    return events, score_detections(rows, events, fights, sides, lineups, won, sites)


EXPECT = {
    "lion_unforced": [-2], "lion_forced": [0], "lion_held": [0],
    "snake_killed": [2], "snake_other_kill": [0], "snake_still_died": [-2], "snake_survived": [0],
    "dokk_hung_up": [0], "dokk_survived_won": [2], "dokk_low": [-1], "dokk_died_unhealed": [-2],
    "dokk_round_won": [2],
    "mute_jammer": [0, -1], "mute_no_detection": [],
    "spotted_both": [0], "spotted_died": [-1], "spotted_lived": [0],
    "no_hud": [], "jackal_still_died": [-2], "jackal_moved_died": [-1], "jackal_moved_lived": [0], "jackal_still_lived": [0], "doc_heal": [],
    "grim_on_site": [0], "grim_on_site_killed": [1], "grim_roam_no_fight": [-1], "grim_roam_started_fight": [-2],
    "grim_roam_they_came": [0], "grim_room_unknown": [0],
}


@pytest.mark.parametrize("name", sorted(EXPECT))
def test_detection_rules(name):
    _, items = run(cases()[name])
    assert [u["score"] for u in items] == EXPECT[name], [u["reasons"] for u in items]


def test_reasons_say_why():
    _, items = run(cases()["dokk_survived_won"])
    assert items[0]["reasons"] == ("let Dokkaebi's phone blow at 100 HP and survived: no more calls "
                                   "(Doc on your team); then won a fight within 30 s")
    _, items = run(cases()["mute_jammer"])
    assert "Mute on your team" in items[1]["reasons"]


def test_status_events_merge_flicker():
    rows = rows_for(1, 0, 10, status=[(1, 3, "rook:b|lion:r"), (3.5, 3.5, "rook:b"), (4, 5, "rook:b|lion:r")])
    got = [(e["event"], e["detail"]) for e in status_events(rows)]
    assert got == [("buff", "rook"), ("debuff", "lion"), ("buff_end", "rook"), ("debuff_end", "lion")]   # both end together


def test_alert_keys():
    assert alert_key("PINGED BY LION'S EE-ONE-D") == "lion_pinged"
    assert alert_key("SPOTTED BY SCAN") == "spotted_by_scan"
    assert alert_key("Position revealed to Deimos") == "revealed_to_deimos"
    assert alert_key("YOUR TEAM") == "other"
    assert alert_key("~ |") == ""


def test_fixture_for_typescript_is_current():
    data = {}
    for name, case in sorted(cases().items()):
        rows, extra, fights, sides, lineups, won = case[:6]
        sites = case[6] if len(case) > 6 else {}
        events, items = run(case)
        data[name] = {"rows": rows, "extra": extra, "fights": fights, "sides": sides, "lineups": lineups,
                      "won": won, "sites": sites, "events": events, "items": items}
    text = json.dumps(data, indent=1, sort_keys=True) + "\n"
    if os.environ.get("R6PB_WRITE_FIXTURES") == "1":
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(text, encoding="utf-8")
    assert FIXTURE.exists() and FIXTURE.read_text(encoding="utf-8") == text, \
        "run with R6PB_WRITE_FIXTURES=1 to rewrite desktop/test/fixtures/detections.json"


def test_white_ring_only_for_doc():
    """A white ring counts only round a recognised Doc glyph (white is everywhere in the background)."""
    import cv2
    import numpy as np
    from r6playbook.layout import load_layout
    from r6playbook.status import read_status, status_templates
    lay = load_layout("16x9")
    tpl = next(v for k, v in status_templates().items() if k.startswith("doc|"))
    for glyph, want in ((tpl, "doc:w"), (np.rot90(tpl), "")):
        f = np.full((1080, 1920, 3), 60, np.uint8)
        (ox0, oy0, ox1, oy1), (ix0, iy0, ix1, iy1) = lay.status_slots(1920, 1080)[0]
        cx, cy = (ox0 + ox1) // 2, (oy0 + oy1) // 2
        cv2.ellipse(f, (cx, cy), ((ox1 - ox0) * 3 // 8, (oy1 - oy0) * 3 // 8), 0, 0, 360, (235, 235, 235), 4)
        f[iy0:iy1, ix0:ix1] = 20
        m = cv2.resize(glyph.astype(np.float32), (ix1 - ix0, iy1 - iy0), interpolation=cv2.INTER_NEAREST) > 0.5
        f[iy0:iy1, ix0:ix1][m] = (230, 170, 40)       # Doc's glyph is blue (BGR)
        assert read_status(f, lay) == want
