from r6playbook.operators import loadout
from r6playbook.score import round_totals, score_fight


def fight(**kw):
    f = {"side": "attack", "outcome": "died", "room": "1F Kitchen", "moved_in": True, "clock": 120,
         "initiated": "enemy", "kills": 0, "drone_rooms_before": "", "spots_before": 0,
         "last_drone_ago_s": 40.0, "drones_left": 1, "utility_before": "", "secondary_left": 2,
         "unique_left": 3}
    f.update(kw)
    return f


def test_blind_push_without_utility_scores_low():
    r = score_fight(fight(), loadout("Thermite", "Stun Grenade"))
    assert r["score"] == -2 - 1 - 1 - 1
    assert "no info (last drone 40 s earlier)" in r["reasons"]
    assert "Stun Grenade available, not used" in r["reasons"]


def test_prepared_push_scores_high_even_when_lost():
    r = score_fight(fight(drone_rooms_before="1F Kitchen", spots_before=1, initiated="player",
                          utility_before="secondary_gadget_used(2->1)"),
                    loadout("Thermite", "Stun Grenade"))
    assert r["score"] == 2 + 2 + 1 - 1      # good decisions outweigh the loss
    assert "utility +2: used Stun Grenade first" in r["reasons"]


def test_no_penalty_for_tools_the_player_did_not_have():
    # Thermite's unique is a breach charge and Smoke counts... here: no secondary left at all
    r = score_fight(fight(secondary_left=0), loadout("Thermite", "Stun Grenade"))
    assert "utility +0: n/a" in r["reasons"]
    # a Claymore isn't pre-fight utility
    r = score_fight(fight(), loadout("Ace", "Claymore"))
    assert "utility +0: n/a" in r["reasons"]
    # no loadout given: unknown, not a miss
    assert "utility +0: n/a: no loadout given" in score_fight(fight())["reasons"]
    # no drones left and none used this round
    r = score_fight(fight(drones_left=0, last_drone_ago_s=None), loadout("Ash", "Breach Charge"))
    assert "info +0: n/a: no drones left" in r["reasons"]


def test_context_exceptions():
    assert "n/a: holding" in score_fight(fight(moved_in=False))["reasons"]
    # holding: no utility penalty either (shot at spawn in the first second, say)
    r = score_fight(fight(moved_in=False), loadout("Maverick", "Frag Grenade"))
    assert "utility +0: n/a: holding" in r["reasons"]
    # but utility thrown while holding still counts
    r = score_fight(fight(moved_in=False, utility_before="secondary_gadget_used(2->1)"),
                    loadout("Maverick", "Frag Grenade"))
    assert "utility +2" in r["reasons"]
    assert "info +0: n/a: 12 s left" in score_fight(fight(clock=12))["reasons"]
    d = score_fight(fight(side="defense"))       # defense: info only from teammates' callouts, no utility
    assert "info +0: no camera check or teammate callout" in d["reasons"] and "utility" not in d["reasons"] and d["score"] == -2
    assert score_fight(fight(outcome="no contact"))["score"] is None


def test_cleared_cameras_count_as_some_info():
    r = score_fight(fight(cleared_before=1))
    assert "info +1: some info: cleared 1 camera(s)/drone(s)" in r["reasons"]


def test_round_totals():
    fs = [{"round": 1, "score": None}, {"round": 2, "score": -2}, {"round": 2, "score": 3},
          {"round": 2, "score": None}]
    t = round_totals(fs, [(1, "defense"), (2, "attack")])
    assert t[0]["total"] is None and t[0]["fights"] == 1
    assert (t[1]["total"], t[1]["scored"], t[1]["fights"]) == (1, 2, 3)


def test_drone_destroyed_in_the_fight_room_is_full_info():
    r = score_fight(fight(drone_lost_before="1F Kitchen"))
    assert "info +2: drone destroyed in 1F Kitchen" in r["reasons"]
    r = score_fight(fight(drone_lost_before="2F Office"))
    assert "info +1: some info: drone destroyed (2F Office)" in r["reasons"]


