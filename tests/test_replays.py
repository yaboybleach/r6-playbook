"""Siege's match replays (r6playbook.replays) and how the app uses them: synthetic .rec headers only."""
import json
import os
import struct
import time
from pathlib import Path

import pytest

from r6playbook import dissect, replays


@pytest.fixture(autouse=True)
def _no_decoder(monkeypatch):
    """Synthetic headers only: the real decoder (r6playbook/bin) isn't run on them."""
    monkeypatch.setattr(dissect, "available", lambda: False)


def kv(k, v):
    k, v = k.encode(), str(v).encode()
    return struct.pack("<Q", len(k)) + k + struct.pack("<Q", len(v)) + v


def player(pid, name, team, op):
    return b"".join(kv(k, v) for k, v in (("playerid", pid), ("profileid", f"p-{pid}"), ("playername", name),
                                          ("team", team), ("heroname", "1"), ("rolename", op)))


def rec(path, n, before, after, ours="1", world=441825219764, mtype=2, when="2026-11-27-22-31-56"):
    """One round file: our team is `ours`; scores are (ours, theirs)."""
    theirs = "0" if ours == "1" else "1"
    s = {ours: before[0], theirs: before[1]}
    e = {ours: after[0], theirs: after[1]}
    enemies = b"".join(player(f"e{i}", f"enemy{i}", theirs, op) for i, op in enumerate(("THATCHER", "ASH", "SLEDGE", "THERMITE", "GRIM")))
    mine = b"".join(player(f"m{i}", f"mate{i}", ours, op) for i, op in enumerate(("ELA", "SMOKE", "MUTE", "BANDIT", "JAGER")))
    fields = b"".join(kv(k, v) for k, v in (
        ("version", "Y11S3_Alpha04"), ("datetime", when), ("matchtype", mtype), ("worldid", world),
        ("recordingprofileid", "p-m0"), ("gamemodeid", 327933806), ("roundnumber", n - 1),
        (f"teamname{ours}", "YOUR TEAM"), (f"startingteamscore{ours}", s[ours]),
        (f"teamname{theirs}", "ENEMY TEAM"), (f"startingteamscore{theirs}", s[theirs]), ("id", "abc")))
    tail = kv("teamscore0", e["0"]) + kv("teamscore1", e["1"])
    path.write_bytes(b"dissect\x00" + b"\x00" * 24 + enemies + fields + mine + tail + b"\xff" * 64)


def make_match(folder, scores, **kw):
    folder.mkdir(parents=True)
    for i in range(1, len(scores)):
        rec(folder / f"{folder.name}-R{i:02d}.rec", i, scores[i - 1], scores[i], **kw)


def test_a_match_folder_becomes_round_results(tmp_path):
    m = tmp_path / "MatchReplay" / "Match-2026-11-27_22-30-06-24844"
    make_match(m, [(0, 0), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1)], ours="0")   # "YOUR TEAM" is team 0 here
    got = replays.read_match(m)
    assert got["map"] == "Outback" and got["match_type"] == "Ranked" and got["started"] == "2026-11-27T22:31:56"
    assert [r["won"] for r in got["rounds"]] == [False, True, True, True, True]
    assert got["final"] == [4, 1] and got["won"] is True
    assert got["rounds"][0]["side"] == "defense" and got["rounds"][0]["my_operator"] == "Ela"
    names = [p["name"] for p in got["team"]]
    assert names[0] == "mate0" and got["team"][0]["me"] and not any(n.startswith("enemy") for n in names)
    assert "enemy0" not in json.dumps(got)                      # enemies: operators only, never names


