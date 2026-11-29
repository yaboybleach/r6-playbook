from r6playbook.rounds import segment


def rows_from(samples):
    """samples: list of (video_s, clock or None)."""
    return [{"video_s": t, "clock_s": c} for t, c in samples]


def test_prep_action_and_next_round():
    r1 = [(0, 45), (1, 44), (2, 43), (45, 0), (46, 180), (47, 179), (60, None), (106, 120), (107, 119)]
    gap = [(120, None), (140, None)]                       # scoreboard, operator select
    r2 = [(160, 45), (161, 44), (205, 0), (206, 180), (207, 179)]
    rows = rows_from(r1 + gap + r2)
    segment(rows)
    got = [(r["round"], r["phase"]) for r in rows]
    assert got[:3] == [(1, "prep")] * 3
    assert got[4] == (1, "action") and got[8] == (1, "action")
    assert got[9] == (1, "action")          # no clock yet: still the round before
    assert got[11] == (2, "prep") and got[14] == (2, "action")


def test_defuser_countdown_is_not_a_new_round():
    rows = rows_from([(0, 100), (1, 99), (2, 45), (3, 44), (4, 43)])   # planted at 1:39
    segment(rows)
    assert {(r["round"], r["phase"]) for r in rows} == {(1, "action")}


def test_single_misread_does_not_start_a_phase():
    rows = rows_from([(0, 30), (1, 29), (2, 141), (3, 27), (4, 26), (30, 0), (31, 180), (32, 179)])
    segment(rows)
    assert [r["phase"] for r in rows][:5] == ["prep"] * 5
    assert rows[6]["phase"] == "action"


def test_recording_starting_mid_action():
    rows = rows_from([(0, None), (1, 101), (2, 100), (3, 99)])
    segment(rows)
    assert [(r["round"], r["phase"]) for r in rows] == [(None, None), (1, "action"), (1, "action"), (1, "action")]


def test_rounds_take_the_games_numbers_when_started_mid_match():
    from r6playbook.rounds import segment
    rows = []
    t = 0.0
    for label in ("ROUND 4", "MATCH POINT", "ROUND 6"):
        for c in list(range(45, 30, -1)) + list(range(180, 160, -1)):       # prep, then action
            rows.append({"video_s": t, "clock_s": c, "round_label": label})
            t += 1
        t += 20                                                                # scoreboard gap
    segment(rows)
    assert sorted({r["round"] for r in rows}) == [4, 5, 6]
    # labels that disagree on the offset: keep our own numbers
    rows[-1]["round_label"] = "ROUND 9"
    for r in rows[-35:]:
        r["round_label"] = "ROUND 9"
    segment(rows)
    assert sorted({r["round"] for r in rows}) == [1, 2, 3]


