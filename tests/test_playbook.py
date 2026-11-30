import json
from datetime import datetime

import pytest

from r6playbook import playbook as pb


def rep(key="Match-2026-11-28_20-00-00-1", started="2026-11-28T20:00:00", map_name="Bank", rounds=None):
    """A stored match replay: rounds of (won, side, site, planted), each 200 s long."""
    rounds = rounds or [(True, "attack", "B Lockers, B CCTV Room", True)]
    t0 = datetime.fromisoformat(started).timestamp()
    return {"key": key, "started": started, "map": map_name, "match_type": "Ranked",
            "rounds": [{"round": i + 1, "won": w, "side": s} for i, (w, s, _, _) in enumerate(rounds)],
            "intel": {"rounds": [{"round": i + 1, "won": w, "role": s, "site": site, "plant": {"clock": "0:40"} if pl else None}
                                 for i, (w, s, site, pl) in enumerate(rounds)]},
            "files": {f"{key}-R{i + 1:02d}.rec": t0 + 200 * (i + 1) for i in range(len(rounds))}}


@pytest.fixture
def store(tmp_path):
    return tmp_path / "playbook.json", tmp_path / "calls.json"


def test_starters_load_once_and_keep_edits(store):
    st, _ = store
    plays = pb.load(st)
    assert len(plays) >= 15 and all(p["origin"] == "starter" for p in plays)
    fast = next(p for p in plays if p["id"] == "s-fast-hit")
    pb.save({**fast, "summary": "our version"}, st)
    again = next(p for p in pb.load(st) if p["id"] == "s-fast-hit")
    assert again["summary"] == "our version" and again["origin"] == "starter"


def test_save_checks_and_creates(store):
    st, _ = store
    with pytest.raises(pb.PlaybookError):
        pb.save({"name": ""}, st)
    with pytest.raises(pb.PlaybookError):
        pb.save({"name": "X", "map": "Atlantis"}, st)
    p = pb.save({"name": "  Garage   Hold ", "side": "defense", "map": "Bank", "site": "B Lockers, B CCTV Room",
                 "kind": "setup / hold", "steps": "a\n\nb", "aliases": "garage hold, Hold Garage"}, st)
    assert p["id"].startswith("p-") and p["name"] == "Garage Hold" and p["steps"] == ["a", "b"]
    assert p["aliases"] == ["garage hold", "hold garage"] and p["origin"] == "mine"


def test_remove_hides_starters_and_deletes_yours(store):
    st, _ = store
    pb.load(st)
    assert pb.remove("s-split", st)
    assert next(p for p in pb.load(st) if p["id"] == "s-split")["hidden"]
    mine = pb.save({"name": "Mine"}, st)
    pb.remove(mine["id"], st)
    assert all(p["id"] != mine["id"] for p in pb.load(st))
    assert pb.removed_names(st)[mine["id"]] == "Mine"


def test_call_links_to_the_round_and_last_click_wins(store):
    st, cl = store
    r = rep(rounds=[(True, "attack", "B Lockers, B CCTV Room", False), (False, "attack", "B Lockers, B CCTV Room", True)])
    t0 = datetime.fromisoformat(r["started"]).timestamp()
    pb.call("s-fast-hit", t=t0 - 60, path=cl, store=st)          # in operator select: round 1
    pb.call("s-split", t=t0 + 250, path=cl, store=st)            # round 2...
    pb.call("s-fake", t=t0 + 300, path=cl, store=st)             # ...changed mind: this one counts
    late = pb.call("s-fast-hit", t=t0 + 900, path=cl, store=st)  # after the match: not linked yet
    clicks = pb.calls(cl)
    links = pb.link(clicks, [r])
    assert links[(r["key"], 1)]["play_id"] == "s-fast-hit" and links[(r["key"], 2)]["play_id"] == "s-fake"
    assert [c["id"] for c in pb.pending(clicks, [r])] == [late["id"]]
    u = pb.uses(pb.load(st), clicks, [r])
    assert [(x["play_id"], x["score"]) for x in u] == [("s-fast-hit", 1.0), ("s-fake", pb.PLANT_CREDIT)]
    assert pb.uncall(late["id"], cl) and not pb.uncall("nope", cl)
    with pytest.raises(pb.PlaybookError):
        pb.call("missing", path=cl, store=st)


