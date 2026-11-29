from r6playbook.events import build, detect_side, stable


def row(t, enemies="UUUUU", drone=0, **kw):
    return {"video_s": t, "enemies": enemies, "drone_view": drone, **kw}


def test_stable_needs_repeats():
    assert stable([1, 2, 2, 3, 3, 3], 2) == [None, None, 2, 2, 3, 3]
    assert stable([None, None, 5, ""], 2) == [None, None, None, None]


def test_events_sorted_by_time():
    rows = [row(0, callout="A Room"), row(0.5, callout="A Room"), row(1, drone=1),
            row(1.5, drone=1, callout="B Room"), row(2, callout="B Room"), row(2.5, death="x")]
    _, events = build(rows)
    times = [e["video_s"] for e in events]
    assert times == sorted(times)


def test_enemy_down_and_sticky_deaths():
    seq = ["KKKKK", "KKKKK", "KDKKK", "KDKKK", "KKKKK", "KKKKK", "DDKKK", "DDKKK"]
    _, events = build([row(i, e) for i, e in enumerate(seq)])
    downs = [(e["video_s"], e["detail"]) for e in events if e["event"] == "enemy_down"]
    # slot 2 dies once (the hidden-bar KKKKK doesn't resurrect it), then slot 1
    assert downs == [(3, "slot 2, 4 alive"), (7, "slot 1, 3 alive")]


def test_new_round_clears_deaths():
    seq = ["DKKKK", "DKKKK", "UUUUU", "UUUUU", "UKUUU", "UKUUU"]
    rows, _ = build([row(i, e) for i, e in enumerate(seq)])
    assert rows[-1]["enemies_stable"] == "UKUUU"


def test_clock_garbage_dropped():
    rows, _ = build([row(0, clock_s=219), row(1, clock_s=95)])
    assert [r["clock_s"] for r in rows] == [None, 95]


def test_side_from_counter_rows():
    attack = [row(i, row_upper=2, row_lower=1) for i in range(12)]
    defense = [row(i, row_upper=None, row_lower=1) for i in range(12)]
    assert detect_side(attack) == "attack"
    assert detect_side(defense) == "defense"
    rows, _ = build(defense, "defense")
    assert rows[0]["secondary"] == 1 and rows[0]["drones"] is None


def test_clean_killer_name():
    from r6playbook.detectors import clean_name
    assert clean_name("Â¢ tompearlmemommy /") == "tompearlmemommy"
    assert clean_name("rOyal_Knife") == "rOyal_Knife"
    assert clean_name(" / ") == ""


def test_damage_and_shots_dated_to_first_sample():
    hp = [100, 100, 80, 80, 80, 45, 45, 45]
    am = [30, 30, 30, 27, 25, 25, 31, 31]      # fires from 1.5 s, reloaded at 3.0 s (seen twice)
    rows = [row(i * 0.5, health=h, ammo_1=a, ammo_2=12) for i, (h, a) in enumerate(zip(hp, am))]
    _, events = build(rows, "attack")
    got = [(e["video_s"], e["event"], e["detail"]) for e in events if e["event"] in ("damage", "shots", "reload")]
    assert got == [(1.0, "damage", "100->80"), (1.5, "shots", "weapon 1: 30->25"),
                   (2.5, "damage", "80->45"), (3.5, "reload", "weapon 1: 25->31")]


def test_single_misread_is_not_damage():
    rows = [row(i, health=h) for i, h in enumerate([100, 100, 10, 100, 100])]
    _, events = build(rows, "attack")
    assert not [e for e in events if e["event"] == "damage"]


def test_side_from_prep_phase():
    prep_drone = [dict(row(i, drone=1), phase="prep") for i in range(20)]
    prep_foot = [dict(row(i), phase="prep") for i in range(20)]
    assert detect_side(prep_drone) == "attack"
    assert detect_side(prep_foot) == "defense"
    assert detect_side([row(i, row_upper=2, row_lower=1) for i in range(3)]) is None   # too little


def test_lion_scan_is_one_event_per_scan():
    from r6playbook.events import build
    # icon seen for ~4 s with a dip (pulse ring), then a second scan 10 s later
    seen = [0, 1, 1, 0, 1, 1, 1, 0] + [0] * 20 + [1, 1, 1]
    rows = [{"video_s": t * 0.5, "clock_s": 150 - int(t * 0.5), "enemies": "UUUUU", "drone_view": 0,
             "callout": "", "lion_scan": s, "death": "", "popups": ""} for t, s in enumerate(seen)]
    _, events = build(rows, "attack")
    scans = [e for e in events if e["event"] == "lion_scan"]
    assert [e["detail"] for e in scans] == ["teammate", "teammate"]


