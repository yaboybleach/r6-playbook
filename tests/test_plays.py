"""Plays: a fight with its lead-up and follow-up, scored in stages by registered rules."""
from r6playbook import plays
from r6playbook.events import build
from r6playbook.fights import find_fights
from r6playbook.plays import RULES, Play, build_plays, rule, score_play, stage_of
from tests.test_fights import attack_round, row


def fight(**kw):
    f = {"round": 1, "fight": 1, "side": "attack", "outcome": "won", "room": "1F Kitchen", "moved_in": True,
         "clock": 120, "initiated": "player", "kills": 1, "drone_rooms_before": "1F Kitchen", "spots_before": 0,
         "last_drone_ago_s": 5.0, "drones_left": 1, "utility_before": "", "secondary_left": 0,
         "unique_left": 0, "start_s": 100.0, "end_s": 103.0}
    f.update(kw)
    return f


def test_a_play_is_scored_stage_by_stage():
    res = score_play(Play(fight=fight(), after={"window_s": 10, "drone_s": 4.0, "spots": 0, "summary": "droned 1F Bar (4 s)"}))
    assert res["stages"] == {"intel_before": 2, "utility": 0, "fight": 1, "intel_after": 1}   # won: +0 (stricter)
    assert [c[0] for c in res["checks"]] == ["intel_before", "utility", "fight", "fight", "fight", "intel_after"]
    assert "intel_after +1: droned 1F Bar (4 s) in the 10 s after" in res["reasons"]
    assert res["score"] == 4


def test_no_intel_after_costs_a_point_but_not_for_the_dead():
    none = score_play(Play(fight=fight(), after={"window_s": 10, "summary": ""}))
    assert none["stages"]["intel_after"] == -1                                 # alive, gathered nothing
    dead = score_play(Play(fight=fight(outcome="died", kills=0),
                           after={"window_s": 10, "drone_s": 5.0, "spots": 2, "summary": "x"}))
    assert "intel_after +0: n/a: died in the fight" in dead["reasons"]
    d = score_play(Play(fight=fight(side="defense"), after={"window_s": 10, "spots": 2, "summary": "x"}))
    assert "intel_after" not in d["stages"] and d["stages"]["intel_before"] == 2    # defense: cameras on the fight room


def test_plays_from_footage_rows():
    rows, events = build(attack_round())
    fights = find_fights(rows, events)
    pl = build_plays(rows, events, fights)
    assert len(pl) == 1 and pl[0]["play"] == 1 and pl[0]["fight"] == 1
    p = pl[0]
    assert p["start_s"] == p["fight_start_s"] - 15
    assert p["score_intel_before"] == 2 and p["score_intel_after"] == 0       # traded: died in it
    assert fights[0]["score"] == p["score"]                                    # fights carry the score too
    assert "shots" in p["timeline"]


def test_follow_up_window_stops_at_the_next_fight():
    base = dict(enemies="UUUUU", popups="", death="", row_upper=2, row_lower=1, health=100, ammo_2=12)
    rows = [row(t * 0.5, 180 - int(t * 0.5), "1F Bar", **{**base, "ammo_1": 30}) for t in range(20)]
    rows += [row(10 + t * 0.5, 175, "1F Bar", **{**base, "ammo_1": 25}) for t in range(8)]    # shots at 10 s
    rows += [row(14 + t * 0.5, 172, "1F Bar", drone=1, **{**base, "ammo_1": 25}) for t in range(8)]  # drone 14-17.5
    rows += [row(18 + t * 0.5, 170, "1F Bar", **{**base, "ammo_1": 20}) for t in range(10)]   # shots at 18 s
    rows, events = build(rows)
    fights = find_fights(rows, events)
    assert len(fights) == 2
    pl = build_plays(rows, events, fights)
    assert pl[0]["end_s"] == fights[1]["start_s"]           # cut where the next play's fight starts
    assert pl[1]["start_s"] == fights[0]["end_s"]           # and the next lead-up starts after this fight
    assert "droned 1F Bar (4 s)" in pl[0]["intel_after"]    # re-droned between the two fights


