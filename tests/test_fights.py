from r6playbook.events import build
from r6playbook.fights import find_fights


def row(t, clock, room="", drone=0, **kw):
    base = {"video_s": t, "clock_s": clock, "enemies": "UUUUU", "drone_view": drone,
            "callout": room, "row_upper": 2, "row_lower": 1, "health": 100, "ammo_1": 30, "ammo_2": 12}
    base.update(kw)
    return base


def attack_round():
    """Prep on a drone, then the action phase: drone the room, flash, push in, trade."""
    rows = [row(t * 0.5, 45 - int(t * 0.5), "1F Kitchen", drone=1) for t in range(6)]          # prep 0-2.5 s
    t0 = 50.0
    rows += [row(t0 + t * 0.5, 180 - int(t * 0.5), "EXT Kennels") for t in range(20)]          # 50-59.5 s
    rows += [row(60 + t * 0.5, 175 - int(t * 0.5), "1F Kitchen", drone=1) for t in range(8)]   # drone 60-63.5
    rows += [row(64 + t * 0.5, 171 - int(t * 0.5), "1F Kitchen Entrance",
                 row_upper=(2 if t < 4 else 1)) for t in range(8)]                             # flash at 66 s
    fight = [  # 68 s: walk into Kitchen, shoot first, take damage, get a kill, then die
        dict(callout="1F Kitchen", ammo_1=30), dict(callout="1F Kitchen", ammo_1=24),
        dict(callout="1F Kitchen", ammo_1=20, popups="Kill"), dict(callout="1F Kitchen", ammo_1=20, health=60),
        dict(callout="1F Kitchen", ammo_1=18, health=60), dict(callout="1F Kitchen", ammo_1=18, health=60),
    ]
    rows += [row(68 + i * 0.5, 167 - int(i * 0.5), row_upper=1, **f) for i, f in enumerate(fight)]
    rows += [row(71 + i * 0.5, 164, death="enemyguy", health=None, ammo_1=None, ammo_2=None,
                 drone_view=0, row_upper=None, row_lower=None) for i in range(4)]
    for r in rows:
        r.setdefault("death", "")
        r.setdefault("popups", "")
    return rows


def test_attack_fight_with_info_and_utility():
    rows, events = build(attack_round())
    fights = find_fights(rows, events)
    assert len(fights) == 1
    f = fights[0]
    assert (f["round"], f["side"], f["room"]) == (1, "attack", "1F Kitchen")
    assert f["initiated"] == "player" and f["moved_in"]
    assert f["health_before"] == 100 and f["advancing"] is None      # no motion column here
    assert f["outcome"] == "traded" and f["kills"] == 1 and f["damage_taken"] == 40
    assert f["drone_rooms_before"] == "1F Kitchen" and f["drone_s_before"] > 2
    assert "secondary_gadget_used(2->1)" in f["utility_before"]
    assert f["killed_by"] == "enemyguy"


