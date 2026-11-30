import json
from datetime import datetime

import pytest

from r6playbook import messages, team

IGL = {"profile_id": "p-me", "name": "Yak"}
BACKUP = {"profile_id": "p-dawson", "name": "MalFoidYearner"}
MEMBER = {"profile_id": "p-shadow", "name": "Shadow-865"}
STRANGER = {"profile_id": "p-x", "name": "Nobody"}


@pytest.fixture
def folder(tmp_path):
    team.save_team(tmp_path, {"members": [{"profile_id": x["profile_id"], "name": x["name"]} for x in (IGL, BACKUP, MEMBER)],
                              "igl": IGL["profile_id"], "backups": [BACKUP["profile_id"]]}, IGL["profile_id"])
    return tmp_path


def T(folder):
    return team.load_team(folder)


def test_team_and_direct_messages(folder):
    a = messages.send(folder, T(folder), IGL, {"text": "Bank tonight, 8pm"})
    b = messages.send(folder, T(folder), MEMBER, {"text": "can we run Garage Hold?", "to": ["p-me"], "reply_to": a["id"]})
    assert a["to"] is None and b["to"] == ["p-me"] and b["reply_to"] == a["id"]
    assert (folder / "player-p-shadow" / "messages.json").exists()      # each player writes only their own file
    assert [m["id"] for m in messages.visible(folder, T(folder), IGL)] == [a["id"], b["id"]]
    assert [m["id"] for m in messages.visible(folder, T(folder), BACKUP)] == [a["id"]]   # not to them
    assert [m["id"] for m in messages.visible(folder, T(folder), MEMBER)] == [a["id"], b["id"]]   # their own


def test_who_can_send_and_what(folder):
    with pytest.raises(PermissionError):
        messages.send(folder, T(folder), STRANGER, {"text": "hi"})          # not on the roster
    with pytest.raises(messages.MessageError):
        messages.send(folder, T(folder), IGL, {"text": "  "})
    with pytest.raises(messages.MessageError):
        messages.send(folder, T(folder), IGL, {"kind": "link", "url": "javascript:alert(1)"})
    with pytest.raises(messages.MessageError):
        messages.send(folder, T(folder), IGL, {"kind": "link", "url": "file:///C:/Windows"})
    with pytest.raises(messages.MessageError):
        messages.send(folder, T(folder), IGL, {"text": "x", "to": ["p-x"]})  # nobody on the roster
    with pytest.raises(messages.MessageError):
        messages.send(folder, T(folder), IGL, {"kind": "shout", "text": "x"})
    link = messages.send(folder, T(folder), IGL, {"kind": "link", "url": "https://youtu.be/abc?t=84", "title": "Bank B lurk"})
    assert link["url"] == "https://youtu.be/abc?t=84" and link["title"] == "Bank B lurk"
    plan = messages.send(folder, T(folder), IGL, {"kind": "plan", "team_play_id": "t-1234",
                                                  "play": {"id": "t-1234", "name": "Garage Hold", "side": "defense",
                                                           "map": "Bank", "here": {"n": 3}, "steps": ["hold garage"]}})
    assert plan["play"]["name"] == "Garage Hold" and "here" not in plan["play"] and plan["team_play_id"] == "t-1234"
    guide = messages.send(folder, T(folder), MEMBER, {"kind": "guide", "source": {"title": "Kanal guide", "url": "https://x.example/k"},
                                                      "plays": [{"name": "Coast Hold", "side": "defense"}]})
    assert guide["source"]["url"] == "https://x.example/k" and [p["name"] for p in guide["plays"]] == ["Coast Hold"]


def test_edit_and_delete(folder):
    a = messages.send(folder, T(folder), MEMBER, {"text": "smoke shoud go vault"})
    assert messages.edit(folder, T(folder), MEMBER, a["id"], "smoke should go vault")["edited"]
    with pytest.raises(PermissionError):
        messages.edit(folder, T(folder), IGL, a["id"], "changed")          # not even the IGL edits yours
    b = messages.send(folder, T(folder), BACKUP, {"text": "agree"})
    with pytest.raises(PermissionError):
        messages.delete(folder, T(folder), MEMBER, b["id"])               # a member deletes only their own
    assert messages.delete(folder, T(folder), IGL, b["id"])               # the IGL hides anyone's
    assert [m["text"] for m in messages.everything(folder, T(folder))] == ["smoke should go vault"]
    assert messages.delete(folder, T(folder), MEMBER, a["id"])
    assert messages.everything(folder, T(folder)) == []