def _ev(t, event, detail="", rnd=1, clock=150):
    return {"video_s": t, "clock_s": clock, "round": rnd, "phase": "action", "event": event, "detail": detail}


def test_wasted_grenades():
    from r6playbook.score import score_utility
    lo = {1: loadout("Maverick", "Frag Grenade")}
    events = [_ev(10, "secondary_gadget_used", "2->1", clock=148),        # nothing after: wasted
              _ev(40, "secondary_gadget_used", "1->0", clock=118), _ev(43, "popup", "Gadget Destroyed")]
    items = score_utility(events, [], {1: "attack"}, lo)
    assert [u["score"] for u in items] == [-1, 0]
    assert "Frag Grenade at 2:28 wasted" in items[0]["reasons"]
    # thrown right before a fight: judged in the fight, not here
    fights = [{"round": 1, "start_s": 15, "fight": 1}]
    assert score_utility(events[:1], fights, {1: "attack"}, lo)[0]["score"] == 0
    # thrown 8 s before the fight: worn off by then, too early to count
    late = score_utility(events[:1], [{"round": 1, "start_s": 18, "fight": 1}], {1: "attack"}, lo)[0]
    assert late["score"] == -1 and "fight #1 came 8 s later: too early to help it" in late["reasons"]
    # never judged: defense, no loadout, or a smoke
    assert score_utility(events, [], {1: "defense"}, lo) == []
    assert score_utility(events, [], {1: "attack"}, None) == []
    assert score_utility(events, [], {1: "attack"}, {1: loadout("Glaz", "Smoke Grenade")}) == []


def test_prep_intel_from_the_roster():
    from r6playbook.score import score_roster
    rows = [{"round": 1, "phase": "prep", "video_s": 0, "enemies_stable": "UUUUU"},
            {"round": 1, "phase": "action", "video_s": 1, "enemies_stable": "KUUUK"},
            {"round": 1, "phase": "action", "video_s": 2, "enemies_stable": "KKKKK"},   # later: ignored
            {"round": 2, "phase": "action", "video_s": 9, "enemies_stable": None},      # roster hidden
            {"round": 2, "phase": "action", "video_s": 10, "enemies_stable": "KKKKD"},
            {"round": 3, "phase": "action", "video_s": 20, "enemies_stable": "UUUUU"}]
    items = score_roster(rows, {1: "attack", 2: "attack", 3: "attack"})
    assert [(i["round"], i["score"]) for i in items] == [(1, -1), (2, 5), (3, -5)]
    assert score_roster(rows, {1: "defense", 2: "defense", 3: "defense"}) == []


def test_defense_intel_and_setup():
    from r6playbook.score import score_defense
    events = [_ev(1, "secondary_gadget_used", "3->2", clock=25) | {"phase": "prep"},
              _ev(2, "secondary_gadget_used", "2->1", clock=168),                  # in the 15 s buffer
              _ev(3, "secondary_gadget_used", "1->0", clock=150),                  # too late for setup
              _ev(4, "unique_gadget_used", "4->3", clock=140),
              _ev(10, "enemy_known", "slot 4", clock=132),
              _ev(20, "enemy_known", "slot 4", clock=120),                          # same slot again
              _ev(30, "enemy_known", "slot 1", clock=None)]                         # round over screen
    items = score_defense([], events, {1: "defense"}, {1: loadout("Mira", "Nitro Cell")})
    assert [(i["item"], i["score"]) for i in items] == [("setup", 1), ("setup", 1), ("unique", 1), ("intel", 1)]
    assert items[0]["reasons"] == "Nitro Cell placed in prep (3->2 left)"
    assert "Black Mirror used at 2:20" in items[2]["reasons"]
    assert score_defense([], events, {1: "attack"}) == []