def test_score_weights():
    assert pb.score("attack", True, False) == 1.0
    assert pb.score("attack", False, True) == pb.PLANT_CREDIT
    assert pb.score("defense", False, True) == 0.0
    assert pb.score("attack", None, False) is None


def test_voice_play_needs_a_call_or_the_name():
    ps = [{"id": "a", "name": "Fast Hit", "aliases": ["rush it", "quick hit"]},
          {"id": "b", "name": "Rotate Hold", "aliases": ["rotate"]},
          {"id": "c", "name": "Split Push", "aliases": ["split hit"]}]
    assert pb.voice_play("ok guys fast hit on this one", ps)["id"] == "a"
    assert pb.voice_play("let's do a quick hit", ps)["id"] == "a"
    assert pb.voice_play("quick hit him", ps) is None             # an alias needs a call before it
    assert pb.voice_play("let's rotate", ps) is None              # one short word: talk, not a play
    assert pb.voice_play("we're gonna split hit", ps)["id"] == "c"


def test_voice_calls_early_only_and_by_side():
    ps = [{"id": "a", "name": "Fast Hit", "side": "attack", "map": ""},
          {"id": "d", "name": "Crossfire Hold", "side": "defense", "map": ""}]
    said = [{"round": "1", "phase": "action", "clock_s": "120", "video_s": "10", "text": "fast hit"},   # too late
            {"round": "2", "phase": "prep", "clock_s": "30", "video_s": "300", "text": "fast hit"},     # wrong side
            {"round": "2", "phase": "prep", "clock_s": "20", "video_s": "310", "text": "crossfire hold guys"},
            {"round": "3", "phase": "action", "clock_s": "170", "video_s": "600", "text": "fast hit go"}]
    got = pb.voice_calls(said, ps, "Bank", {1: "attack", 2: "defense", 3: "attack"})
    assert {k: v["play_id"] for k, v in got.items()} == {2: "d", 3: "a"}
    assert got[2]["source"] == "voice"


def test_click_beats_voice(store):
    st, cl = store
    r = rep(rounds=[(True, "attack", "", False)])
    t0 = datetime.fromisoformat(r["started"]).timestamp()
    pb.call("s-split", t=t0 + 10, path=cl, store=st)
    voice = {(r["key"], 1): {"play_id": "s-fast-hit", "source": "voice"}}
    u = pb.uses(pb.load(st), pb.calls(cl), [r], voice)
    assert [(x["play_id"], x["source"]) for x in u] == [("s-split", "click")]


def test_same_site_and_sites():
    assert pb.same_site("1F Tellers' Office, 1F Archives", "Tellers / Archives")
    assert pb.same_site("2F Kids' Dorms, 2F Dorms Main Hall", "2F Kids Dorms, 2F Dorms Main Hall")
    assert not pb.same_site("1F Kitchen, 1F Dining Hall", "1F Meeting Hall, 1F Kitchen")
    s = pb.sites("Oregon")
    assert "2F Kids' Dorms, 2F Dorms Main Hall" in s and s[0].startswith("B ")


def test_record_verdicts():
    def rows(scores):
        return [{"score": x, "won": x == 1} for x in scores]
    assert pb.record([], .5)["verdict"] == "new"
    assert pb.record(rows([1, 1]), .5)["verdict"] == "trying"
    assert pb.record(rows([1] * 9 + [0]), .45)["verdict"] == "recommended"
    assert pb.record(rows([0] * 9 + [1]), .55)["verdict"] == "avoid"
    assert pb.record(rows([1, 0] * 4), .5)["verdict"] == "even"


