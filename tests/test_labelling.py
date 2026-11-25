"""Label Studio export -> YOLO segmentation labels (tools/labelling/ls_to_yolo_seg.py)."""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "labelling"))
from ls_to_yolo_seg import main  # noqa: E402


def test_polygons_become_yolo_lines(tmp_path):
    img = tmp_path / "datasets" / "scene" / "images" / "train" / "a.jpg"
    img.parent.mkdir(parents=True)
    cv2.imwrite(str(img), np.zeros((72, 128, 3), np.uint8))
    skip = tmp_path / "datasets" / "scene" / "images" / "val" / "b.jpg"
    skip.parent.mkdir(parents=True)
    cv2.imwrite(str(skip), np.zeros((72, 128, 3), np.uint8))
    export = [
        {"data": {"image": "/data/local-files/?d=datasets/scene/images/train/a.jpg"},
         "annotations": [{"result": [
             {"type": "polygonlabels", "value": {"polygonlabels": ["doorway"], "points": [[10, 20], [30, 20], [30, 80]]}},
             {"type": "polygonlabels", "value": {"polygonlabels": ["cover"], "points": [[50, 50], [60, 50], [60, 60], [50, 60]]}},
             {"type": "choices", "value": {"choices": ["ok"]}}]}]},
        {"data": {"image": "/data/local-files/?d=datasets/scene/images/val/b.jpg"},
         "annotations": [{"result": [{"type": "choices", "value": {"choices": ["skip: smoke/flash/blur"]}}]}]},
    ]
    (tmp_path / "export.json").write_text(json.dumps(export), encoding="utf-8")
    out = tmp_path / "yolo"
    main([str(tmp_path / "export.json"), "--out", str(out), "--project", str(tmp_path)])
    lines = (out / "labels" / "train" / "a.txt").read_text().splitlines()
    assert lines[0].startswith("3 0.10000 0.20000 0.30000 0.20000")         # doorway = class 3
    assert lines[1].startswith("7 ")                                          # cover = class 7
    assert not (out / "images" / "val" / "b.jpg").exists()                    # skipped
    assert "doorway" in (out / "scene.yaml").read_text()
