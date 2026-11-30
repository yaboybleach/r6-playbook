from r6playbook import progress


def test_scan_rate_learns_from_this_pc(tmp_path):
    assert progress.scan_rate(tmp_path) == progress.DEFAULT_RATE
    progress.save_timing(str(tmp_path / "a"), 1200, 240, 6)
    progress.save_timing(str(tmp_path / "b"), 1000, 300, 6)
    progress.save_timing(str(tmp_path / "c"), 1000, 400, 2)
    progress.save_timing(str(tmp_path / "clip"), 30, 60, 6)          # too short to count
    assert progress.scan_rate(tmp_path, jobs=6) == 0.3               # median of 0.2 and 0.3 (upper)
    assert progress.scan_rate(tmp_path) == 0.3                       # all: 0.2, 0.3, 0.4


def test_remaining_moves_from_history_to_own_pace():
    assert progress.remaining(1000, 0, 0, 0.3) == 300                # nothing yet: the past scans' pace
    assert progress.remaining(1000, 10, 2, 0.3) == 290
    assert progress.remaining(1000, 120, 60, 0.3) == 80              # 60% in 2 min: its own pace
    assert progress.remaining(1000, 500, 99, 0.3) < 10