def test_board_recommends_a_play_and_its_site(store):
    st, cl = store
    lockers, ceo = "B Lockers, B CCTV Room", "2F Executive Lounge, 2F CEO Office"
    # 10 attack rounds: 9 won on Lockers, plus 10 lost rounds to set a low usual
    good = rep("Match-2026-11-27_20-00-00-1", "2026-11-27T20:00:00", rounds=[(True, "attack", lockers, True)] * 9 + [(False, "attack", lockers, False)])
    bad = rep("Match-2026-11-26_20-00-00-1", "2026-11-26T20:00:00", rounds=[(False, "attack", ceo, False)] * 10)
    t0 = datetime.fromisoformat(good["started"]).timestamp()
    for i in range(10):
        pb.call("s-split", t=t0 + 200 * i + 5, path=cl, store=st)
    plays = pb.load(st)
    u = pb.uses(plays, pb.calls(cl), [bad, good])
    b = pb.board(plays, u, [bad, good], "Bank", "attack")
    assert b["base"]["rounds"] == 20 and b["base"]["where"] == "Bank"
    split = next(p for p in b["plays"] if p["id"] == "s-split")
    assert split["here"]["verdict"] == "recommended" and split["sites"][0]["site"] == lockers
    assert b["picks"][0]["play_id"] == "s-split"
    assert all(p["side"] in ("attack", "any") for p in b["plays"])
    d = pb.board(plays, u, [bad, good], "Bank", "defense")
    assert not d["picks"] and all(p["side"] in ("defense", "any") for p in d["plays"])


def test_service_playbook(tmp_path):
    from r6playbook.app.service import Service
    reps = tmp_path / "replays"
    reps.mkdir()
    r = rep()
    (reps / f"{r['key']}.json").write_text(json.dumps(r), encoding="utf-8")
    s = Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db",
                replay_store=reps, playbook_dir=tmp_path)
    t0 = datetime.fromisoformat(r["started"]).timestamp()
    pb.call("s-fast-hit", t=t0 + 10, path=s.play_calls, store=s.play_store)
    v = s.playbook()
    assert v["map"] == "Bank" and v["side"] == "attack" and v["uses"] == 1
    assert v["recent"][0]["play"] == "Fast Hit" and v["recent"][0]["won"] is True
    assert "B Lockers, B CCTV Room" in v["sites"]
    assert s.round_plays(r) == {"1": {"play": "Fast Hit", "source": "click"}}
    c = s.play_call({"play_id": "s-split", "map": "Bank", "side": "attack"})
    assert any(x.get("pending") and x["call_id"] == c["id"] for x in s.playbook("Bank", "attack")["recent"])


def test_folders_and_favourites(store):
    st, _ = store
    plays = pb.load(st)
    assert plays and all(pb.folder(p) == "basic" for p in plays)          # the ones that come with the app
    mine = pb.save({"name": "My Rush", "side": "attack"}, st)
    imported = pb.save({"name": "Coast Hold", "side": "defense", "source": {"title": "Kanal guide", "url": "https://x.example/k"}}, st)
    assert pb.folder(mine) == "mine" and pb.folder(imported) == "imported"
    assert pb.folder({"origin": "team", "id": "t-1"}) == "team"
    assert pb.favorites(st) == []                                          # nothing starred to start with
    assert pb.set_favorite(imported["id"], True, st) == [imported["id"]]
    pb.set_favorite(plays[0]["id"], True, st)
    pb.set_favorite(imported["id"], True, st)                              # twice: still once
    assert pb.favorites(st) == [plays[0]["id"], imported["id"]]
    assert pb.set_favorite(plays[0]["id"], False, st) == [imported["id"]]
    pb.save({**imported, "summary": "changed"}, st)                        # an edit keeps the star
    assert pb.favorites(st) == [imported["id"]]
