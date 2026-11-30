import json

import pytest

from r6playbook import team, teamplay

IGL = {"profile_id": "p-me", "name": "Yak"}
BACKUP = {"profile_id": "p-dawson", "name": "MalFoidYearner"}
MEMBER = {"profile_id": "p-shadow", "name": "Shadow-865"}


@pytest.fixture
def folder(tmp_path):
    team.save_team(tmp_path, {"members": [{"profile_id": x["profile_id"], "name": x["name"]} for x in (IGL, BACKUP, MEMBER)],
                              "igl": IGL["profile_id"], "backups": [BACKUP["profile_id"]]}, IGL["profile_id"])
    return tmp_path


def T(folder):
    return team.load_team(folder)


def test_only_igl_and_backup_publish(folder):
    p = teamplay.publish(folder, T(folder), IGL, {"id": "p-abc", "name": "Garage Hold", "side": "defense", "map": "Bank"})
    assert p["id"].startswith("t-") and p["from"] == "p-abc" and p["by"] == "Yak"
    assert (folder / "player-p-me" / "team_plays.json").exists()
    with pytest.raises(PermissionError):
        teamplay.publish(folder, T(folder), MEMBER, {"name": "Rush"})
    # a member's own file is ignored even if written by hand
    (folder / "player-p-shadow").mkdir()
    (folder / "player-p-shadow" / "team_plays.json").write_text(json.dumps(
        {"by_pid": MEMBER["profile_id"], "plays": [{"id": "t-fake", "name": "Fake", "updated": "2099"}]}))
    assert [x["name"] for x in teamplay.plays(folder, T(folder))] == ["Garage Hold"]


def test_newest_edit_wins_and_remove(folder):
    p = teamplay.publish(folder, T(folder), IGL, {"name": "Garage Hold", "side": "defense"})
    teamplay.publish(folder, T(folder), BACKUP, {**p, "summary": "Dawson's version"})
    got = teamplay.plays(folder, T(folder))
    assert len(got) == 1 and got[0]["summary"] == "Dawson's version" and got[0]["by"] == "MalFoidYearner"
    assert got[0]["created"] == p["created"]
    assert teamplay.unpublish(folder, T(folder), IGL, p["id"])
    assert teamplay.plays(folder, T(folder)) == []
    assert teamplay.names(folder, T(folder)) == {p["id"]: "Garage Hold"}
    with pytest.raises(teamplay.TeamPlayError):
        teamplay.publish(folder, T(folder), IGL, {"id": "t-nope", "name": "X"})


def test_comments_and_suggestions(folder):
    p = teamplay.publish(folder, T(folder), IGL, {"name": "Garage Hold", "side": "defense", "steps": ["a"]})
    teamplay.comment(folder, T(folder), MEMBER, p["id"], "love this one")
    s = teamplay.comment(folder, T(folder), MEMBER, p["id"], "Mute on the wall instead",
                         {"name": "Garage Hold", "side": "defense", "steps": ["a", "Mute on the garage wall"]})
    with pytest.raises(teamplay.TeamPlayError):
        teamplay.comment(folder, T(folder), MEMBER, p["id"], "   ")
    with pytest.raises(teamplay.TeamPlayError):
        teamplay.comment(folder, T(folder), MEMBER, "t-nope", "hi")
    th = teamplay.thread(folder, T(folder), p["id"])
    assert [c["text"] for c in th] == ["love this one", "Mute on the wall instead"]
    assert th[0]["status"] is None and th[1]["status"] == "pending"
    assert teamplay.counts(folder, T(folder))[p["id"]] == {"comments": 2, "pending": 1}
    with pytest.raises(PermissionError):
        teamplay.decide(folder, T(folder), MEMBER, s["id"], "accepted")
    d = teamplay.decide(folder, T(folder), BACKUP, s["id"], "accepted")
    assert d["status"] == "accepted" and d["decided_by"] == "MalFoidYearner"
    assert teamplay.plays(folder, T(folder))[0]["steps"] == ["a", "Mute on the garage wall"]
    assert teamplay.thread(folder, T(folder), p["id"])[1]["status"] == "accepted"
    assert teamplay.thread(folder, T(folder), p["id"])[1]["before"]["steps"] == ["a"]       # the play as it was
    # a comment someone put in another player's file doesn't count
    f = folder / "player-p-shadow" / "comments.json"
    data = json.loads(f.read_text())
    data["comments"].append({"id": "k-x", "play_id": p["id"], "text": "forged", "by": "Yak", "by_pid": IGL["profile_id"], "t": "2099"})
    f.write_text(json.dumps(data))
    assert "forged" not in [c["text"] for c in teamplay.thread(folder, T(folder))]


def test_no_roster_no_team_plays(tmp_path):
    assert teamplay.plays(tmp_path, None) == []
    with pytest.raises(PermissionError):
        teamplay.publish(tmp_path, None, IGL, {"name": "X"})