def test_import_keeps_finished_matches_in_the_apps_own_store(tmp_path):
    src, store = tmp_path / "MatchReplay", tmp_path / "store"
    make_match(src / "Match-2026-11-27_22-30-06-1", [(0, 0), (1, 0)])
    make_match(src / "Match-2026-11-23_14-45-00-1", [(0, 0), (1, 0)], mtype=3)   # custom game: not kept
    before = {f: f.stat().st_mtime for f in src.rglob("*.rec")}
    assert [m["key"] for m in replays.import_all(src, game_running=True, store=store)] == []   # just played
    old = time.time() - replays.IDLE_S - 5
    for f in src.rglob("*.rec"):
        os.utime(f, (old, old))
    assert [m["key"] for m in replays.import_all(src, game_running=True, store=store)] == ["Match-2026-11-27_22-30-06-1"]
    assert replays.import_all(src, game_running=False, store=store) == []        # unchanged: not read again
    assert {f: f.stat().st_mtime for f in src.rglob("*.rec")} == {f: old for f in before}   # the game's files untouched
    import shutil
    shutil.rmtree(src)                                                           # the game deleted it (12-match limit)
    assert [m["key"] for m in replays.stored(store)] == ["Match-2026-11-27_22-30-06-1"]


def test_unknown_map_ids_are_learned_from_a_scan(tmp_path):
    m = tmp_path / "Match-2026-11-27_20-03-00-1"
    make_match(m, [(0, 0), (1, 0)], world=999000000001)
    store = tmp_path / "store"
    assert replays.read_match(m)["map"] is None
    replays.learn_map(999000000001, "House", store)
    assert replays.read_match(m, replays.learned_maps(store))["map"] == "House"


def test_decided_follows_ranked_and_unranked_rules():
    def d(a, b, mtype=2):
        return replays.decided({"matchtype": mtype, "teamscore0": a, "teamscore1": b})
    assert d(4, 1) and d(2, 4) and d(4, 0, mtype=7)
    assert not d(3, 3) and not d(4, 3) and not d(3, 1)          # 4-3: overtime goes on to 5
    assert d(5, 4) and d(3, 5)                                   # overtime: first to 5
    assert d(3, 2, mtype=1) and d(1, 3, mtype=1) and not d(2, 2, mtype=1)   # Quick Match: first to 3
    assert d(4, 1, mtype=3) is None                              # custom games: rules not known here
    assert replays.decided({"matchtype": 2}) is None


def test_replay_watch_ends_a_match_on_its_deciding_round(tmp_path):
    from r6playbook.capture.matchwatch import ReplayWatch
    root = tmp_path / "MatchReplay"
    old = root / "Match-2026-11-27_22-30-06-1"
    make_match(old, [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)])     # last night: decided
    past = time.time() - 3600
    for f in old.glob("*.rec"):
        os.utime(f, (past, past))
    os.utime(old, (past, past))
    w = ReplayWatch(root)
    start = time.time() - 600
    assert not w.decided_since(start)                            # an earlier match doesn't count
    cur = root / "Match-2026-11-28_04-24-32-2"
    make_match(cur, [(0, 0), (0, 1), (1, 1), (2, 1), (3, 1)])      # 3-1: not yet
    assert not w.decided_since(start, now_epoch=time.time() + 5)
    rec(cur / f"{cur.name}-R05.rec", 5, (3, 1), (4, 1))
    assert not w.decided_since(start)                            # just written: let it settle
    assert w.decided_since(start, now_epoch=time.time() + 5)
    assert not ReplayWatch(None).decided_since(start)


def test_tracker_finish_ends_now_and_ignores_the_last_screens():
    from r6playbook.capture.matchwatch import MatchTracker
    m = MatchTracker(end_gap=240)
    for t in (0, 1, 2):
        m.update(t, True)
    m.update(100, True)
    assert m.finish(105, quiet_s=90) == [("end", 0, 100)] and not m.in_match
    ev = []
    for t in range(106, 190):
        ev += m.update(t, True)                                  # result screens with the HUD up
    assert ev == [] and not m.in_match
    for t in (200, 201, 202):
        ev += m.update(t, True)
    assert ev == [("start", 200)]                                # the next match starts as usual
    assert m.finish(300) == [("end", 200, 202)] and m.finish(301) == []
