"""Round intel from decoded replays (r6playbook.dissect): synthetic r6-dissect output only."""
from r6playbook import dissect, replays


def player(name, team, op, profile=None):
    return {"username": name, "teamIndex": team, "operator": {"name": op}, "profileID": profile or f"p-{name}"}


def fb(kind, who, target=None, t=100, hs=False):
    e = {"type": {"name": kind}, "username": who, "timeInSeconds": t, "time": f"{t // 60}:{t % 60:02d}", "headshot": hs}
    if target:
        e["target"] = target
    return e


def raw_round(n=0, feedback=(), won=True):
    return {"roundNumber": n, "site": "2F Attic", "recordingProfileID": "p-me",
            "teams": [{"name": "ENEMY TEAM", "won": not won, "role": "Attack",
                       "winCondition": None if won else "KilledOpponents"},
                      {"name": "YOUR TEAM", "won": won, "role": "Defense", "winCondition": "KilledOpponents" if won else None}],
            "players": [player("me", 1, "Ela", "p-me"), player("mate", 1, "Smoke"),
                        player("bad1", 0, "Ash"), player("bad2", 0, "Thermite")],
            "matchFeedback": list(feedback),
            "stats": [{"username": "me", "score": 900, "assists": 1}]}


def test_round_intel_names_your_team_and_keeps_enemies_as_operators():
    r = dissect.round_intel(raw_round(feedback=[
        fb("Kill", "bad1", "mate", t=150), fb("DBNO", "me", "bad2", t=120, hs=True), fb("Kill", "me", "bad2", t=118, hs=True),
        fb("Death", "mate", t=110), fb("Kill", "me", "bad1", t=90), fb("DefuserPlantComplete", "bad1", t=60)]))
    assert r["round"] == 1 and r["won"] is True and r["role"] == "defense" and r["win_condition"] == "eliminated the other team"
    assert r["first_blood"] == {"by": "Enemy Ash", "by_team": "them", "target": "mate", "t": 150}
    kinds = [(e["type"], e["by"], e["target"]) for e in r["events"]]
    assert ("down", "You", "Enemy Thermite") in kinds and ("kill", "You", "Enemy Ash") in kinds
    assert ("death", None, "mate") not in kinds                     # mate already died at 2:30: once a round
    assert r["me"] == {"kills": 2, "died": False, "headshots": 1, "score": 900, "assists": 1}
    assert r["plant"]["by"] == "Enemy Ash" and r["plant"]["target"] is None
    assert all("bad1" not in str(e) and "bad2" not in str(e) for e in r["events"])   # no enemy names kept


def test_match_intel_team_stats_are_your_team_only():
    raw = {"rounds": [raw_round(0), raw_round(1, won=False)],
           "stats": [{"username": "me", "kills": 3, "deaths": 1}, {"username": "mate", "kills": 1, "deaths": 2},
                     {"username": "bad1", "kills": 5, "deaths": 0}]}
    i = dissect.match_intel(raw)
    assert [r["won"] for r in i["rounds"]] == [True, False]
    assert {s["name"] for s in i["team_stats"]} == {"You", "mate"}


def test_events_are_placed_on_the_recording_by_the_round_clock():
    rows = [{"video_s": v, "phase": "action", "clock_s": c} for v, c in
            [(100, 180), (110, 170), (120, 160), (150, 130), (151, 45), (160, 36)]]   # planted at 151 s
    events = [{"t": 165}, {"t": 130}, {"t": 40}, {"t": 5}]
    assert dissect.place(events, rows) == [115.0, 150.0, 156.0, None]


def test_check_compares_kills_and_deaths_round_by_round():
    rounds = [{"round": 1, "me": {"kills": 1, "died": True}, "events": []},
              {"round": 2, "me": {"kills": 0, "died": False},
               "events": [{"type": "down", "by_me": True}, {"type": "down", "by_me": True}]}]
    fights = [{"round": "1", "kills": "1", "outcome": "traded"}, {"round": "2", "kills": "2", "outcome": "won"}]
    c = dissect.check(rounds, fights)
    assert c[0]["ok"] and not c[1]["ok"]
    assert "knocked down 2" in c[1]["note"]
    assert [x["round"] for x in dissect.check(rounds, fights, scanned=["2"])] == [2]   # round 1 not recorded


