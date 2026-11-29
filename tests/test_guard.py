"""The hard block on player detection in live mode (r6playbook.guard)."""
import ast
from pathlib import Path

import pytest

from r6playbook import guard
from r6playbook.guard import LiveModeError, require_recording
from r6playbook.players import detect_in_recording

ROOT = Path(__file__).resolve().parents[1] / "r6playbook"


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(guard, "_live", False)
    monkeypatch.delenv(guard.LIVE_ENV, raising=False)


def test_player_detection_only_takes_a_recording(offline, tmp_path):
    video = tmp_path / "match.mp4"
    video.write_bytes(b"x")
    assert require_recording(video) == video
    with pytest.raises(LiveModeError, match="not frames"):
        require_recording(object())                      # a frame/array, not a file
    with pytest.raises(LiveModeError, match="isn't one"):
        require_recording(tmp_path / "missing.mp4")


def test_live_mode_blocks_player_detection(offline, tmp_path, monkeypatch):
    video = tmp_path / "match.mp4"
    video.write_bytes(b"x")
    monkeypatch.setenv(guard.LIVE_ENV, "1")               # started by r6playbook live
    with pytest.raises(LiveModeError, match="blocked while r6playbook live"):
        detect_in_recording(video)


def test_a_live_session_marks_the_process_live(offline, tmp_path, monkeypatch):
    from r6playbook.live import LiveSession

    class Src:
        label, fps = "test", 2.0
    LiveSession(Src(), out=str(tmp_path / "t"), log=lambda *_: None)
    assert guard.is_live()
    monkeypatch.setattr(guard, "_live", False)            # undo for the other tests


def test_the_live_code_never_imports_player_detection():
    """Static check of r6playbook/live.py and everything it imports from r6playbook."""
    seen, todo = set(), ["live"]
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        f = ROOT / f"{mod}.py"
        if not f.exists():
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                names = [node.module] if node.module else [a.name for a in node.names]
                todo += [n.split(".")[0] for n in names if n]
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("r6playbook"):
                todo += [(node.module.split(".") + [""])[1]]
    assert "players" not in seen, "the live code reaches r6playbook.players"
    assert "scene" not in seen, "the live code reaches r6playbook.scene (game-world reading)"


def test_scene_reading_is_blocked_live(offline, tmp_path, monkeypatch):
    from r6playbook.scene import fight_scene
    monkeypatch.setenv(guard.LIVE_ENV, "1")
    with pytest.raises(LiveModeError, match="blocked while r6playbook live"):
        fight_scene(tmp_path / "x.mp4", [], [], model=object())


def test_scene_measures_on_a_synthetic_depth_map():
    import numpy as np
    from r6playbook.scene import measures
    h, w = 720, 1280
    d = np.full((h, w), 0.9, np.float32)            # a near wall on the left...
    d[:, w // 2:] = 0.05                             # ...and open space on the right: one hard edge
    m = measures(d)
    assert m["angles"] == 1 and m["centre_angles"] == 1
    assert 0.3 < m["open_share"] < 0.7 and 0.3 < m["near_share"] < 0.7
