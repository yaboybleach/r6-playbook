from r6hud.rounds import segment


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
    from r6hud.rounds import segment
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
    from r6hud.rounds import segment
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
