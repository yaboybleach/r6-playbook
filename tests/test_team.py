import json

import pytest

from r6playbook import team

ME, DAWSON, SHADOW, RANDOM = "p-me", "p-dawson", "p-shadow", "p-random"


def rep(key, started, map_name="Bank", rounds=None, owner=ME, match_id="m1", players=(ME, DAWSON, SHADOW, RANDOM)):
    """A match report from `owner`'s side. rounds: (won, side, site, planted, first blood team, first blood name)."""
    rounds = rounds or [(True, "attack", "B Lockers", True, "us", "Me")]
    names = {ME: "Me", DAWSON: "MalFoidYearner", SHADOW: "Shadow", RANDOM: "Random"}
    ops = {ME: "Grim", DAWSON: "Thermite", SHADOW: "Maverick", RANDOM: "Ash"}
    def_ops = {ME: "Thorn", DAWSON: "Mute", SHADOW: "Ela", RANDOM: "Smoke"}
    return {"key": key, "id": match_id, "started": started, "map": map_name, "won": True,
            "rounds": [{"round": i + 1, "won": w, "side": s,
                        "team_operators": [(ops if s == "attack" else def_ops)[p] for p in players]}
                       for i, (w, s, *_rest) in enumerate(rounds)],
            "team": [{"name": names[p], "profile_id": p, "me": p == owner,
                      "operators": {str(i + 1): (ops if s == "attack" else def_ops)[p] for i, (w, s, *_r) in enumerate(rounds)}}
                     for p in players],
            "intel": {"rounds": [{"round": i + 1, "site": site, "plant": {"clock": "0:30"} if pl else None,
                                  "first_blood": {"by_team": fb, "by": who if fb == "us" else "Enemy Jager",
                                                  "target": who if fb == "them" else "Enemy Jager"}}
                                 for i, (w, s, site, pl, fb, who) in enumerate(rounds)]}}


def test_join_by_id_and_by_time():
    a = rep("Match-a", "2026-11-28T20:00:00")
    b = rep("Match-b", "2026-11-28T20:00:07", owner=DAWSON)          # Dawson's copy: same game id
    c = rep("Match-c", "2026-11-28T20:01:00", owner=SHADOW, match_id="other")   # id differs: same map, time, players
    d = rep("Match-d", "2026-11-28T22:00:00", match_id="m2")
    got = team.join([("me", a), ("dawson", b), ("shadow", c), ("me", d)])
    assert len(got) == 2 and set(got[0]["copies"]) == {"me", "dawson", "shadow"}


def test_roster_only_igl_and_backups(tmp_path):
    assert team.can_edit(None, None)
    t = team.save_team(tmp_path, {"members": [{"profile_id": ME, "name": "Me"}, {"profile_id": DAWSON, "name": "Dawson"},
                                              {"profile_id": SHADOW, "name": "Shadow", "main": False}],
                                  "igl": ME, "backups": [DAWSON, "nobody"]}, ME)
    assert t["igl"] == ME and t["backups"] == [DAWSON] and t["members"][2]["main"] is False
    assert team.save_team(tmp_path, {**t, "name": "By Dawson"}, DAWSON)["name"] == "By Dawson"
    with pytest.raises(PermissionError):
        team.save_team(tmp_path, t, SHADOW)
    assert json.loads((tmp_path / "team.json").read_text())["updated_by"] == DAWSON


def test_rounds_of_reads_roles_and_first_blood():
    m = team.join([("me", rep("Match-a", "2026-11-28T20:00:00", rounds=[
        (True, "attack", "B Lockers", True, "us", "You"), (False, "defense", "CEO", False, "them", "MalFoidYearner")]))])[0]
    rs = team.rounds_of(m, {ME, DAWSON})
    assert rs[0]["first_pid"] == ME and rs[1]["first_pid"] == DAWSON
    assert rs[0]["roles"]["hard_breach"] == 2 and rs[0]["squad"] == [DAWSON, ME] and rs[0]["planted"]


