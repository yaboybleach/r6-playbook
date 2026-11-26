"""Player labelling tools: Label Studio export -> YOLO boxes, and the batch picker."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "labelling"))

import ls_to_yolo_det as det          # noqa: E402
import make_player_tasks as tasks     # noqa: E402


def box(label, x, y, w, h):
    return {"type": "rectanglelabels", "value": {"x": x, "y": y, "width": w, "height": h, "rectanglelabels": [label]}}


def test_boxes_become_yolo_lines():
    t = {"annotations": [{"result": [box("enemy", 10, 20, 10, 40), box("body", 95, 90, 10, 20)]}]}
    lines = det.boxes(t)
    assert lines[0] == "0 0.15000 0.40000 0.10000 0.40000"
    assert lines[1].startswith("2 0.97500 0.95000 0.05000 0.10000")      # clipped at the frame edge


def test_empty_frame_is_kept_skip_and_unlabelled_are_not():
    assert det.boxes({"annotations": [{"result": []}]}) == []               # "no player here"
    assert det.boxes({"annotations": []}) is None                           # never submitted
    assert det.boxes({"annotations": [{"result": [], "was_cancelled": True}]}) is None
    skip = {"type": "choices", "value": {"choices": ["skip"]}}
    assert det.boxes({"annotations": [{"result": [skip, box("enemy", 1, 1, 1, 1)]}]}) is None


def test_latest_annotation_wins():
    t = {"annotations": [{"updated_at": "2026-11-26T10:00", "result": [box("enemy", 0, 0, 10, 10)]},
                         {"updated_at": "2026-11-26T11:00", "result": [box("teammate", 0, 0, 10, 10)]}]}
    assert det.boxes(t)[0].startswith("1 ")


def test_picker_puts_kills_first_and_spreads_fights():
    rows = ([{"why": "fight", "recording": "a", "image": f"a{i}"} for i in range(10)]
            + [{"why": "fight", "recording": "b", "image": f"b{i}"} for i in range(10)]
            + [{"why": "kill", "recording": "b", "image": "k"}])
    got = tasks.pick(rows, 5)
    assert got[0]["image"] == "k"
    assert {r["recording"] for r in got[1:]} == {"a", "b"}
    assert len({r["image"] for r in got}) == 5


def test_skip_reads_exported_frame_names(tmp_path):
    e = tmp_path / "export.json"
    e.write_text(json.dumps([{"data": {"image": "/data/local-files/?d=datasets/players/images/train/x_1.jpg"}}]))
    assert tasks.labelled([str(e)]) == {"x_1.jpg"}