def test_unused_secondaries_on_defense():
    from r6playbook.score import score_defense
    rows = [{"round": 1, "phase": "action", "video_s": t, "clock_s": 150 - t, "secondary_stable": 2}
            for t in range(10)]
    end = score_defense(rows, [], {1: "defense"})
    assert [(i["item"], i["score"]) for i in end] == [("unused", -4)]          # 2 left x -2
    died = score_defense(rows, [_ev(5, "death", "killed by x", clock=145)], {1: "defense"})
    assert [(i["item"], i["score"]) for i in died] == [("unused", -8)]         # 2 left x -4
    assert "died with them" in died[0]["reasons"]
    for r in rows:
        r["secondary_stable"] = 0
    assert score_defense(rows, [], {1: "defense"}) == []


def test_engagement_is_the_heaviest_check():
    clean = score_fight(fight(outcome="won", kills=2, clean_kills=2, initiated="player", moved_in=False))
    assert "engagement +6: 2 clean kill(s)" in clean["reasons"]
    dead = score_fight(fight(died_unanswered=True))
    assert "engagement -3: died without returning fire" in dead["reasons"]
    assert "engagement" not in score_fight(fight(died_unanswered=False))["reasons"]
    assert "unclear if fire was returned" in score_fight(fight(died_unanswered=None))["reasons"]
    assert "engagement -3" in score_fight(fight(side="defense", died_unanswered=True))["reasons"]


def test_prep_intel_needs_the_start_of_the_action_phase():
    from r6playbook.score import score_roster
    rows = [{"round": 1, "phase": "action", "video_s": 0, "clock_s": 142, "enemies_stable": "DUKKK"}]
    assert score_roster(rows, {1: "attack"}) == []     # clip starts at 2:22


def test_info_gadget_counts_like_a_spot():
    r = score_fight(fight(unique_used_info_window=1), loadout("Dokkaebi", "Smoke Grenade"))
    assert "info +1: some info: used Jegeo Payload" in r["reasons"]
    # not an info gadget: no credit
    r = score_fight(fight(unique_used_info_window=1), loadout("Thermite", "Stun Grenade"))
    assert "info -2" in r["reasons"]
    # without a loadout we can't tell
    assert "info -2" in score_fight(fight(unique_used_info_window=1))["reasons"]


def _hold_rows(seconds, motion="still", clock0=170, **kw):
    rows = []
    for i in range(int(seconds * 2)):
        t = i * 0.5
        rows.append({"round": 1, "phase": "action", "video_s": t, "clock_s": clock0 - int(t),
                     "motion": motion, "drone_view": 0, "room_stable": "2F Office", **kw})
    return rows


def test_holding_too_long_costs_a_point_per_5_s_after_30_s():
    from r6playbook.score import score_holds
    assert score_holds(_hold_rows(34), []) == []                       # 33.5 s: free
    items = score_holds(_hold_rows(47), [])                            # 46.5 s: 3 ticks
    assert [i["score"] for i in items] == [-3]
    assert "held 2F Office for 46 s" in items[0]["reasons"] or "held 2F Office for 47 s" in items[0]["reasons"]
    # turning in place is still holding
    assert [i["score"] for i in score_holds(_hold_rows(41, "turning"), [])] == [-2]   # 40.5 s


def test_hold_resets_on_activity():
    from r6playbook.score import score_holds
    rows = _hold_rows(60)
    for r in rows:              # moving for 2 s in the middle: two holds of ~29 s, both free
        if 29 <= r["video_s"] < 31:
            r["motion"] = "moving"
    assert score_holds(rows, []) == []
    # a frag at 25 s splits the hold too
    ev = [{"video_s": 25.0, "event": "secondary_gadget_used", "detail": "2->1"}]
    assert score_holds(_hold_rows(50), ev) == []
    # a kill at 25 s
    ev = [{"video_s": 25.0, "event": "popup", "detail": "Kill"}]
    assert score_holds(_hold_rows(50), ev) == []


def test_no_hold_penalty_after_the_plant_or_when_unseen():
    from r6playbook.score import score_holds
    planted = _hold_rows(60)
    for r in planted:
        if r["video_s"] >= 20:
            r["clock_s"] = None          # defuser planted: the clock is replaced
    assert score_holds(planted, []) == []
    smoke = _hold_rows(60)
    for r in smoke:
        if 20 <= r["video_s"] < 26:
            r["motion"] = "unclear"      # 6 s we can't see: the hold ends
    assert score_holds(smoke, []) == []