def test_import_keeps_the_round_intel(tmp_path, monkeypatch):
    from test_replays import make_match
    m = tmp_path / "MatchReplay" / "Match-2026-11-27_22-30-06-24844"
    make_match(m, [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)])
    monkeypatch.setattr(dissect, "available", lambda: True)
    monkeypatch.setattr(dissect, "decode", lambda folder, timeout=0: {"rounds": [raw_round(0)], "stats": []})
    got = replays.import_all(m.parent, game_running=False, store=tmp_path / "store", log=lambda *a: None)
    assert got[0]["intel"]["rounds"][0]["won"] is True
    assert replays.import_all(m.parent, game_running=False, store=tmp_path / "store", log=lambda *a: None) == []


def test_events_after_a_plant_are_timed_from_it():
    # the round clock was at 0:11 when the defuser went down at 220 s; the countdown restarts at 0:45
    rows = [{"video_s": v, "phase": "action", "clock_s": c, "planted": 0} for v, c in [(200, 30), (210, 20), (219, 11)]]
    rows += [{"video_s": 220.0, "phase": "action", "clock_s": "", "planted": 1}]
    events = [{"t": 25}, {"t": 12}, {"t": 42}]                   # the last one after the plant
    assert dissect.place(events, rows) == [205.0, 218.0, 223.0]
    assert dissect.place(events, rows[:3])[2] is None            # the scan didn't see the plant: not placed


def _ev(t, event, detail="", rnd=3):
    return {"video_s": t, "clock_s": None, "round": rnd, "phase": "action", "event": event, "detail": detail, "source": None}


def test_correct_events_turns_downs_into_downs_and_adds_what_the_scan_missed():
    rows = [{"video_s": v, "round": 3, "phase": "action", "clock_s": c} for v, c in [(600, 120), (630, 90), (660, 60)]]
    events = [_ev(600, "shots"), _ev(631, "popup", "Kill"), _ev(631.5, "popup", "Head Shot"), _ev(645, "popup", "Kill")]
    intel = [{"round": 3, "me": {"kills": 2, "died": True}, "events": [
        {"t": 89, "type": "down", "by_me": True, "on_me": False, "by": "You"},
        {"t": 75, "type": "kill", "by_me": True, "on_me": False, "by": "You"},
        {"t": 70, "type": "kill", "by_me": True, "on_me": False, "by": "You"},
        {"t": 62, "type": "kill", "by_me": False, "on_me": True, "by": "Enemy Ash"}]}]
    out, fixes = dissect.correct_events(events, rows, intel, log=lambda *a: None)
    got = [(e["video_s"], e["event"], e["detail"]) for e in out]
    assert (631, "popup", "Down") in got and (631.5, "popup", "Head Shot (down)") in got   # a knock-down
    assert (645, "popup", "Kill") in got                                               # matches 0:75 -> 645 s
    assert (650.0, "popup", "Kill") in got                                             # the scan missed 0:70
    assert (658.0, "death", "killed by Enemy Ash") in got                              # and the death
    assert len(fixes) == 3


def test_correct_events_drops_a_death_the_replay_does_not_have():
    rows = [{"video_s": 600, "round": 1, "phase": "action", "clock_s": 120}]
    events = [_ev(600, "shots", rnd=1), _ev(610, "death", "killed by x", rnd=1)]
    intel = [{"round": 1, "me": {"kills": 0, "died": False}, "events": []},
             {"round": 2, "me": {"kills": 1, "died": True}, "events": []}]          # round 2 wasn't recorded
    out, fixes = dissect.correct_events(events, rows, intel, log=lambda *a: None)
    assert [e["event"] for e in out] == ["shots"] and fixes == ["R1: you survived (your recording showed a death)"]