def test_a_recording_with_two_matches_is_split_on_the_map_name():
    from r6playbook.cli import split_matches
    rows = [{"video_s": t, "map_name": "BANK" if t == 1 else ("CLUB HOUSE" if t == 50 else "")} for t in range(100)]
    parts = split_matches(rows)
    assert [len(p) for p in parts] == [50, 50]
    assert split_matches(rows[:40]) == [rows[:40]]


def test_clock_estimated_where_the_death_card_covers_it():
    from r6playbook.events import estimate_clock
    rows = [{"video_s": t, "round": 4, "phase": "action", "clock_s": c} for t, c in
            ((912.0, 176), (912.5, 175), (912.75, None), (914.5, None), (916.0, 172))]
    rows.insert(0, {"video_s": 905.0, "round": 4, "phase": "prep", "clock_s": None})
    rows.append({"video_s": 940.0, "round": 4, "phase": "action", "clock_s": None})   # > 15 s from any reading
    estimate_clock(rows)
    assert [r["clock_est"] for r in rows] == [None, 176, 175, 175, 173, 172, None]


def test_ammo_off_the_hud_is_not_shots():
    """The between-rounds scoreboard has a number where the ammo box is; with no health on
    screen it isn't the player's HUD, so a change there isn't shooting."""
    from r6playbook.events import build
    rows = []
    for i in range(12):
        hud = i < 6
        rows.append({"video_s": i * 0.5, "clock_s": 60 - i // 2 if hud else None, "enemies": "UUUUU",
                     "drone_view": 0, "health": 100 if hud else None, "ammo_1": 30 if hud else 7 - (i > 8) * 6,
                     "ammo_2": None, "unique": None, "row_upper": None, "row_lower": None,
                     "callout_raw": "", "death": "", "popups": "", "map_name": ""})
    _, events = build(rows, "attack")
    assert not [e for e in events if e["event"] == "shots"]


def test_reloading_early_shows_the_chambered_round():
    from r6playbook.events import chambered_reloads
    seq = [(0.0, 21), (0.25, 19), (0.5, 18), (0.75, 1), (1.0, 1), (1.5, None), (1.75, 21)]
    rr = [{"video_s": t, "ammo_1": v} for t, v in seq]
    assert chambered_reloads(rr, "ammo_1") == 2
    assert [r["ammo_1"] for r in rr] == [21, 19, 18, 18, 18, None, 21]
    # firing down to the last round over a few seconds, then reloading: real shots
    rr = [{"video_s": t, "ammo_1": v} for t, v in [(0.0, 6), (0.5, 4), (1.0, 2), (1.5, 1), (3.0, 21)]]
    assert chambered_reloads(rr, "ammo_1") == 0
    # down to 1 with no reload after: left alone
    rr = [{"video_s": t, "ammo_1": v} for t, v in [(0.0, 20), (0.25, 1), (9.0, 1)]]
    assert chambered_reloads(rr, "ammo_1") == 0


def test_the_plant_is_an_event_and_times_later_fights():
    from r6playbook.fights import _after_plant
    rows = [{"video_s": t * 0.5, "clock_s": 60 - int(t * 0.5), "enemies": "KKKKK", "drone_view": 0, "callout": "",
             "health": 100, "row_upper": 2, "row_lower": 1, "death": "", "popups": "", "planted": 0} for t in range(20)]
    rows += [{"video_s": 10 + t * 0.5, "clock_s": None, "enemies": "KKKKK", "drone_view": 0, "callout": "",
              "health": 100, "row_upper": 2, "row_lower": 1, "death": "", "popups": "", "planted": 1} for t in range(20)]
    rows, events = build(rows, "attack")
    plants = [e for e in events if e["event"] == "plant"]
    assert len(plants) == 1 and plants[0]["video_s"] == 10.0
    rr = [r for r in rows if r["round"] == rows[-1]["round"]]
    assert _after_plant(rr, 16.0, {"clock_s": None}) == 6