def test_files_speak_only_for_their_player(folder):
    a = messages.send(folder, T(folder), IGL, {"text": "real"})
    f = folder / "player-p-shadow" / "messages.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"by_pid": "p-shadow", "hidden": {a["id"]: "2099"},          # a member can't hide
                             "messages": [{"id": "m-fake", "by_pid": "p-me", "text": "I'm the IGL", "t": "2099"}]}))
    assert [m["text"] for m in messages.everything(folder, T(folder))] == ["real"]


def test_unread_stays_on_this_pc(folder, tmp_path_factory):
    a = messages.send(folder, T(folder), MEMBER, {"text": "one"})
    messages.send(folder, T(folder), IGL, {"text": "mine"})
    read = tmp_path_factory.mktemp("this_pc") / "read.json"
    v = messages.teamview(folder, T(folder), IGL, read)
    assert v["unread"] == 1 and [m["unread"] for m in v["messages"]] == [True, False] and v["editor"]
    assert {m["name"] for m in v["members"]} == {"MalFoidYearner", "Shadow-865"}
    messages.mark_read(read, [a["id"]])
    assert messages.teamview(folder, T(folder), IGL, read)["unread"] == 0
    assert not list(folder.rglob("read.json"))


def test_old_messages_move_to_the_archive(folder, monkeypatch):
    monkeypatch.setattr(messages, "KEEP", 3)
    for i in range(5):
        messages.send(folder, T(folder), IGL, {"text": f"m{i}"})
    d = folder / "player-p-me"
    assert [m["text"] for m in json.loads((d / "messages.json").read_text())["messages"]] == ["m2", "m3", "m4"]
    assert [m["text"] for m in json.loads((d / "messages-archive.json").read_text())["messages"]] == ["m0", "m1"]


def _service(tmp_path, game=False):
    from r6playbook.app.service import Service
    reps = tmp_path / "replays"
    reps.mkdir()
    t0 = datetime.fromisoformat("2026-11-28T20:00:00").timestamp()
    rep = {"key": "Match-2026-11-28_20-00-00-1", "id": "m1", "started": "2026-11-28T20:00:00", "map": "Bank",
           "rounds": [{"round": 1, "won": True, "side": "attack", "my_operator": "Grim"}],
           "team": [{"name": "Yak", "profile_id": "p-me", "me": True, "operators": {"1": "Grim"}}],
           "intel": {"rounds": []}, "files": {"Match-2026-11-28_20-00-00-1-R01.rec": t0 + 200}}
    (reps / f"{rep['key']}.json").write_text(json.dumps(rep), encoding="utf-8")
    folder = tmp_path / "team"
    folder.mkdir()
    team.save_team(folder, {"members": [{"profile_id": x["profile_id"], "name": x["name"]} for x in (IGL, MEMBER)],
                            "igl": IGL["profile_id"]}, IGL["profile_id"])
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=reps, playbook_dir=tmp_path,
                profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    state = {"game": game}
    s._game_running = lambda: state["game"]
    s.settings["snapshot_folder"] = str(folder)
    return s, folder, state


def test_notifications_wait_while_siege_runs(tmp_path):
    s, folder, state = _service(tmp_path, game=True)
    notes = []
    s.notify_fn = lambda title, text: notes.append((title, text))
    messages.send(folder, team.load_team(folder), MEMBER, {"text": "push B now"})
    assert s.check_messages() == 1 and notes == []                       # Siege is running: held
    messages.send(folder, team.load_team(folder), MEMBER, {"kind": "link", "url": "https://x.example"})
    s.check_messages()
    assert notes == []
    state["game"] = False
    s.check_messages()
    assert notes == [("2 new team messages", "From Shadow-865")]          # one summary once it closes
    s.check_messages()
    assert len(notes) == 1                                                # never twice
    v = s.messages_view()
    assert v["on"] and v["unread"] == 2
    assert s.messages_mark_read([m["id"] for m in v["messages"]]) == 0 and s.status()["messages_unread"] == 0


def test_one_message_notification_and_setting(tmp_path):
    s, folder, state = _service(tmp_path)
    notes = []
    s.notify_fn = lambda title, text: notes.append((title, text))
    messages.send(folder, team.load_team(folder), MEMBER, {"kind": "plan", "play": {"name": "Garage Hold"}})
    s.check_messages()
    assert notes == [("Shadow-865 sent a play", "Garage Hold")]
    s.save_settings({"notify_messages": False})
    messages.send(folder, team.load_team(folder), MEMBER, {"text": "again"})
    assert s.check_messages() == 2 and len(notes) == 1                    # counted, not notified
    m = s.message_send({"text": "on it", "to": ["p-shadow"]})
    assert m["to"] == ["p-shadow"] and s.message_edit({"id": m["id"], "text": "on it!"})["text"] == "on it!"
    assert s.message_delete({"id": m["id"]})