def test_prep_shots_are_not_fights():
    rows = [row(t * 0.5, 40 - int(t * 0.5), "1F Kitchen", ammo_1=30 - 2 * (t // 2)) for t in range(10)]
    for r in rows:
        r.update(death="", popups="")
    rows, events = build(rows, "defense")
    assert any(e["event"] == "shots" for e in events)
    assert find_fights(rows, events) == []
    assert {e["ignored_as"] for e in events if e["event"] == "shots"} == {"site prep"}


def test_prep_defense_shots_with_a_drone_destroyed_popup_are_kept():
    rows = [row(t * 0.5, 40 - int(t * 0.5), "1F Kitchen",
                ammo_1=30 if t < 2 else 28, popups="Drone Destroyed" if t == 0 else "")
            for t in range(10)]
    rows, events = build(rows, "defense")
    fights = find_fights(rows, events)
    assert len(fights) == 1
    assert fights[0]["outcome"] == "destroyed drone"


def test_small_action_ammo_drops_are_destruction_unless_combat_is_nearby():
    rows = [row(t * 0.5, 170 - int(t * 0.5), "2F Office",
                ammo_1=30 if t < 2 else 27, popups="") for t in range(20)]
    rows, events = build(rows, "attack")
    assert find_fights(rows, events) == []
    assert [e["ignored_as"] for e in events if e["event"] == "shots"] == ["destruction"]


def test_small_action_ammo_drops_are_kept_near_damage_kill_or_assist():
    for evidence in ("damage", "Kill", "Assist"):
        rows = [row(t * 0.5, 170 - int(t * 0.5), "2F Office",
                    ammo_1=30 if t < 2 else 27,
                    health=100 if evidence != "damage" or t < 7 else 80,
                    popups=evidence if evidence != "damage" and t == 7 else "")
                for t in range(20)]
        rows, events = build(rows, "attack")
        fights = find_fights(rows, events)
        assert len(fights) == 1, evidence
        assert not next(e for e in events if e["event"] == "shots").get("ignored_as"), evidence


def test_small_action_ammo_drop_cutoff_is_three_rounds():
    for drop, expected in ((3, 0), (4, 1)):
        rows = [row(t * 0.5, 170 - int(t * 0.5), "2F Office",
                    ammo_1=30 if t < 2 else 30 - drop, popups="")
                for t in range(20)]
        rows, events = build(rows, "attack")
        assert len(find_fights(rows, events)) == expected


def test_signals_far_apart_are_separate_fights():
    ammo = [30] * 4 + [26, 26] + [26] * 30 + [21, 21]          # shots at ~2 s and ~18 s
    rows = [row(t * 0.5, 170 - int(t * 0.5), "2F Office", ammo_1=a, death="", popups="")
            for t, a in enumerate(ammo)]
    rows, events = build(rows, "attack")
    assert len(find_fights(rows, events)) == 2


def test_drone_location_is_not_the_players_room():
    rows, events = build(attack_round())
    f = find_fights(rows, events)[0]
    assert f["room"] == "1F Kitchen"            # from on-foot callouts
    on_drone = [r for r in rows if r["drone_view"]]
    assert all(r["room"] is None for r in on_drone)


def test_health_is_not_compared_across_rounds():
    # round 1 ends overhealed at 135; round 2 starts at 100: that's not damage
    rows = [row(t * 0.5, 170 - int(t * 0.5), "2F Office", health=135, ammo_1=8) for t in range(6)]
    rows += [row(10 + t * 0.5, None, health=None, ammo_1=None, ammo_2=None) for t in range(20)]
    rows += [row(20 + t * 0.5, 45 - int(t * 0.5), "EXT Spawn", drone=1, health=None, ammo_1=None)
             for t in range(6)]
    rows += [row(70 + t * 0.5, 180 - int(t * 0.5), "EXT Spawn", health=100, ammo_1=31) for t in range(10)]
    for r in rows:
        r.update(death="", popups="")
    rows, events = build(rows, "attack")
    assert not [e for e in events if e["event"] in ("damage", "reload") and e["round"] == 2]
    assert find_fights(rows, events) == []


def test_destroyed_camera_is_info_not_a_fight():
    # camera shot at ~5 s (ammo unreadable while aiming), then a push and a fight at ~15 s
    rows = [row(t * 0.5, 170 - int(t * 0.5), "EXT Construction Site" if t < 26 else "1F Lobby",
                ammo_1=None if t < 20 else (30 if t < 30 else 25),
                popups=("Camera Destroyed" if 10 <= t < 20 else ""), death="") for t in range(40)]
    rows, events = build(rows, "attack")
    fights = find_fights(rows, events)
    assert len(fights) == 1
    assert fights[0]["cleared_before"] == 1 and fights[0]["outcome"] == "no contact"


def test_droning_splits_a_fight():
    # a stray 4-round drop at 1 s, a quick drone at 3 s, the real fight at 7 s (< FIGHT_GAP apart)
    ammo = [30, 30, 26, 26, 26, 26] + [None] * 2 + [26] * 6 + [16, 16, 16]
    hp = [100] * 14 + [74, 74, 74]
    rows = []
    for t, (a, h) in enumerate(zip(ammo, hp)):
        drone = 1 if t in (6, 7) else 0
        rows.append(row(t * 0.5, 100 - int(t * 0.5), "2F Blue Stairs" if (drone or t >= 9) else "2F Upper Bridge",
                        drone=drone, ammo_1=a, health=None if drone else h, death="", popups=""))
    rows, events = build(rows, "attack")
    fights = find_fights(rows, events)
    assert len(fights) == 2
    real = fights[1]
    assert real["drone_rooms_before"] == "2F Blue Stairs" and real["room"] == "2F Blue Stairs"


def test_drone_destroyed_while_watched_is_info_for_the_next_fight():
    rows = [row(t * 0.5, 170 - int(t * 0.5), "2F Office", drone=1 if t < 6 else 0,
                drone_lost=1 if t == 5 else 0, ammo_1=30 if t < 20 else 25, death="", popups="")
            for t in range(24)]
    rows, events = build(rows, "attack")
    assert [e["detail"] for e in events if e["event"] == "drone_lost"] == ["2F Office"]
    f = find_fights(rows, events)[0]
    assert f["drone_lost_before"] == "2F Office"


def _fight_rows(ammo, health, popups=None, death_at=None):
    rows = []
    for t, (a, h) in enumerate(zip(ammo, health)):
        dead = death_at is not None and t >= death_at
        rows.append(row(t * 0.5, 150 - int(t * 0.5), "2F Office", ammo_1=None if dead else a,
                        health=None if dead else h, death="enemyguy" if dead else "",
                        popups=(popups or {}).get(t, "")))
    return rows


def test_clean_kill_and_traded_kill():
    # shoot at 1 s, Kill pop-up at 2 s, no damage: clean
    rows = _fight_rows([30, 30, 25, 25, 20, 20] + [20] * 10, [100] * 16, {t: "Kill" for t in range(4, 8)})
    f = find_fights(*build(rows, "attack"))[0]
    assert (f["kills"], f["clean_kills"], f["died_unanswered"]) == (1, 1, False)
    # same, but hit 1.5 s after the kill: not clean
    rows = _fight_rows([30, 30, 25, 25, 20, 20] + [20] * 10, [100] * 7 + [60] * 9, {t: "Kill" for t in range(4, 8)})
    assert find_fights(*build(rows, "attack"))[0]["clean_kills"] == 0


def test_death_without_returning_fire():
    # damage at 1 s, dead at 2 s, never fired
    rows = _fight_rows([30] * 12, [100, 100, 60, 60, 60, 60] + [None] * 6, death_at=4)
    f = find_fights(*build(rows, "attack"))[0]
    assert f["outcome"] == "died" and f["died_unanswered"] is True
    # fired back at 1.5 s: answered
    rows = _fight_rows([30, 30, 30, 25, 25, 25] + [25] * 6, [100, 100, 60, 60, 60, 60] + [None] * 6, death_at=5)
    assert find_fights(*build(rows, "attack"))[0]["died_unanswered"] is False


def test_drone_time_uses_real_sample_spacing():
    from r6playbook.fights import _duration
    rows = [{"video_s": t} for t in (0, 0.5, 1.0, 1.25, 1.5, 1.75, 2.0)]
    assert _duration(rows[:2], rows) == 1.0          # two 2-fps samples
    assert _duration(rows[3:5], rows) == 0.5         # two 4-fps samples


def test_flickering_kill_popup_is_one_kill():
    # OCR reads "Kill" on some frames and misses it on others: one kill, not three
    pops = {4: "Kill", 5: "", 6: "Kill", 7: "", 8: "Kill|Head Shot", 9: "Kill"}
    rows = _fight_rows([30, 30, 25, 25, 20, 20] + [20] * 10, [100] * 16, pops)
    f = find_fights(*build(rows, "attack"))[0]
    assert (f["kills"], f["headshots"]) == (1, 1)


def test_stacked_kill_popups_count_each_kill():
    # one Kill entry, then a second stacks on top (read flickers between 1 and 2 lines)
    pops = {4: "Kill", 5: "Kill", 6: "Kill|Kill", 7: "Kill", 8: "Kill|Kill", 9: "Kill|Kill"}
    rows = _fight_rows([30, 30, 25, 25, 20, 20] + [15] * 10, [100] * 16, pops)
    assert find_fights(*build(rows, "attack"))[0]["kills"] == 2


def test_teammate_kill_during_my_popup_is_not_mine():
    pops = {t: "Kill" for t in range(4, 12)}
    rows = _fight_rows([30, 30, 25, 25, 20, 20] + [15] * 10, [100] * 16, pops)
    for r in rows:   # a second enemy dies on the roster while my pop-up is up
        r["enemies"] = "UUUUU" if r["video_s"] < 2 else ("DUUUU" if r["video_s"] < 3.5 else "DDUUU")
    assert find_fights(*build(rows, "attack"))[0]["kills"] == 1


def test_after_plant():
    from r6playbook.fights import _after_plant
    act = [{"video_s": t, "phase": "action", "clock_s": c, "clock_est": c} for t, c in ((100, 40), (101, 39))]
    hidden = {"video_s": 128, "phase": "action", "clock_s": None, "clock_est": None}
    assert _after_plant(act + [hidden], 128, hidden) == 27          # the clock never comes back
    back = {"video_s": 140, "phase": "action", "clock_s": 20, "clock_est": 20}
    assert _after_plant(act + [hidden, back], 128, hidden) is None   # it came back: not a plant
    assert _after_plant(act, 101, act[1]) is None                    # clock on screen
