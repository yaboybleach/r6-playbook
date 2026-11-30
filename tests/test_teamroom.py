from datetime import date

import pytest

from r6playbook import teamroom as tr

ME = {"profile_id": "aaaaaaaa-1", "name": "Billy"}
MATE = {"profile_id": "bbbbbbbb-2", "name": "Dawson"}
OUT = {"profile_id": "cccccccc-3", "name": "Stranger"}
TEAM = {"igl": ME["profile_id"], "backups": [], "members": [{**ME, "main": True}, {**MATE, "main": True}]}


def _round(day, n, side, won, fb=None, fpid=None, planted=False, m="Bank", match="m1"):
    return {"match": match, "started": f"{day}T20:00:00", "map": m, "round": n, "side": side, "won": won,
            "site": None, "planted": planted, "defused": False, "first_blood": fb, "first_pid": fpid,
            "squad": [ME["profile_id"], MATE["profile_id"]], "ops": {}, "names": {}, "roles": {}}


def _g(rounds):
    squad = [{"id": m, "rep": {"won": w}} for m, w in (("m1", True), ("m2", False), ("m0", True))]
    return {"squad": squad, "rounds": rounds, "names": {ME["profile_id"]: "Billy", MATE["profile_id"]: "Dawson"}}


def test_weekly_report_and_the_week_before():
    rounds = [_round("2026-11-24", 1, "attack", True, "us", MATE["profile_id"], planted=True),
              _round("2026-11-24", 2, "attack", False, "them", ME["profile_id"]),
              _round("2026-11-25", 1, "defense", True, "us", MATE["profile_id"], m="Oregon", match="m2"),
              _round("2026-11-25", 2, "defense", False, None, m="Oregon", match="m2"),
              _round("2026-11-25", 3, "defense", False, None, m="Oregon", match="m2"),
              _round("2026-11-17", 1, "attack", False, "them", MATE["profile_id"], match="m0")]
    w = tr.weekly(_g(rounds), date(2026, 11, 26), today=date(2026, 11, 30))
    assert w["start"] == "2026-11-23" and w["end"] == "2026-11-29" and w["prev"] == "2026-11-16"
    x = w["week"]
    assert (x["matches"], x["won"], x["lost"]) == (2, 1, 1)
    assert x["rounds"] == {"won": 2, "n": 5, "pct": 40} and x["attack"]["pct"] == 50
    assert x["opening"] == {"won": 2, "n": 3, "pct": 67} and x["plants"]["won"] == 1
    assert x["players"][0]["name"] == "Dawson" and x["players"][0]["first_kills"] == 2
    assert w["before"]["opening"]["pct"] == 0 and w["weeks"][:2] == ["2026-11-23", "2026-11-16"]
    text = tr.report_text(w, "Squad")
    assert "2 matches, 1 won, 1 lost" in text and "Opening duels won 67% (+67 on the week before)" in text


def test_film_room_moments_comments_and_marks(tmp_path):
    with pytest.raises(PermissionError):
        tr.add_clip(tmp_path, TEAM, OUT, {"at": 1, "title": "x"})               # not on the roster
    with pytest.raises(tr.TeamRoomError):
        tr.add_clip(tmp_path, TEAM, MATE, {"at": 1})                             # no title
    c = tr.add_clip(tmp_path, TEAM, MATE, {"at": 1764460000.5, "title": "Late rotate", "note": "why B?", "round": 3,
                                           "map": "Bank", "match_id": "g1"})
    tr.comment_clip(tmp_path, TEAM, ME, c["id"], "We waited for the drone")
    clips = tr.film(tmp_path, TEAM)
    assert [x["title"] for x in clips] == ["Late rotate"] and clips[0]["state"] == "open"
    assert clips[0]["comments"][0]["by"] == "Billy"
    with pytest.raises(PermissionError):
        tr.edit_clip(tmp_path, TEAM, ME, c["id"], {"note": "mine now"})         # only the author edits
    with pytest.raises(PermissionError):
        tr.mark_clip(tmp_path, TEAM, MATE, c["id"], "reviewed")                  # only the IGL marks
    tr.mark_clip(tmp_path, TEAM, ME, c["id"], "reviewed")
    assert tr.film(tmp_path, TEAM)[0]["state"] == "reviewed"
    assert tr.delete_clip(tmp_path, TEAM, ME, c["id"])                           # the IGL removes anyone's
    assert tr.film(tmp_path, TEAM) == []
    c2 = tr.add_clip(tmp_path, TEAM, MATE, {"at": 5, "title": "Mine"})
    with pytest.raises(PermissionError):
        tr.delete_clip(tmp_path, TEAM, {**MATE, "profile_id": MATE["profile_id"]}, "f-nope")
    assert tr.delete_clip(tmp_path, TEAM, MATE, c2["id"]) and tr.film(tmp_path, TEAM) == []


def test_focus_is_set_by_the_igl_and_measured(tmp_path):
    with pytest.raises(PermissionError):
        tr.set_focus(tmp_path, TEAM, MATE, {"metric": "opening", "target": 55})
    with pytest.raises(tr.TeamRoomError):
        tr.set_focus(tmp_path, TEAM, ME, {"metric": "aim", "target": 55})
    f = tr.set_focus(tmp_path, TEAM, ME, {"metric": "opening", "target": 55, "since": "2026-11-23"})
    assert [x["id"] for x in tr.focus(tmp_path, TEAM)] == [f["id"]] and f["title"] == "Win the opening duel"
    rounds = [_round("2026-11-24", 1, "attack", True, "us", MATE["profile_id"]),
              _round("2026-11-24", 2, "attack", False, "them", ME["profile_id"]),
              _round("2026-11-25", 1, "defense", True, "us", MATE["profile_id"]),
              _round("2026-11-10", 1, "attack", False, "them", MATE["profile_id"])]
    p = tr.progress(f, rounds, _g(rounds)["names"])
    assert (p["value"], p["n"], p["baseline"], p["base_n"], p["target"]) == (67, 3, 0, 1, 55)
    assert p["players"][0] == {"profile_id": MATE["profile_id"], "name": "Dawson", "value": 100, "n": 2}
    tr.set_focus(tmp_path, TEAM, ME, {**f, "target": 60})                      # changed: the newest wins
    assert tr.focus(tmp_path, TEAM)[0]["target"] == 60
    assert tr.remove_focus(tmp_path, TEAM, ME, f["id"]) and tr.focus(tmp_path, TEAM) == []
    w = tr.weekly(_g(rounds), date(2026, 11, 23), today=date(2026, 11, 30), focus=[f])
    assert w["focus"][0]["value"] == 67