def test_service_team_playbook(tmp_path):
    from datetime import datetime
    from r6playbook import playbook as pb
    from r6playbook.app.service import Service
    reps = tmp_path / "replays"
    reps.mkdir()
    t0 = datetime.fromisoformat("2026-11-28T20:00:00").timestamp()
    rep = {"key": "Match-2026-11-28_20-00-00-1", "id": "m1", "started": "2026-11-28T20:00:00", "map": "Bank",
           "rounds": [{"round": 1, "won": True, "side": "attack", "my_operator": "Grim"}],
           "team": [{"name": "Yak", "profile_id": "p-me", "me": True, "operators": {"1": "Grim"}},
                    {"name": "MalFoidYearner", "profile_id": "p-dawson", "me": False, "operators": {"1": "Thermite"}}],
           "intel": {"rounds": []}, "files": {"Match-2026-11-28_20-00-00-1-R01.rec": t0 + 200}}
    (reps / f"{rep['key']}.json").write_text(json.dumps(rep), encoding="utf-8")
    folder = tmp_path / "team"
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=reps, playbook_dir=tmp_path,
                profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    s.settings["snapshot_folder"] = str(folder)
    with pytest.raises(ValueError):
        s.team_play_share({"name": "X"})                                 # no roster yet
    s.team_save({"members": [{"profile_id": "p-me", "name": "Yak"}, {"profile_id": "p-dawson", "name": "MalFoidYearner"}],
                 "igl": "p-me", "backups": ["p-dawson"]})
    tp = s.team_play_share({"name": "Bank Split", "side": "attack", "map": "Bank"})
    v = s.playbook("Bank", "attack")
    card = next(p for p in v["plays"] if p["id"] == tp["id"])
    assert card["origin"] == "team" and card["talk"] == {"comments": 0, "pending": 0} and v["team"]["editor"]
    c = s.play_call({"play_id": tp["id"], "map": "Bank", "side": "attack"})
    assert c["play_id"] == tp["id"]
    pb.call(tp["id"], t=t0 + 10, path=s.play_calls, store=s.play_store, extra=[tp])
    card = next(p for p in s.playbook("Bank", "attack")["plays"] if p["id"] == tp["id"])
    assert card["here"]["n"] == 1 and card["team_rec"]["n"] == 1
    s.team_play_comment({"play_id": tp["id"], "text": "good call"})
    assert s.team_play_thread(tp["id"])["comments"][0]["text"] == "good call"
    assert s.team_view()["talk"]["recent"][0]["play"] == "Bank Split"


def test_commenter_edits_and_deletes_own_comment(folder):
    p = teamplay.publish(folder, T(folder), IGL, {"name": "Garage Hold", "side": "defense"})
    c = teamplay.comment(folder, T(folder), MEMBER, p["id"], "Smoke shoud go vault")
    e = teamplay.edit_comment(folder, T(folder), MEMBER, c["id"], "  Smoke should go   vault ")
    assert e["text"] == "Smoke should go vault" and e["edited"]
    got = teamplay.thread(folder, T(folder), p["id"])
    assert [x["text"] for x in got] == ["Smoke should go vault"] and got[0]["edited"]
    with pytest.raises(PermissionError):                       # someone else's: no, not even the IGL
        teamplay.edit_comment(folder, T(folder), IGL, c["id"], "changed by the IGL")
    with pytest.raises(teamplay.TeamPlayError):
        teamplay.edit_comment(folder, T(folder), MEMBER, c["id"], "   ")
    with pytest.raises(PermissionError):                       # a member can't delete another's comment
        mine = teamplay.comment(folder, T(folder), BACKUP, p["id"], "agree")
        teamplay.delete_comment(folder, T(folder), MEMBER, mine["id"])
    assert teamplay.delete_comment(folder, T(folder), MEMBER, c["id"])
    assert [x["text"] for x in teamplay.thread(folder, T(folder), p["id"])] == ["agree"]


def test_igl_deletes_and_marks_done(folder):
    p = teamplay.publish(folder, T(folder), IGL, {"name": "Garage Hold", "side": "defense"})
    a = teamplay.comment(folder, T(folder), MEMBER, p["id"], "spam")
    b = teamplay.comment(folder, T(folder), MEMBER, p["id"], "we need a rotate hole")
    assert teamplay.delete_comment(folder, T(folder), IGL, a["id"])   # by a mark in the IGL's own file
    assert any(x["id"] == a["id"] for x in json.loads((folder / "player-p-shadow" / "comments.json").read_text())["comments"])
    assert [x["id"] for x in teamplay.thread(folder, T(folder), p["id"])] == [b["id"]]
    d = teamplay.mark(folder, T(folder), IGL, b["id"], "done")
    assert d["done"] and d["done_by"] == "Yak"
    got = teamplay.thread(folder, T(folder), p["id"])[0]
    assert got["done"] and got["done_by"] == "Yak"
    teamplay.mark(folder, T(folder), BACKUP, b["id"], "open")           # the newest mark wins
    assert not teamplay.thread(folder, T(folder), p["id"])[0]["done"]
    with pytest.raises(PermissionError):
        teamplay.mark(folder, T(folder), MEMBER, b["id"], "done")
    with pytest.raises(teamplay.TeamPlayError):
        teamplay.mark(folder, T(folder), IGL, "k-nope", "done")
    # a member can't fake an IGL mark from their own file
    f = folder / "player-p-shadow" / "comments.json"
    data = json.loads(f.read_text())
    data["marks"] = {b["id"]: {"state": "deleted", "t": "2099"}}
    f.write_text(json.dumps(data))
    assert [x["id"] for x in teamplay.thread(folder, T(folder), p["id"])] == [b["id"]]