def test_view_weak_points_and_players(tmp_path):
    rounds_bank = [(False, "defense", "CEO", False, "them", "Me")] * 8 + [(True, "defense", "Lockers", False, "us", "Me")] * 2
    rounds_villa = [(True, "defense", "Aviator", False, "us", "MalFoidYearner")] * 8 + [(False, "defense", "Aviator", False, "them", "Me")] * 2
    mine = [rep("Match-a", "2026-11-28T20:00:00", "Bank", rounds_bank, match_id="m1"),
            rep("Match-b", "2026-11-28T21:00:00", "Villa", rounds_villa, match_id="m2"),
            rep("Match-c", "2026-11-28T22:00:00", "Villa", rounds_villa, match_id="m3", players=(ME, RANDOM))]
    # Dawson's snapshot in the team folder: his copy of the Bank match and his roles
    dfold = tmp_path / "Dawson"
    dfold.mkdir()
    (dfold / "snapshot.json").write_text(json.dumps({
        "app": "r6playbook", "player": "MalFoidYearner", "made": "2026-11-28T23:00:00",
        "profile": {"names": {"attack": "Hard breach", "defense": "Anti-gadget"}, "effective": {"team": "player"}},
        "replays": [rep("Match-x", "2026-11-28T20:00:05", "Bank", rounds_bank, owner=DAWSON, match_id="m1")],
        "tips": {"tips": [{"title": "Pushing without utility"}]}, "fights": []}), encoding="utf-8")
    team.save_team(tmp_path, {"members": [{"profile_id": ME, "name": "Me"}, {"profile_id": DAWSON, "name": "Dawson"}],
                              "igl": ME, "backups": [DAWSON]}, ME)
    v = team.view(tmp_path, mine)
    assert v["record"]["matches"] == 2                              # the match without Dawson isn't a squad match
    assert v["can_edit"] and v["me"]["profile_id"] == ME
    bank = next(w for w in v["weak"] if w["kind"] == "map")
    assert bank["title"] == "Bank on defense" and bank["status"] == "weak"
    p = {x["profile_id"]: x for x in v["players"]}
    assert p[ME]["igl"] and p[DAWSON]["backup"] and p[DAWSON]["has_app"] and not p[ME]["has_app"]
    assert p[DAWSON]["roles"]["defense"] == "Anti-gadget" and p[DAWSON]["first_kills"] == 8
    assert p[DAWSON]["tips"][0]["title"] == "Pushing without utility"
    assert v["patterns"]["first_blood_ours"] == {"won": 10, "n": 20}
    assert v["lineups"][0]["players"] == ["MalFoidYearner", "Me"] and v["lineups"][0]["match_won"] == 2
    assert {c["profile_id"] for c in v["candidates"]} >= {ME, DAWSON}


def test_names_survive_streamer_mode(tmp_path):
    a = rep("Match-a", "2026-11-28T20:00:00")
    b = rep("Match-b", "2026-11-28T21:00:00", match_id="m2")
    b["team"][0]["name"] = "hugeXray"                               # streamer mode: a new name each match
    v = team.view(None, [a, b], my_name="Yak")
    assert v["me"]["name"] == "Yak" and next(p for p in v["players"] if p["me"])["name"] == "Yak"
    assert team.view(None, [a, b])["me"]["profile_id"] == ME


def test_teammates_show_their_in_game_name(tmp_path):
    """Overwolf's Siege rules: a player's custom (streamer mode) name is what the app shows, even for a
    roster member; the roster's name only for someone in no match yet."""
    a = rep("Match-a", "2026-11-28T20:00:00")
    b = rep("Match-b", "2026-11-28T21:00:00", match_id="m2")
    b["team"][1]["name"] = "CustomName#12"                           # Dawson, renamed for this match
    team.save_team(tmp_path, {"members": [{"profile_id": ME, "name": "Me"}, {"profile_id": DAWSON, "name": "Dawson"},
                                          {"profile_id": "p-new", "name": "Newcomer"}], "igl": ME}, ME)
    p = {x["profile_id"]: x["name"] for x in team.view(tmp_path, [a, b])["players"]}
    assert p[DAWSON] == "CustomName#12" and p["p-new"] == "Newcomer"


def test_view_without_folder_uses_your_reports():
    v = team.view(None, [rep("Match-a", "2026-11-28T20:00:00")])
    assert not v["folder_ok"] and v["team"] is None and v["record"]["matches"] == 1 and v["can_edit"]


def test_shared_habits():
    def fights(bad):
        f = [{"side": "attack", "outcome": "died", "advancing": "True", "utility_before": ""}] * bad
        f += [{"side": "attack", "outcome": "won", "advancing": "True", "utility_before": ""}] * (10 - bad)
        f += [{"side": "attack", "outcome": "won", "advancing": "True", "utility_before": "x"}] * 9
        f += [{"side": "attack", "outcome": "died", "advancing": "True", "utility_before": "x"}]
        return [{**x, "_map": "bank", "room": "", "initiated": "player"} for x in f]
    got = team.shared_habits({ME: {"player": "Me", "fights": fights(8)}, DAWSON: {"player": "Dawson", "fights": fights(8)},
                              SHADOW: {"player": "Shadow", "fights": fights(1)}})
    h = next(x for x in got if x["id"] == "push_without_utility")
    assert [x["player"] for x in h["players"]] == ["Me", "Dawson"]


def test_roster_candidates_follow_only_known_players():
    from collections import Counter
    from r6playbook import team
    seen = Counter({"me": 30, "mate": 20, "rando": 12, "fill": 1})
    names = {"me": "Me", "mate": "Mate", "rando": "Rando-123", "fill": "Fill"}
    latest = {"rep": {"team": [{"profile_id": "me", "name": "Streamer-77"}, {"profile_id": "fill", "name": "Fill-9"}]}}
    c = team.candidates(seen, names, {"me", "mate"}, latest, {"profile_id": "me"})
    assert [x["profile_id"] for x in c] == ["me", "mate", "fill"]          # rando (12 matches, not on the team) is gone
    assert c[0]["me"] and c[1]["matches"] == 20 and c[1]["known"]
    fill = c[2]
    assert fill["name"] == "Fill-9" and fill["matches"] is None and not fill["known"]   # name from that match, no count