def test_a_clip_starting_late_in_the_round_isnt_prep():
    from r6playbook.rounds import segment
    rows = [{"video_s": i * 0.5, "clock_s": 40 - i // 2, "enemies": "KKKDD"} for i in range(30)]
    segment(rows)
    assert {r["phase"] for r in rows} == {"action"}
    rows = [{"video_s": i * 0.5, "clock_s": 40 - i // 2, "enemies": "UUUUU"} for i in range(30)]
    segment(rows)
    assert {r["phase"] for r in rows} == {"prep"}


def test_next_prep_that_lines_up_with_the_old_clock_is_still_a_new_round():
    # Oregon: last clock 1:50 at 184 s (dead, spectating), then 68 s of round-end screens; the
    # next prep reads 0:44, about where 1:50 would have counted down to.
    rows = rows_from([(176, 118), (177, 117), (184, 110), (200, None), (230, None),
                      (252.5, 44), (253, 44), (253.5, 43), (295, None), (299.5, 177), (300, 176)])
    segment(rows)
    got = [(r["round"], r["phase"]) for r in rows]
    assert got[2] == (1, "action") and got[5] == (2, "prep") and got[9] == (2, "action")


def _match(n_rounds=8):
    """A scan's rows: per round a ban phase (map name, then lineup cards), prep, action, then
    the scoreboard; times in seconds."""
    rows, t = [], 0.0
    for n in range(1, n_rounds + 1):
        for k in range(6):                                   # ban phase / operator select
            rows.append({"video_s": t, "round": n - 1 or None, "phase": "action" if n > 1 else None, "clock_s": None,
                         "map_name": "oregon" if k < 3 else "", "lineup": "" if k < 3 else "ash,,,,"})
            t += 10
        for c in (40, 20, 5):
            rows.append({"video_s": t, "round": n, "phase": "prep", "clock_s": c, "map_name": "", "lineup": ""})
            t += 10
        for c in (170, 100, 30):
            rows.append({"video_s": t, "round": n, "phase": "action", "clock_s": c, "map_name": "", "lineup": ""})
            t += 10
        rows.append({"video_s": t, "round": n, "phase": "action", "clock_s": None, "map_name": "", "lineup": ""})
        t += 10                                              # scoreboard: stays with the round
    return rows


def test_ban_phases_between_rounds_and_overtime():
    from r6playbook.rounds import break_at, breaks
    rows = _match()
    got = breaks(rows, "Ranked")
    assert [b["before"] for b in got] == list(range(1, 9))
    assert [b["kind"] for b in got] == ["ban"] * 6 + ["overtime"] * 2
    b2 = got[1]
    assert b2["start"] == 130 and b2["end"] == 190 and b2["map"] == "oregon"
    assert break_at(got, 120) is None and break_at(got, 135)["before"] == 2 and break_at(got, 190) is None
    assert {b["kind"] for b in breaks(rows, "Quick Match")} == {"select"}
    assert breaks([dict(r, map_name="", lineup="") for r in rows]) == []      # nothing read: no break


def test_said_in_the_ban_phase_is_for_the_next_round():
    from r6playbook.rounds import breaks
    from r6playbook.strategy import place_phrases
    rows = [dict(r, round=r["round"] or None) for r in _match(3)]
    said = [{"video_s": 5, "text": "what do we ban"}, {"video_s": 140, "text": "go vertical"},
            {"video_s": 100, "text": "one left"}]
    got = place_phrases(said, rows, breaks(rows))
    assert [(p["round"], p["phase"]) for p in got] == [(1, "ban"), (1, "action"), (2, "ban")]
    assert [p["round"] for p in place_phrases(said, rows)] == [1, 1]        # without breaks: as before


def test_report_has_a_ban_phase_card_before_each_round():
    from r6playbook.report import build_report
    rows = _match(7)
    totals = [{"round": n, "side": "attack", "total": 0} for n in range(1, 8)]
    plans = [{"round": 2, "phase": "ban", "clock_s": None, "video_s": 140.0, "kind": "pick / ban", "text": "ban the Thatcher"}]
    page = build_report([], [], totals, rows, [], map_name="oregon", plans=plans, match_type="Ranked")
    assert page.count('class="card ban"') == 7 and page.count(">Overtime<") == 1
    ban2, r1, r2 = page.index('id="b2"'), page.index('id="r1"'), page.index('id="r2"')
    assert r1 < ban2 < r2                                      # between round 1 and round 2
    assert ban2 < page.index("ban the Thatcher") < r2 and "+0:10" in page[ban2:r2]
    assert "overtime starts" in page and "before the match" in page


def test_app_play_list_has_ban_phases(tmp_path):
    import csv
    from r6playbook.app import service as sv
    pre = str(tmp_path / "m")
    rows = _match(2)
    with open(pre + "_frames.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["video_s", "round", "phase", "clock_s", "map_name", "lineup"])
        w.writeheader()
        w.writerows({**r, "round": r["round"] or ""} for r in rows)
    with open(pre + "_plans.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["round", "phase", "clock_s", "video_s", "kind", "who", "text", "match"])
        w.writeheader()
        w.writerow({"round": 2, "phase": "ban", "clock_s": "", "video_s": 140, "kind": "pick / ban", "text": "ban it"})
        w.writerow({"round": 1, "phase": "action", "clock_s": 100, "video_s": 100, "kind": "rotate", "text": "rotate"})
    got = sv._playlist(pre, [], [], "full", "Ranked")
    assert [(r["round"], bool(r.get("break"))) for r in got] == [("1", True), ("1", False), ("2", True), ("2", False)]
    assert [x["clock"] for x in got[2]["rows"]] == ["+0:10"] and len(got[1]["rows"]) == 1 and not got[3]["rows"]