def test_kill_feed_deaths():
    from r6playbook.events import killfeed_events
    feed = ["", "", "E", "E", "E", "EA", "EA", "A", "A", "AE", "AE", "", None, ""]
    rows = [{"video_s": i * 0.5, "round": 1, "phase": "action", "clock_s": 100, "killfeed": k}
            for i, k in enumerate(feed)]
    rows[-1]["video_s"] = 20.0
    ev = killfeed_events(rows)
    # the second E at 4.5 s: within 2.5 s of the first E still showing, so it's that entry
    # (moved up), not a new one; a model miss for a frame isn't a new death either
    assert [(e["event"], e["video_s"]) for e in ev] == [("kf_enemy_down", 1.0), ("ally_down", 2.5)]
    miss = [{"video_s": i * 0.5, "round": 1, "clock_s": 100, "killfeed": k}
            for i, k in enumerate(["A", "A", "", "A", "A", "A"])]
    assert [e["event"] for e in killfeed_events(miss)] == ["ally_down"]
    # a second death later, after the first entry scrolled off
    later = miss + [{"video_s": 10.0 + i * 0.5, "round": 1, "clock_s": 90, "killfeed": "A"} for i in range(3)]
    assert [e["event"] for e in killfeed_events(later)] == ["ally_down", "ally_down"]
    # a one-frame flicker isn't a death
    rows = [{"video_s": i * 0.5, "round": 1, "clock_s": 100, "killfeed": k} for i, k in enumerate(["", "A", "", ""])]
    assert killfeed_events(rows) == []


def test_team_roster_counts_your_team():
    rows = []
    seq = ["KKKKK"] * 4 + ["KDKKK"] * 3 + ["KDKKD"] * 2 + ["KKKKK"] + ["KDKKD"] * 2   # one misread frame
    for i, t in enumerate(seq):
        rows.append({"video_s": i * 0.5, "clock_s": 150 - i, "enemies": "UUUUU", "drone_view": 0, "callout": "",
                     "health": 100, "row_upper": 2, "row_lower": 1, "death": "", "popups": "", "team_roster": t})
    rows, events = build(rows, "attack")
    downs = [e for e in events if e["event"] == "ally_down"]
    assert [e["detail"] for e in downs] == ["slot 2, 4 alive", "slot 5, 3 alive"]
    assert rows[-1]["team_alive"] == 3 and rows[0]["team_alive"] is None


def test_quick_damage_with_single_readings_counts():
    from r6playbook.events import confirm_health_drops
    rr = [{"video_s": t, "health": h, "health_stable": 100} for t, h in
          [(0.0, 100), (0.25, 100), (0.5, 63), (0.75, None), (1.0, 37), (1.25, 37)]]
    confirm_health_drops(rr)
    assert [r["health_stable"] for r in rr] == [100, 100, 63, 63, 37, 37]
    # a single low misread followed by full health again isn't damage
    rr = [{"video_s": t, "health": h, "health_stable": 100} for t, h in [(0.0, 100), (0.25, 12), (0.5, 100), (0.75, 100)]]
    confirm_health_drops(rr)
    assert [r["health_stable"] for r in rr] == [100, 100, 100, 100]


def test_the_versus_banner_caps_the_counts():
    from r6playbook.events import apply_versus
    rows = [{"video_s": i, "round": 1, "enemies_alive": 5, "team_alive": 5, "team_roster": "KKKKK", "versus": v}
            for i, v in enumerate(["", "4v3", "4v3", "", "", "4v3x", ""])]
    apply_versus(rows)
    assert [r["enemies_alive"] for r in rows] == [5, 3, 3, 3, 3, 3, 3]
    assert [r["team_alive"] for r in rows] == [5, 4, 4, 4, 4, 4, 4]


def test_enemy_who_left_is_out_but_not_a_kill():
    seq = ["KKKKK", "KKKKK", "KKKKL", "KKKKL", "KDKKL", "KDKKL"]
    rows, events = build([row(i, e) for i, e in enumerate(seq)])
    assert [(e["event"], e["video_s"]) for e in events if e["event"] in ("enemy_down", "enemy_left")] == \
        [("enemy_left", 3), ("enemy_down", 5)]
    assert rows[-1]["enemies_alive"] == 3 and rows[-1]["enemies_known"] == 4


def test_left_slot_template_matches_plug_only():
    import numpy as np
    from r6playbook.detectors import LEFT_SIZE, _left_template, classify_slot, left_score
    tpl = _left_template()
    assert tpl is not None
    # a slot drawn from the template itself (upper 75% of the slot) reads as left
    import cv2
    up = cv2.resize(tpl, (18 * 2, 20 * 2))
    slot = np.zeros((int(LEFT_SIZE[1] / 0.75) * 2, LEFT_SIZE[0] * 2, 3), np.uint8)
    slot[16:16 + up.shape[0], 12:12 + up.shape[1]] = np.clip(up, 0, 255).astype(np.uint8)[..., None]
    assert left_score(slot) > 0.9 and classify_slot(slot) == "L"
    assert left_score(np.full_like(slot, 120)) < 0.9