def test_pushing_while_hurt_costs_more_the_lower_the_health():
    def health(**kw):
        res = score_play(Play(fight=fight(**kw)))
        return next((pts, why) for _, c, pts, why in res["checks"] if c == "health")
    assert health(health_before=100, advancing=True) == (0, "pushed into 1F Kitchen at 100 health (healthy)")
    assert health(health_before=60, advancing=True)[0] == -1
    assert health(health_before=40, advancing=True) == (-2, "pushed into 1F Kitchen at 40 health")
    assert health(health_before=10, advancing=None)[0] == -3          # no motion read: room change + shot first
    # not offensive: holding, standing still in the room, reacting to the enemy
    assert health(health_before=10, moved_in=False) == (0, "n/a: holding a position")
    assert health(health_before=10, advancing=False) == (0, "n/a: standing still when the fight started")
    assert health(health_before=10, initiated="enemy") == (0, "n/a: reacting: the enemy shot first")
    assert health(health_before=None)[1] == "n/a: health not read before the fight"
    assert health(health_before=10, clock=12)[0] == 0                 # attack, 12 s left: had to push
    assert health(health_before=10, clock=12, side="defense")[0] == -3
    # defense: stepping out of the bomb site into the next room before 1:30 is a safe roam
    site = dict(side="defense", site="2F Trophy Room|2F Statuary Room", came_from="2F Statuary Room",
                room="2F Hallway", health_before=40, advancing=True)
    assert health(clock=120, **site) == (0, "n/a: early roam from site (2F Statuary Room) into 2F Hallway at 2:00")
    assert health(clock=90, **site)[0] == 0
    assert health(clock=89, **site)[0] == -2                            # 1:29: retakes start
    assert health(clock=120, **{**site, "came_from": "2F Gallery"})[0] == -2    # not from the site
    assert health(clock=120, **{**site, "side": "attack"})[0] == -2


def test_round_sites_from_the_objective_bar():
    from r6playbook.callouts import round_sites
    rows = [{"video_s": 0.0, "round": 1}, {"video_s": 10.0, "round": 1, "objective": "2F Trophy Roon|2F Statuary Room"},
            {"video_s": 11.0, "round": 1, "objective": "2F Trophy Room|2F Statuary Roorn"},
            {"video_s": 12.0, "round": 1, "objective": "B Art Storage|VW BOld Office"},   # vote changed
            {"video_s": 13.0, "round": 1, "objective": "m& B Art Storage|B Old Office"},
            {"video_s": 40.0, "round": 2}]
    assert round_sites(rows, "villa") == {2: ("B Art Storage", "B Old Office")}
    assert round_sites(rows[:3] + rows[-1:], "villa") == {2: ("2F Trophy Room", "2F Statuary Room")}
    assert round_sites([{"video_s": 1.0, "round": 1, "objective": "Fuel Pumps|"}], "outback") == {}


def test_a_new_rule_is_one_function():
    n = len(RULES)

    @rule("fight")
    def headshots(p):
        hs = p.fight.get("headshots") or 0
        return ("headshots", hs, f"{hs} headshot(s)") if hs else None
    try:
        res = score_play(Play(fight=fight(headshots=2)))
        assert ("fight", "headshots", 2, "2 headshot(s)") in res["checks"]
        assert stage_of("info") == "intel_before" and stage_of("intel_after") == "intel_after"
    finally:
        del RULES[n:]
    assert len(plays.RULES) == n


def refrag(**kw):
    res = score_play(Play(fight=fight(**kw)))
    return next(((pts, why) for _, c, pts, why in res["checks"] if c == "refrag"), None)


def test_after_a_kill_expect_a_refrag():
    assert refrag() is None                                                    # no kill before it
    # clip 3/4: pushed on after the kill and swung the next fight
    pts, why = refrag(after_kill_s=3.0, kill_room="B Old Office", room="B Pantry Stairs", moved_after_kill=True,
                      initiated="player", outcome="died")
    assert pts == -2 and why.startswith("pushed on 3 s after a kill")
    # clip 1: back to the same angle, and the enemy shot first
    pts, why = refrag(after_kill_s=10.0, kill_room="2F Main Stairs", room="2F Main Stairs", moved_after_kill=False,
                      initiated="enemy", outcome="died")
    assert pts == -2 and why.startswith("re-peeked 2F Main Stairs")
    # held still and the re-frag came to you
    assert refrag(after_kill_s=4.0, kill_room="1F Bar", room="1F Bar", moved_after_kill=False,
                  initiated="enemy", outcome="won")[0] == 1
    # clip 8: a new angle after the kill
    pts, why = refrag(after_kill_s=6.0, kill_room="2F Hallway", room="2F Billiards Room", moved_after_kill=True,
                      initiated="player", outcome="won")
    assert pts == 1 and why.startswith("changed angle")


