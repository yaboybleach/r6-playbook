"""Season Y11S4: Ranked splits into Solo/Duo and Flex, Bank gets a new map id. The app names a
queue or map it doesn't know yet, and splits the history by queue and season."""
import json

import pytest

from r6playbook import replays, scrims
from r6playbook.rounds import break_kind


def test_queues_from_type_playlist_and_season():
    q = replays.queue_of
    assert q(2, 245225348570, season="Y11S3") == ("Ranked", True)
    assert q(7, 416350367764, season="Y11S4") == ("Unranked", True) and q(1, 414625537378) == ("Quick Match", True)
    assert q(2, 245225348570, season="Y11S4") == ("Ranked Flex", True)             # Flex kept the old ids
    assert q(22, 459529061869, season="Y11S4") == ("Ranked Solo/Duo", True)
    assert q(22, None) == ("Ranked Solo/Duo", True)
    assert q(2, 999, season="Y11S4") == ("Ranked (new queue)", False)
    assert q(12, 555, season="Y11S4") == ("New queue (type 12)", False)
    assert q(2, None) == ("Ranked", True)                                          # older files: no playlist id
    assert q(2, 999, {"p999": "Ranked Flex"}, "Y11S4") == ("Ranked Flex", True)
    learned = {"p245225348570": "Ranked Flex"}                      # named on a new-season match...
    assert q(2, 245225348570, learned, "Y11S3") == ("Ranked", True)  # ...doesn't relabel the old season's
    assert replays.season_of("Y11S4_Alpha01") == "Y11S4" and replays.season_of(None) is None


def test_ranked_queues_count_as_ranked_everywhere():
    for qn in ("Ranked", "Ranked Solo/Duo", "Ranked Flex", "Ranked (new queue)"):
        assert replays.is_ranked(qn) and not scrims.default(qn) and break_kind(3, qn) == "ban"
    assert not scrims.default("New queue (type 12)") and break_kind(3, "New queue (type 12)") == "ban"
    assert scrims.default("Unranked") and break_kind(3, "Quick Match") == "select" and break_kind(8, "Ranked Flex") == "overtime"


def test_a_new_type_still_ends_matches_by_its_rounds():
    d = replays.decided
    assert d({"matchtype": "12", "roundspermatch": "6", "teamscore0": "4", "teamscore1": "2"}) is True
    assert d({"matchtype": "12", "roundspermatch": "6", "teamscore0": "4", "teamscore1": "3"}) is False
    assert d({"matchtype": "13", "roundspermatch": "4", "teamscore0": "3", "teamscore1": "2"}) is True
    assert d({"matchtype": "12", "teamscore0": "4", "teamscore1": "2"}) is None                  # no rounds: unknown
    assert d({"matchtype": "3", "roundspermatch": "6", "teamscore0": "4", "teamscore1": "0"}) is None   # custom


def test_learned_queue_names_apply_to_stored_matches(tmp_path):
    m = {"key": "Match-2026-12-01_20-00-00-1", "started": "2026-12-01T20:00:00", "match_type": "Ranked (new queue)",
         "queue_known": False, "queue_key": "p999", "version": "Y11S4_Alpha01", "map": None, "map_id": 123}
    (tmp_path / f"{m['key']}.json").write_text(json.dumps(m), encoding="utf-8")
    replays.learn_queue("p999", "Ranked Solo/Duo", tmp_path)
    replays.learn_map(123, "Bank", tmp_path)
    got = replays.stored(tmp_path)[0]
    assert (got["match_type"], got["queue_known"], got["season"], got["map"]) == ("Ranked Solo/Duo", True, "Y11S4", "Bank")
    with pytest.raises(ValueError):
        replays.learn_queue("../x", "Ranked", tmp_path)
    with pytest.raises(ValueError):
        replays.learn_queue("p1", "  ", tmp_path)


def _rep(key, mtype, season, queue_key=None, known=True, map_=("Bank", 1)):
    return {"key": key, "id": key, "started": key[6:16] + "T20:00:00", "match_type": mtype, "queue_known": known,
            "queue_key": queue_key, "season": season, "version": season + "_Alpha01", "map": map_[0], "map_id": map_[1],
            "won": True, "final": [4, 2], "rounds": [{"round": 1, "won": True, "side": "attack", "my_operator": "Ash", "score_before": [0, 0], "score_after": [1, 0], "team_operators": ["Ash"], "enemy_operators": ["Mute"]}],
            "team": [{"name": "Me", "profile_id": "p1", "me": True, "operators": {"1": "Ash"}}], "intel": {"rounds": []},
            "files": {}}


def test_service_names_new_queues_and_maps_and_splits_history(tmp_path):
    from r6playbook.app.service import Service
    store = tmp_path / "replays"
    store.mkdir()
    reps = [_rep("Match-2026-11-28_20-00-00-1", "Ranked", "Y11S3"),
            _rep("Match-2026-12-01_20-00-00-1", "Ranked (new queue)", "Y11S4", "p999", False, (None, 777)),
            _rep("Match-2026-12-01_21-00-00-1", "Ranked (new queue)", "Y11S4", "p888", False)]
    for r in reps:
        (store / f"{r['key']}.json").write_text(json.dumps(r), encoding="utf-8")
    s = Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db", replay_store=store,
                playbook_dir=tmp_path, profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    d = s.replay_detail("Match-2026-12-01_20-00-00-1")
    assert d["unknown"]["queue"]["key"] == "p999" and d["unknown"]["map"]["id"] == 777
    assert "Ranked Solo/Duo" in d["unknown"]["queue"]["choices"] and "Bank" in d["unknown"]["map"]["choices"]
    s.name_queue({"key": "p999", "name": "Ranked Solo/Duo"})
    s.name_queue({"key": "p888", "name": "Ranked Flex"})
    s.name_map({"id": 777, "name": "Bank"})
    assert s.replay_detail("Match-2026-12-01_20-00-00-1")["unknown"] is None
    with pytest.raises(ValueError):
        s.name_map({"id": 777, "name": "Atlantis"})
    h = s.match_history()
    assert h["queues"] == ["Ranked", "Ranked Flex", "Ranked Solo/Duo"] and h["seasons"] == ["Y11S4", "Y11S3"]
    assert len(s.match_history(queue="Ranked Solo/Duo")["matches"]) == 1
    assert [m["key"] for m in s.match_history(season="Y11S4")["matches"]] == ["Match-2026-12-01_21-00-00-1", "Match-2026-12-01_20-00-00-1"]
    rows = {m["id"]: m for m in s.matches()}
    assert rows["rMatch-2026-12-01_20-00-00-1"]["result"]["match_type"] == "Ranked Solo/Duo"
    assert rows["rMatch-2026-12-01_20-00-00-1"]["result"]["season"] == "Y11S4" and not rows["rMatch-2026-12-01_20-00-00-1"]["scrim"]
