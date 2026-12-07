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


def test_stages_by_the_round_clock():
    """The user's stages (docs/plan_stages.md): Opening 3:00-2:30, Early 2:30-2:00, Mid 2:00-1:00,
    Late 1:00-0:30, Plant the last 30 s or anything after the plant."""
    assert [tips.stage({"clock": c}) for c in (180, 150, 149, 120, 119, 60, 59, 30, 29, 0)] == \
        ["opening", "opening", "early", "early", "mid", "mid", "late", "late", "plant", "plant"]
    assert tips.stage({"clock": "40", "after_plant_s": "5.0"}) == "plant"
    assert tips.stage({}) is None


def test_a_stage_you_lose_fights_in_becomes_a_tip():
    late = [fight(side="defense", clock="45", outcome="died", start_s=str(10 * i)) for i in range(10)]
    rest = [fight(side="defense", clock="140")] * 20 + [fight(side="defense", clock="140", outcome="died")] * 2
    t = next(t for t in tips.find_tips(late + rest) if t.id == "stage_late_defense")
    assert t.status == "tip" and t.title == "Late stage on defense"
    assert "Late stage (1:00–0:30) you died in 10 of 10" in t.evidence
    assert "kill the defuser carrier" in t.advice


def test_man_advantage_tips():
    """Up two on defense: starting fights is the mistake; down two on attack: so is starting them."""
    up = ([fight(side="defense", team_alive="5", enemies_alive="3", outcome="died", start_s=str(i)) for i in range(8)]
          + [fight(side="defense", team_alive="5", enemies_alive="3", initiated="enemy")] * 10)
    t = next(t for t in tips.find_tips(up) if t.id == "defense_up_two")
    assert t.status == "tip" and "make the attackers move" in t.advice
    down = ([fight(team_alive="2", enemies_alive="4", outcome="died", start_s=str(i)) for i in range(8)]
            + [fight(team_alive="2", enemies_alive="4", initiated="enemy")] * 10)
    t = next(t for t in tips.find_tips(down) if t.id == "attack_down_two")
    assert t.status == "tip" and "set traps" in t.advice
    even = [fight(side="defense", outcome="died")] * 10 + [fight(side="defense", initiated="enemy")] * 10
    assert not [t for t in tips.find_tips(even) if t.id.endswith("_two")]


def test_stage_tag_reads_stage_and_numbers():
    assert tips.stage_tag({"clock": "45", "team_alive": "4", "enemies_alive": "2"}) == "Late, 4v2"
    assert tips.stage_tag({"clock": "170", "after_plant_s": "12", "team_alive": "3", "enemies_alive": "3"}) == "Plant, 3v3"
    assert tips.stage_tag({"clock": "170"}) == "Opening"
    assert tips.stage_tag({}) == ""