def test_a_teammates_lion_scan_is_info():
    # pushed on the scan (within 8 s): team intel, as good as droning the room
    res = score_play(Play(fight=fight(drone_rooms_before="", lion_scans="-6.0s")))
    assert any(c == "info" and p == 2 and "pushed on a teammate's Lion scan" in why for _, c, p, why in res["checks"])
    # an older scan is still some info
    res = score_play(Play(fight=fight(drone_rooms_before="", lion_scans="-12.0s")))
    assert any(c == "info" and p == 1 and "Lion scan" in why for _, c, p, why in res["checks"])


def test_enemy_lion_scan_on_defense():
    def lion(**kw):
        res = score_play(Play(fight=fight(side="defense", **kw)))
        return [(p, why) for _, c, p, why in res["checks"] if c == "lion"]
    assert lion(lion_scans="-1.0s", moved_in=True, outcome="died")[0][0] == -1
    assert lion(lion_scans="+1.0s", moved_in=False, outcome="won")[0][0] == 1
    assert lion(lion_scans="-10.0s", moved_in=True, outcome="died") == []         # long over
    assert lion(lion_scans="", moved_in=True, outcome="died") == []


def test_pushing_on_inside_the_fight():
    pts, why = refrag(post_kill_s=1.5, post_kill_moved=True, post_kill_hurt=True, outcome="traded", kills=1)
    assert pts == -2 and "died 2 s later" in why
    # clip 8: moved to a safer angle, next kill clean
    pts, why = refrag(post_kill_s=8.0, post_kill_moved=True, post_kill_hurt=False, outcome="won", kills=2)
    assert pts == 1 and why.startswith("rotated after your kill")
    assert refrag(post_kill_s=1.5, post_kill_moved=False, outcome="traded", kills=1) is None


def checks_of(**kw):
    return {c: (p, why) for _, c, p, why in score_play(Play(fight=fight(**kw)))["checks"]}


def test_low_hp_entry_with_the_numbers():
    c = checks_of(moved_in=True, health_before=20, team_alive=5, enemies_alive=2)
    assert c["numbers"] == (-2, "took the entry on 20 HP while up 5v2: let a healthy teammate go first")
    assert "numbers" not in checks_of(moved_in=True, health_before=20, team_alive=2, enemies_alive=3)
    assert "numbers" not in checks_of(moved_in=True, health_before=90, team_alive=5, enemies_alive=2)
    assert "numbers" not in checks_of(moved_in=False, health_before=20, team_alive=5, enemies_alive=2)


def test_cameras_are_info_on_defense():
    d = dict(side="defense", moved_in=False, room="2F South Hallway")
    assert checks_of(**d, drone_rooms_before="2F South Hallway")["info"][0] == 2
    assert checks_of(**d, drone_rooms_before="1F Courtyard")["info"][0] == 1


def test_reload_discipline():
    assert checks_of(initiated="player", ammo_before=31, mag_size=31, reloaded_before=True)["reload"][0] == 1
    assert checks_of(initiated="player", ammo_before=5, mag_size=31, reloaded_before=False)["reload"] == \
        (-1, "started the fight with 5 of 31 rounds")
    assert "reload" not in checks_of(initiated="enemy", ammo_before=5, mag_size=31)


def test_no_drone_isnt_judged_when_the_round_start_isnt_in_the_footage():
    c = checks_of(drone_rooms_before="", last_drone_ago_s=None, round_from_start=False, seen_before_s=6.0)
    assert c["info"] == (0, "n/a: the footage starts 6 s before the fight (droning before it can't be seen)")
    # clip 4: the whole 15 s before the fight is in the clip, and no drone in it
    c = checks_of(drone_rooms_before="", last_drone_ago_s=None, round_from_start=False, seen_before_s=17.0)
    assert c["info"] == (-3, "entered 1F Kitchen with no info (no drone in the footage before it)")
    assert checks_of(drone_rooms_before="", last_drone_ago_s=None, round_from_start=True)["info"][0] == -3


def test_defense_fight_with_no_camera_check_costs_a_point():
    res = score_play(Play(fight=fight(side="defense", drone_rooms_before=""), after={}))
    assert "info -1: no camera check in the 15 s before" in res["reasons"]
