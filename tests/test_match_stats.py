from r6playbook import match_stats as ms

ME, MATE = "p-me", "p-mate"


def ev(by, target, kind="kill", hs=False, us=True):
    return {"type": kind, "by": by, "target": target, "by_team": "us" if us else "them",
            "target_team": "them" if us else "us", "headshot": hs, "by_me": by == "You", "on_me": target == "You"}


def rep(key="Match-a", started="2026-11-28T20:00:00", map_name="Bank", mtype="Ranked", won=True,
        rounds=None, my_name="hugeXray", board=None, intel=True):
    """rounds: [(won, side, my operator, events)]"""
    rounds = rounds or [
        (True, "attack", "Grim", [ev("You", "Enemy Jager", hs=True), ev("Enemy Ela", "Mate", us=False), ev("You", "Enemy Ela")]),
        (False, "defense", "Thorn", [ev("Enemy Ash", "You", us=False), ev("Mate", "Enemy Ash")]),
    ]
    r = {"key": key, "id": key, "started": started, "map": map_name, "match_type": mtype, "won": won,
         "final": [4, 2] if won else [2, 4],
         "rounds": [{"round": i + 1, "won": w, "side": s, "my_operator": op} for i, (w, s, op, _) in enumerate(rounds)],
         "team": [{"name": my_name, "profile_id": ME, "me": True,
                   "operators": {str(i + 1): op for i, (_w, _s, op, _e) in enumerate(rounds)}},
                  {"name": "Mate", "profile_id": MATE, "me": False,
                   "operators": {str(i + 1): "Ash" for i in range(len(rounds))}}]}
    if intel:
        irs = []
        for i, (w, s, _op, evs) in enumerate(rounds):
            kills = [e for e in evs if e["type"] == "kill"]
            fb = kills[0] if kills else None
            irs.append({"round": i + 1, "role": s, "won": w, "site": "B Lockers",
                        "first_blood": fb and {"by": fb["by"], "by_team": fb["by_team"], "target": fb["target"]},
                        "me": {"kills": sum(e["by_me"] for e in kills), "died": any(e["on_me"] for e in kills),
                               "headshots": sum(e["by_me"] and e["headshot"] for e in kills), "assists": 0},
                        "plant": {"by": "You", "by_team": "us"} if s == "attack" else None, "defuse": None,
                        "events": evs})
        r["intel"] = {"rounds": irs, "team_stats": board or []}
    return r


def test_line_from_the_feed():
    x = ms.match_line(rep())
    assert (x["kills"], x["deaths"], x["headshots"]) == (2, 1, 1)
    assert x["kd"] == 2.0 and x["hs_pct"] == 0.5 and x["source"] == "feed"
    assert x["opening"] == {"won": 1, "lost": 1} and x["plants"] == 1
    assert x["sides"] == {"attack": [1, 1], "defense": [0, 1]}
    assert [o["name"] for o in x["operators"]] == ["Grim", "Thorn"]


def test_scoreboard_wins_over_the_feed():
    board = [{"name": "You", "me": True, "kills": 3, "deaths": 2, "assists": 4, "headshots": 3},
             {"name": "Mate", "me": False, "kills": 1, "deaths": 1, "assists": 0, "headshots": 0}]
    x = ms.match_line(rep(board=board))
    assert (x["kills"], x["deaths"], x["assists"], x["source"]) == (3, 2, 4, "scoreboard")
    t = {p["profile_id"]: p for p in ms.teammates(rep(board=board))}
    assert t[MATE]["kills"] == 1 and t[MATE]["source"] == "scoreboard"


def test_no_intel_is_graceful():
    r = rep(intel=False)
    x = ms.match_line(r)
    assert not x["intel"] and x["kd"] is None and x["sides"]["attack"] == [1, 1]
    d = ms.detail(r)
    assert d["rounds"][0]["kills"] is None and d["rounds"][0]["events"] == []
    assert d["team"][0]["kills"] is None and d["team"][0]["operators"] == ["Grim", "Thorn"]
    assert ms.detail(None) is None


def test_rounds_and_teammates_by_profile_id():
    d = ms.detail(rep(my_name="streamerName123"), names={ME: "RealYungBleach"})
    r1, r2 = d["rounds"]
    assert r1["side"] == "attack" and r1["kills"] == 2 and r1["headshots"] == 1 and r1["first_blood"]["mine"]
    assert r2["died"] and r2["first_blood"]["on_me"] and len(r2["events"]) == 2
    me, mate = d["team"]
    assert me["me"] and me["name"] == "RealYungBleach" and me["match_name"] == "streamerName123"
    assert (me["kills"], me["deaths"]) == (2, 1)
    assert mate["profile_id"] == MATE and (mate["kills"], mate["deaths"]) == (1, 1)


def test_trends_windows_and_groups():
    reps = [rep(f"Match-{i:02d}", f"2026-11-{1 + i:02d}T20:00:00", map_name="Bank" if i % 2 else "Villa",
                mtype="Ranked" if i < 15 else "Unranked", won=i % 3 != 0) for i in range(25)]
    reps.append(rep("Match-x", "2026-11-28T20:00:00", map_name="Oregon", intel=False))   # once: not grouped
    t = ms.trends(reps)
    assert [w["label"] for w in t["windows"]] == ["last 10", "last 20", "all"]
    a = t["windows"][-1]
    assert a["matches"] == 26 and a["with_stats"] == 25 and a["kills"] == 50 and a["kd"] == 2.0
    assert a["opening_rate"] == 0.5 and a["hs_pct"] == 0.5
    assert {m["name"] for m in t["by_map"]} == {"Bank", "Villa"}
    assert {m["name"]: m["matches"] for m in t["by_mode"]} == {"Ranked": 16, "Unranked": 10}
    ops = {o["name"]: o for o in t["by_operator"]}
    assert ops["Grim"]["rounds"] == 26 and ops["Grim"]["kills"] == 50 and ops["Grim"]["opening_won"] == 25
    assert ops["Thorn"]["round_rate"] == 0.0 and ops["Thorn"]["deaths"] == 25
    assert len(t["series"]) == 26 and t["series"][-1]["kd"] is None


def test_short_history_has_only_all():
    h = ms.history([rep()], "Yak")
    assert [w["label"] for w in h["trends"]["windows"]] == ["all"]
    assert h["me"] == "Yak" and h["matches"][0]["key"] == "Match-a" and h["missing_intel"] == 0
