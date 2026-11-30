"""Match history and strategy tips (r6playbook.history, r6playbook.tips)."""
import csv
import json

from r6playbook import history, tips


def fight(**kw):
    base = {"side": "attack", "advancing": "True", "initiated": "player", "outcome": "won", "room": "Lobby",
            "utility_before": "", "health_before": "110", "ammo_before": "30", "mag_size": "30",
            "team_alive": "5", "enemies_alive": "5", "spots_before": "0", "last_drone_ago_s": "",
            "round": "1", "start_s": "100", "_map": "bank", "_played": "2026-11-27"}
    base.update(kw)
    return base


def test_no_tip_from_a_handful_of_fights():
    rows = [fight(outcome="died")] * 3 + [fight(utility_before="x")] * 3
    found = tips.find_tips(rows)
    assert all(t.status == "watching" for t in found)


def test_a_clear_pattern_becomes_a_tip_with_its_fights():
    rows = ([fight(outcome="died", start_s=str(60 * i)) for i in range(12)] + [fight()] * 18
            + [fight(utility_before="frag(2->1)")] * 15 + [fight(utility_before="frag(2->1)", outcome="died")])
    t = next(t for t in tips.find_tips(rows) if t.id == "push_without_utility")
    assert t.status == "tip"
    assert "12 of 30" in t.evidence and "1 of 16" in t.evidence
    assert t.bad_examples[0] == "Bank 2026-11-27 R1 0:00" and len(t.bad_examples) == 3
    assert t.good_examples                         # your own pushes that went right
    assert t.bad_refs[0][1] == 0.0 and len(t.bad_refs) == 3   # where each one is, for a link


def test_a_pattern_that_goes_the_other_way_is_not_a_tip():
    rows = [fight()] * 20 + [fight(utility_before="x", outcome="died")] * 10
    assert not any(t.id == "push_without_utility" for t in tips.find_tips(rows))


def test_shrinking_pulls_small_samples_toward_the_overall_rate():
    small, _ = tips.shrink(2, 2, 0.2)
    big, _ = tips.shrink(200, 200, 0.2)
    assert small < 0.75 < big


def test_markdown_shows_the_trend():
    rows = ([fight(outcome="died")] * 12 + [fight()] * 18 + [fight(utility_before="x")] * 16)
    found = tips.find_tips(rows)
    text = tips.markdown(found, 12, 46, before={"push_without_utility": (8, 20, 0.6)})
    assert "After 8 matches it was 60%; now 40% (better)" in text


def test_history_replaces_a_reanalysed_match(tmp_path):
    prefix = tmp_path / "Rainbow 6 Siege_11-21-2026_5-20-48-933"
    (tmp_path / (prefix.name + "_meta.json")).write_text(json.dumps({"video": "x/Rainbow 6 Siege_11-21-2026_5-20-48-933.mp4", "map": "villa"}))
    with open(str(prefix) + "_fights.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["round", "outcome"])
        w.writeheader()
        w.writerows([{"round": 1, "outcome": "won"}, {"round": 2, "outcome": "died"}])
    con = history.connect(tmp_path / "h.db")
    assert history.analysed([tmp_path]) == [str(prefix)]
    history.ingest(con, str(prefix))
    history.ingest(con, str(prefix))
    rows = history.fights(con)
    assert len(rows) == 2 and history.match_count(con) == 1
    assert rows[0]["_map"] == "villa" and rows[0]["_played"] == "2026-11-21"


def test_history_knows_a_scan_by_its_file_name(tmp_path):
    """A copied or moved scans folder doesn't add its matches a second time."""
    import os
    import shutil
    name = "2026-11-27_20-02 House"
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    a.mkdir()
    (a / (name + "_meta.json")).write_text(json.dumps({"video": f"v/{name}.mp4", "map": "house"}))
    (a / (name + "_fights.csv")).write_text("round,outcome\n1,won\n")
    con = history.connect(tmp_path / "h.db")
    history.ingest(con, str(a / name))
    shutil.copytree(a, b)                                     # a copy, the original still there
    assert not history.stale(con, str(b / name))
    assert history.matches(con)[0]["prefix"] == str(a / name)
    shutil.move(str(a), str(c))                               # moved: the row follows it
    assert not history.stale(con, str(c / name))
    assert history.match_count(con) == 1 and history.matches(con)[0]["prefix"] == str(c / name)
    f = c / (name + "_fights.csv")
    f.write_text("round,outcome\n1,won\n2,died\n")            # rescanned there: replaced, still one
    t = f.stat().st_mtime + 5
    os.utime(f, (t, t))
    assert history.stale(con, str(c / name))
    history.ingest(con, str(c / name))
    assert history.match_count(con) == 1 and len(history.fights(con)) == 2
