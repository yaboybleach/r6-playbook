from r6playbook.killfeed import decode_boxes, encode_boxes, kills


def box(side, y, w, conf=0.9, x1=0.96):
    return [side, conf, x1 - w, y, x1, y + 0.03]


def feed(spec, step=0.5):
    """spec: list of per-frame box lists."""
    return [{"t": i * step, "kf": b} for i, b in enumerate(spec)]


def test_one_entry_with_a_missed_frame_is_one_kill():
    frames = feed([[box("E", 0.26, 0.20)]] * 4 + [[]] + [[box("E", 0.26, 0.20)]] * 5)
    assert [k["side"] for k in kills(frames)] == ["E"]


def test_new_entry_pushes_the_old_one_up():
    old, new = 0.20, 0.25
    frames = feed([[box("E", 0.26, old)]] * 4 +
                  [[box("E", 0.23, old), box("A", 0.26, new)]] * 6 +
                  [[box("A", 0.26, new)]] * 4)
    got = kills(frames)
    assert [k["side"] for k in got] == ["E", "A"] and got[1]["video_s"] == 2.0


def test_entry_moves_down_when_the_one_below_expires():
    a, b = 0.20, 0.25
    frames = feed([[box("E", 0.23, a), box("A", 0.26, b)]] * 6 + [[box("E", 0.26, a)]] * 4)
    assert [k["side"] for k in kills(frames)] == ["E", "A"]


def test_same_width_entry_after_the_first_expired_counts_again():
    # one entry lasts ~5.5 s; a second death with the same killer and a similar name replaces it
    frames = feed([[box("A", 0.26, 0.230)]] * 24)       # 12 s at 2 fps
    assert len(kills(frames)) == 2


def test_flicker_and_weak_boxes_are_not_kills():
    frames = feed([[box("E", 0.26, 0.20, conf=0.9)]] + [[]] * 5 + [[box("A", 0.26, 0.2, conf=0.6)]] * 6)
    assert kills(frames) == []


def test_side_is_the_vote_over_the_entry():
    frames = feed([[box("E", 0.26, 0.2)]] * 6 + [[box("A", 0.26, 0.2, conf=0.5)]] + [[box("E", 0.26, 0.2)]] * 3)
    assert [k["side"] for k in kills(frames)] == ["E"]


def test_boxes_round_trip_through_the_csv_column():
    b = [["E", 0.91, 0.744, 0.261, 0.959, 0.292]]
    assert decode_boxes(encode_boxes(b)) == b
    assert encode_boxes([]) == "-" and decode_boxes("-") == [] and decode_boxes("") is None


def test_banner_misread_without_a_witness_is_ignored():
    from r6playbook.events import apply_versus
    rows = [{"video_s": t, "round": 1, "team_alive": 2, "enemies_alive": 5, "team_roster": "KDDDK",
             "versus": "2v3" if t in (1.0, 1.5) else ""} for t in (0.5, 1.0, 1.5, 2.0)]
    apply_versus(rows, kf=[{"video_s": 0.6, "side": "A"}] * 3)          # no enemy deaths in the feed
    assert rows[-1]["enemies_alive"] == 5 and rows[-1]["team_alive"] == 2
    rows2 = [dict(r, enemies_alive=5) for r in rows]
    apply_versus(rows2, kf=[{"video_s": 0.6, "side": "E"}] * 2)        # the feed backs it up
    assert rows2[-1]["enemies_alive"] == 3
    rows3 = [dict(r, enemies_alive=5) for r in rows]
    apply_versus(rows3)                                                 # no kill feed data: as read
    assert rows3[-1]["enemies_alive"] == 3
