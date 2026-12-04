"""r6playbook.gep_match: matches from Siege's game events, in the replay store's shape."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from r6playbook import gep_match as g
from r6playbook import replays

T0 = datetime(2026, 12, 4, 0, 0, 0, tzinfo=timezone.utc)


def at(s: float) -> str:
    return (T0 + timedelta(seconds=s)).isoformat().replace("+00:00", "Z")


def ros(name, team, op, local=False, role="attacker", kills=0, deaths=0, assists=0, pid=None):
    return json.dumps({"player": name, "is_anonymous": False, "suffix": "", "player_id": pid or f"id-{name}",
                       "is_local": local, "team": team, "role": role, "operator": op, "kills": kills,
                       "deaths": deaths, "score": 0, "assists": assists, "ping": 0, "health": "100"})


def info(s, feature, key, value):
    return {"t": at(s), "type": "info", "feature": feature, "category": feature, "key": key, "value": value}


def event(s, feature, key, value=None):
    return {"t": at(s), "type": "event", "feature": feature, "key": key, "value": value}


def feed(s, a, v, hs=False):
    return event(s, "match_info", "kill_feed", {"attacker": a, "victim": v, "weapon_type": "smg", "headshot": hs})


def log_lines(rec_base=None, rec_start=None):
    lines = [
        # the shell starts in the lobby: Siege repeats the last match's values (ignored)
        info(0, "game_info", "phase", "lobby"),
        info(0, "match", "score", {"blue": "3", "orange": "5"}),
        info(0, "match_info", "map_id", "OUTBACK"),
        info(0, "match_info", "game_mode", {"playlist": "RANKED_SOLO_DUO", "game_type": "ESSENTIALS", "mode_name": "BOMB"}),
        # the next match loads: its values come before match_start
        info(100, "game_info", "phase", "loading"),
        info(100, "match", "score", {"blue": "0", "orange": "0"}),
        info(110, "match_info", "game_mode", {"playlist": "QUICK MATCH", "game_type": "ESSENTIALS", "mode_name": "HOSTAGE"}),
        info(110, "match_info", "map_id", "NIGHTHAVEN_LABS"),
        info(110, "match_info", "match_id", "m-1"),
        event(110, "match_info", "match_start"),
        # round 1: defense; your kill is credited to a teammate in the feed
        event(120, "match", "roundStart"),
        info(121, "roster", "roster_0", ros("me", "Blue", "NONE", local=True, role="defender")),
        info(130, "roster", "roster_0", ros("me", "Blue", "JAGER", local=True, role="defender")),
        info(130, "roster", "roster_1", ros("mate", "Blue", "SMOKE", role="defender")),
        info(130, "roster", "roster_5", ros("foe1", "Orange", "NONE", role="attacker")),
        info(130, "roster", "roster_6", ros("foe2", "Orange", "NONE", role="attacker")),
        feed(200, "mate", "foe1", hs=True),
        event(200.4, "kill", "kill"),                       # yours, really
        feed(230, "me", "foe2"),
        event(230.2, "kill", "kill"),
        event(260, "match", "roundOutcome", "victory"),
        event(260, "match", "roundEnd"),
        info(261, "match", "score", {"blue": "1", "orange": "0"}),   # the score after roundEnd
        # round 2: attack; you die with no feed line
        event(300, "match", "roundStart"),
        info(305, "roster", "roster_0", ros("me", "Blue", "ASH", local=True, role="attacker", kills=2, deaths=1)),
        info(305, "roster", "roster_1", ros("mate", "Blue", "THERMITE", role="attacker", kills=0, deaths=0)),
        event(350, "death", "death"),
        info(380, "match", "score", {"blue": "1", "orange": "1"}),
        event(380, "match", "roundOutcome", "defeat"),
        event(380, "match", "roundEnd"),
        event(390, "match", "matchOutcome", "defeat"),
        event(395, "match_info", "match_end"),
        info(395, "game_info", "phase", "loading"),
    ]
    if rec_base:
        lines.insert(5, {"t": at(rec_start), "type": "note", "key": "recording-start",
                         "value": {"file": rec_base, "why": "loading", "epoch": int((T0.timestamp() + rec_start) * 1000)}})
    return lines


def write_log(folder, lines, name="2026-12-04_00-00-00.jsonl"):
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return p


def test_a_match_becomes_a_replay_shaped_record(tmp_path):
    base = str(tmp_path / "videos" / "R6Playbook_12-03-2026_19-01-40")
    (tmp_path / "videos").mkdir()
    # the recorder's own start time (in the sidecar) wins over the note's
    (tmp_path / "videos" / "R6Playbook_12-03-2026_19-01-40.json").write_text(
        json.dumps({"start_epoch": int((T0.timestamp() + 101) * 1000)}))
    p = write_log(tmp_path / "gep", log_lines(base, 100))
    recs = g.read_log(p)
    [m] = g.matches(recs)
    r = g.to_record(m, p, g._recordings(recs), "Y11S4")

    assert r["source"] == "gep" and r["key"].endswith("-gep") and r["id"] == "m-1"
    assert r["map"] == "Nighthaven Labs" and r["match_type"] == "Quick Match" and r["queue_known"]
    assert r["mode"] == "Hostage" and r["final"] == [1, 1] and r["won"] is False
    assert [x["side"] for x in r["rounds"]] == ["defense", "attack"]
    assert [x["won"] for x in r["rounds"]] == [True, False]
    assert r["rounds"][0]["score_after"] == [1, 0]                    # the score that came after roundEnd
    assert [x["my_operator"] for x in r["rounds"]] == ["Jäger", "Ash"]  # the last pick, not NONE
    assert r["rounds"][0]["enemy_operators"] == []                    # enemies' picks aren't known
    i1, i2 = r["intel"]["rounds"]
    assert i1["me"] == {"kills": 2, "died": False, "headshots": 1, "score": None, "assists": None}
    mine = [e for e in i1["events"] if e["by_me"]]
    assert [e["target"] for e in mine] == ["Enemy", "Enemy"]          # both enemies count, unnamed
    assert not any(e["by"] == "mate" for e in i1["events"])           # the feed's misattribution is gone
    assert mine[0]["video_s"] == pytest.approx(99.4, abs=0.01)        # on the video, from its start
    assert i2["me"]["died"] and i2["events"][0]["type"] == "death"
    assert r["video"].endswith(".mp4")
    assert [p["name"] for p in r["team"]] == ["me", "mate"]           # your team only, by name
    assert r["team"][0]["operators"] == {"1": "Jäger", "2": "Ash"}
    assert {s["name"] for s in r["intel"]["team_stats"]} == {"You", "mate"}
    assert "foe1" not in json.dumps(r) and "foe2" not in json.dumps(r)   # enemies are never stored


def test_a_lobby_or_unfinished_match_gives_nothing():
    lines = log_lines()
    assert g.matches(lines[:4]) == []                                  # the lobby's stale values
    assert g.matches([x for x in lines if x.get("key") != "match_end"]) == []


def test_import_is_idempotent_and_the_replay_file_wins(tmp_path):
    store, logs = tmp_path / "replays", tmp_path / "gep"
    write_log(logs, log_lines())
    got = g.import_logs(logs, store, log=lambda *_: None)
    assert len(got) == 1 and g.import_logs(logs, store, log=lambda *_: None) == []
    [only] = replays.stored(store)
    assert only["source"] == "gep"
    # Siege's replay file of the same match arrives: it's the one kept
    started = datetime.fromisoformat(only["started"]) + timedelta(seconds=40)
    rec = {"key": f"Match-{started.strftime('%Y-%m-%d_%H-%M-%S')}-1", "started": started.isoformat(),
           "map": "Nighthaven Labs", "rounds": [], "final": [1, 1], "won": False}
    (store / f"{rec['key']}.json").write_text(json.dumps(rec))
    assert [m["key"] for m in replays.stored(store)] == [rec["key"]]
    rec["map"] = "Bank"                                               # another match: both stay
    (store / f"{rec['key']}.json").write_text(json.dumps(rec))
    assert len(replays.stored(store)) == 2


def test_place_takes_video_times_as_they_are():
    from r6playbook.dissect import place
    assert place([{"t": None, "video_s": 12.5}, {"t": None, "video_s": 40.0}], []) == [12.5, 40.0]


def test_names():
    assert g.operator_name("JAGER") == "Jäger" and g.operator_name("NONE") is None
    assert g.map_name("KAFE") == "Kafe Dostoyevsky" and g.map_name("OUTBACK") == "Outback"


def test_a_replay_file_missing_rounds_gets_them_from_game_events(tmp_path):
    store, logs = tmp_path / "replays", tmp_path / "gep"
    write_log(logs, log_lines())
    [gep] = g.import_logs(logs, store, log=lambda *_: None)
    started = datetime.fromisoformat(gep["started"]) + timedelta(seconds=120)   # joined in progress
    rec = {"key": f"Match-{started.strftime('%Y-%m-%d_%H-%M-%S')}-1", "started": started.isoformat(),
           "map": "Nighthaven Labs", "final": [1, 1], "won": False,
           "rounds": [{"round": 2, "side": "attack", "won": False, "my_operator": "Ash"}],
           "intel": {"rounds": [{"round": 2, "role": "attack", "events": []}], "team_stats": []}}
    (store / f"{rec['key']}.json").write_text(json.dumps(rec))
    [m] = replays.stored(store)
    assert m["key"] == rec["key"] and m["filled_from"] == gep["key"]
    assert [(x["round"], x["side"]) for x in m["rounds"]] == [(1, "defense"), (2, "attack")]
    assert [x["round"] for x in m["intel"]["rounds"]] == [1, 2]
    assert m["rounds"][1]["my_operator"] == "Ash"                     # the replay file's own round stays


def test_rounds_are_numbered_by_siege_even_when_the_log_starts_late():
    lines = log_lines()
    # the catch-up burst when events are switched on during the load: number, roundStart, match_start
    i = next(k for k, x in enumerate(lines) if x.get("key") == "match_start")
    burst = [info(109.99, "match", "number", 1), event(109.995, "match", "roundStart")]
    lines = lines[:i] + burst + lines[i:]
    lines = [x for x in lines if not (x.get("key") == "roundStart" and x["t"] == at(120))]   # (the burst's one)
    [m] = g.matches(lines)
    assert [r["n"] for r in m.rounds] == [1, 2]
    # a round the log missed leaves a gap instead of shifting the rest
    lines2 = log_lines()
    j = next(k for k, x in enumerate(lines2) if x.get("key") == "roundStart" and x["t"] == at(300))
    lines2.insert(j, info(299, "match", "number", 3))
    [m2] = g.matches(lines2)
    assert [r["n"] for r in m2.rounds] == [1, 3]
    r = g.to_record(m2)
    assert [x["round"] for x in r["rounds"]] == [1, 3] and [x["round"] for x in r["intel"]["rounds"]] == [1, 3]


def test_calls_find_their_round_in_a_game_events_match(tmp_path):
    from r6playbook import playbook
    [m] = g.matches(log_lines())
    rec = g.to_record(m)
    w = playbook.round_windows(rec)
    assert [n for n, _, _ in w] == [1, 2]
    # round 1 ended at 260 s, round 2 at 380 s (the log's clock)
    assert w[0][2] == pytest.approx(T0.timestamp() + 260, abs=0.01)
    assert w[1][1] == w[0][2] and w[1][2] == pytest.approx(T0.timestamp() + 380, abs=0.01)