def test_report_builds():
    from r6playbook.report import build_report
    fights = [{"fight": 1, "round": 1, "side": "attack", "start_s": 60.0, "clock": 150, "room": "1F Kitchen",
               "outcome": "won", "kills": 1, "clean_kills": 1, "moved_in": False, "score": 5,
               "reasons": "engagement +3: 1 clean kill(s); initiative +1: shot first; outcome +1: won (1 kill(s))"}]
    items = [{"round": 1, "video_s": 50.0, "clock": 160, "item": "utility", "gadget": "Frag Grenade",
              "score": -1, "reasons": "Frag Grenade at 2:40 wasted"}]
    rows = [{"round": 1, "phase": "prep" if t < 30 else "action", "video_s": float(t),
             "clock_s": 45 - t if t < 30 else 210 - t, "drone_view": int(t < 20)} for t in range(0, 120)]
    page = build_report(fights, items, [{"round": 1, "side": "attack", "total": 4}], rows, [], map_name="kanal")
    assert "<svg" in page and "Kanal" in page and "Fight #1" in page and "+4" in page
    assert "Frag Grenade at 2:40 wasted" in page
    # every event carries its recording time, for the app's jump (15 s before it)
    assert 'data-t="60.00"' in page and 'data-t="50.00"' in page and "r6playbookSeek" in page


def test_operator_rules():
    from r6playbook.operators import loadout
    from r6playbook.score import operator_rule, score_operator_rules

    def rows(rnd, n_left, side, end_clock=60):
        out = [{"round": rnd, "phase": "prep", "video_s": 0.0, "clock_s": 40, "clock_est": 40, "unique_stable": 3}]
        for k, c in enumerate(range(180, end_clock - 1, -30)):
            out.append({"round": rnd, "phase": "action", "video_s": 50.0 + 30 * k, "clock_s": c, "clock_est": c,
                        "unique_stable": n_left})
        return out
    ev = lambda rnd, clock, phase="action": {"round": rnd, "event": "unique_gadget_used", "clock_s": clock,
                                              "phase": phase, "video_s": 100.0, "detail": "2->1"}
    assert operator_rule(loadout("sledge")) is None                       # hammer: no counter
    assert operator_rule(loadout("thermite"))["kind"] == "use_by"
    # Thermite: used by 1:30 +1; alive at 1:30 without using it -2; died at 2:30 without: no judgement
    lo = {1: loadout("thermite"), 2: loadout("thermite"), 3: loadout("thermite")}
    got = score_operator_rules(rows(1, 1, "attack") + rows(2, 2, "attack") + rows(3, 2, "attack"),
                               [ev(1, 140), {"round": 3, "event": "death", "clock_s": 150, "video_s": 60.0}],
                               {1: "attack", 2: "attack", 3: "attack"}, lo)
    assert [(i["round"], i["score"]) for i in got] == [(1, 1), (2, -2)]
    assert got[1]["item"] == "operator" and "not used by 1:30" in got[1]["reasons"]
    # Mute: placed in prep +1; nothing in setup time -2
    lo = {1: loadout("mute"), 2: loadout("mute")}
    got = score_operator_rules(rows(1, 0, "defense") + rows(2, 4, "defense"), [ev(1, 30, "prep"), ev(2, 100)],
                               {1: "defense", 2: "defense"}, lo)
    assert [(i["round"], i["score"]) for i in got] == [(1, 1), (2, -2)]
    # Kapkan alive at the end with traps left: -1 on top
    got = score_operator_rules(rows(1, 2, "defense"), [ev(1, 30, "prep")], {1: "defense"}, {1: loadout("kapkan")})
    assert sorted(i["score"] for i in got) == [-1, 1]
    # no counter read in the round: nothing
    assert score_operator_rules([{**r, "unique_stable": None} for r in rows(1, 1, "attack")], [], {1: "attack"},
                                {1: loadout("thermite")}) == []
