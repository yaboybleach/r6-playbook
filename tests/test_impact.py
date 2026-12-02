"""Impact rating (r6playbook.impact) and where it shows (r6playbook.match_stats)."""
import pytest

from r6playbook import impact, match_stats

TEAM = [{"name": "Me", "profile_id": "p-me", "me": True, "operators": {"1": "Ash", "2": "Ash"}},
        {"name": "Ann", "profile_id": "p-ann", "me": False, "operators": {"1": "Thermite", "2": "Thermite"}},
        {"name": "Bo", "profile_id": "p-bo", "me": False, "operators": {"1": "Thatcher", "2": "Thatcher"}},
        {"name": "Cy", "profile_id": "p-cy", "me": False, "operators": {"1": "Sledge", "2": "Sledge"}},
        {"name": "Di", "profile_id": "p-di", "me": False, "operators": {"1": "Iana", "2": "Iana"}}]


def ev(t, kind, by, by_team, target=None, target_team=None, hs=False):
    return {"t": t, "type": kind, "by": by, "by_team": by_team, "target": target, "target_team": target_team,
            "headshot": hs}


def rep(key="Match-1"):
    r1 = [ev(170, "kill", "You", "us", "Enemy Ash", "them", hs=True),         # opening kill (me)
          ev(150, "kill", "Enemy Smoke", "them", "Ann", "us"),                  # Ann dies...
          ev(145, "kill", "Bo", "us", "Enemy Smoke", "them"),                   # ...traded by Bo 5 s later
          ev(140, "kill", "You", "us", "Enemy Jager", "them"),                  # my second kill: a double
          ev(100, "kill", "Enemy Mute", "them", "Cy", "us"),                    # Cy dies, not traded
          ev(60, "kill", "Bo", "us", "Enemy Mute", "them"),                     # 40 s later: no trade
          ev(55, "kill", "Enemy Doc", "them", "Bo", "us"),
          ev(50, "kill", "Enemy Doc", "them", "Di", "us"),                      # me last alive: 1v1
          ev(30, "kill", "You", "us", "Enemy Doc", "them")]                     # clutch won
    r2 = [ev(160, "kill", "Enemy Ash", "them", "You", "us"),                    # my opening death
          ev(120, "kill", "Ann", "us", "Enemy Ash", "them")]
    return {"key": key, "started": "2026-11-29T21:00:00", "map": "Bank", "match_type": "Ranked", "won": True,
            "team": TEAM, "rounds": [{"round": 1, "side": "attack", "won": True}, {"round": 2, "side": "attack", "won": False}],
            "intel": {"rounds": [
                {"round": 1, "won": True, "events": r1, "first_blood": {"by": "You", "by_team": "us", "target": "Enemy Ash"},
                 "plant": {"by": "Ann", "by_team": "us", "type": "plant"}, "defuse": None},
                {"round": 2, "won": False, "events": r2, "first_blood": {"by": "Enemy Ash", "by_team": "them", "target": "You"},
                 "plant": None, "defuse": {"by": "Someone", "by_team": None}}]}}


def lines():
    return {l["name"]: l for l in impact.match_lines(rep())}


def test_counts_from_the_kill_feed():
    L = lines()
    me, ann, bo, cy = L["Me"], L["Ann"], L["Bo"], L["Cy"]
    assert me["me"] and me["rounds"] == 2 and (me["kills"], me["deaths"]) == (3, 1)
    assert (me["opening_kills"], me["opening_deaths"]) == (1, 1)
    assert me["multi"] == 3 * 3 - 3                       # a triple in round 1 (n^2 - n)
    assert me["clutches"] == 1 and me["headshots"] == 1
    assert me["kost"] == 1 and me["survived"] == 1         # round 1: kills; round 2: nothing
    assert ann["obj"] == 1 and ann["kost"] == 2            # round 1 planted (and was traded), round 2 a kill
    assert bo["trade_kills"] == 1 and bo["kills"] == 2     # only the kill 5 s after Ann's death is a trade
    assert cy["untraded_deaths"] == 1 and ann["untraded_deaths"] == 0
    assert all(l["profile_id"].startswith("p-") for l in L.values())


def test_rating_is_one_at_the_baseline_and_rises_with_the_stats():
    L = list(lines().values())
    base = impact.baseline(L)
    avg = {"profile_id": "x", "name": "x", "me": False, "rounds": 10}
    s = impact.rate({**avg, **{k: 0 for k in ("kills", "kost", "survived", "opening_kills", "opening_deaths", "multi",
                                               "obj", "trade_kills", "untraded_deaths", "clutches")}}, base)
    assert s["rating"] < 1.0
    rated = {l["name"]: impact.rate(l, base)["rating"] for l in L}
    assert rated["Me"] > 1.0 > rated["Cy"]                  # 3 kills and a clutch vs 0 kills, died untraded
    x = impact.rate(L[0], base)
    f = L[0]["rounds"] / (L[0]["rounds"] + impact.SHRINK_ROUNDS)
    assert x["rating"] == pytest.approx(1 + sum(x["parts"].values()), abs=0.01)
    assert x["parts"]["kpr"] == pytest.approx(impact.WEIGHTS["kpr"] * (x["stats"]["kpr"] - base["kpr"]) * f, abs=1e-3)


def test_combine_adds_matches_up():
    a = lines()["Me"]
    both = impact.combine([a, a])
    assert both["rounds"] == 4 and both["kills"] == 6 and both["name"] == "Me"
    assert impact.stats(both) == impact.stats(a)


def test_match_report_and_history_carry_the_rating():
    reps = [rep("Match-1"), {**rep("Match-2"), "started": "2026-11-30T21:00:00", "map": "Oregon"},
            {**rep("Match-3"), "started": "2026-12-01T21:00:00"}]
    ctx = match_stats.impact_context(reps)
    d = match_stats.detail(reps[0], {}, ctx)
    me = next(p for p in d["team"] if p["me"])
    assert me["impact"] > 1 and set(me["impact_parts"]) == set(impact.STATS) and me["kost"] == 0.5
    h = match_stats.history(reps, "Me", "p-me", {"p-ann": "Annie"}, ctx)
    assert [x["impact"] for x in h["impact"]["series"]] == [me["impact"]] * 3
    assert h["matches"][0]["impact"] == me["impact"]
    assert h["impact"]["windows"][-1]["label"] == "all" and h["impact"]["ranked_matches"] == 3
    assert {p["name"] for p in h["impact"]["squad"]} == {"Annie"}           # roster only: Bo, Cy, Di aren't followed
    assert [m["name"] for m in h["impact"]["by_map"]] == ["Bank"]               # Oregon only once
