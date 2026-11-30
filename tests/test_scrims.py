"""Scrims (r6playbook.scrims): the default, tags, per-opponent records; and the service's views."""
import json

from r6playbook import scrims


def rep(key, mode, won=True, map_="Bank", day="2026-11-28"):
    return {"key": key, "match_type": mode, "won": won, "final": [4, 2] if won else [2, 4], "map": map_,
            "started": f"{day}T20:00:00", "rounds": [{"won": True, "side": "attack"}] * 4 + [{"won": False, "side": "defense"}] * 2}


def test_default_is_everything_but_ranked():
    assert scrims.default("Unranked") and scrims.default("Quick Match") and scrims.default("Custom")
    assert not scrims.default("Ranked") and not scrims.default(None)          # unknown mode: not a scrim


def test_tags_override_the_default_and_go_back(tmp_path):
    f = tmp_path / "scrims.json"
    assert scrims.tag("Match-1", "Ranked", scrims.load(f)) == {"key": "Match-1", "on": False, "auto": True,
                                                              "opponent": "", "note": ""}
    scrims.set_tag("Match-1", {"scrim": True, "opponent": "  Team   Nova ", "note": "practised B retakes"}, f)
    t = scrims.tag("Match-1", "Ranked", scrims.load(f))
    assert t["on"] and not t["auto"] and t["opponent"] == "Team Nova" and t["note"] == "practised B retakes"
    scrims.set_tag("Match-2", {"scrim": False}, f)
    assert not scrims.tag("Match-2", "Unranked", scrims.load(f))["on"]
    scrims.set_tag("Match-2", {"scrim": None}, f)                                # back to the default
    assert "Match-2" not in scrims.load(f) and scrims.tag("Match-2", "Unranked", scrims.load(f))["on"]
    assert len(scrims.set_tag("Match-3", {"opponent": "x" * 99}, f)["opponent"]) == scrims.MAX_NAME
    try:
        scrims.set_tag("", {"scrim": True}, f)
        raise AssertionError("an empty key must be refused")
    except ValueError:
        pass


def test_opponents_and_keys(tmp_path):
    f = tmp_path / "scrims.json"
    reps = [rep("M1", "Ranked"), rep("M2", "Unranked", day="2026-11-27"), rep("M3", "Custom", won=False, map_="Oregon"),
            rep("M4", "Quick Match", day="2026-11-29")]
    scrims.set_tag("M2", {"opponent": "Nova"}, f)
    scrims.set_tag("M3", {"opponent": "Nova"}, f)
    store = scrims.load(f)
    assert scrims.keys_on(reps, store) == {"M2", "M3", "M4"}
    ops = scrims.opponents(reps, store, {"M2": 1.2, "M3": 0.8})
    assert [g["opponent"] for g in ops] == ["Nova", scrims.NO_OPPONENT]
    nova = ops[0]
    assert (nova["played"], nova["won"], nova["lost"], nova["rounds_won"], nova["rounds"]) == (2, 1, 1, 8, 12)
    assert nova["impact"] == 1.0 and {m["map"] for m in nova["maps"]} == {"Bank", "Oregon"}


def test_service_keeps_scrims_out_of_history(tmp_path):
    from r6playbook.app.service import Service
    store = tmp_path / "replays"
    store.mkdir()
    for k, mode in (("Match-2026-11-28_20-00-00-1", "Ranked"), ("Match-2026-11-28_21-00-00-1", "Unranked")):
        r = {**rep(k, mode), "id": k, "team": [{"name": "Me", "profile_id": "p1", "me": True, "operators": {"1": "Ash"}}],
             "intel": {"rounds": []}, "files": {}}
        (store / f"{k}.json").write_text(json.dumps(r), encoding="utf-8")
    s = Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db", replay_store=store,
                playbook_dir=tmp_path, profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    assert s.match_history()["total"] == 2 and len(s.match_history()["matches"]) == 1
    assert len(s.match_history("scrims")["matches"]) == 1 and len(s.match_history("all")["matches"]) == 2
    s.scrim_set({"key": "Match-2026-11-28_21-00-00-1", "scrim": False})
    assert len(s.match_history()["matches"]) == 2 and s.scrims_view()["opponents"] == []
    rows = {m["id"]: m for m in s.matches()}
    assert rows["rMatch-2026-11-28_21-00-00-1"]["scrim"] is False
