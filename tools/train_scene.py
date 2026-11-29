"""Train the scene model (YOLO segmentation: walls, openings, shields, cover) on labelled frames
(scene plan step 5). Recordings-only model: see r6playbook/guard.py.

    python tools/train_scene.py                      # datasets/scene_yolo -> r6playbook/models/scene.pt
    python tools/train_scene.py --model r6playbook/models/scene.pt   # continue after more labels

Left-right flips are on here (the world has no text, unlike the HUD); the HUD was blurred in
the frames. Runs at idle priority so the game comes first.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "datasets" / "scene_yolo" / "scene.yaml"))
    ap.add_argument("--model", default="yolo11s-seg.pt")
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--imgsz", type=int, default=1280)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--workers", type=int, default=2)
    a = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from r6playbook.priority import lower
    lower("idle")
    from ultralytics import YOLO
    model = YOLO(a.model)
    model.train(data=a.data, epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=0, workers=a.workers,
                project=str(ROOT / "runs"), name="scene", exist_ok=True, patience=25, fliplr=0.5,
                mosaic=0.5, scale=0.3, degrees=0.0, plots=True)
    dest = ROOT / "r6playbook" / "models" / "scene.pt"
    shutil.copy(ROOT / "runs" / "scene" / "weights" / "best.pt", dest)
    m = YOLO(str(dest)).val(data=a.data, imgsz=a.imgsz, device=0, plots=False)
    for i, ap50 in zip(m.seg.ap_class_index, m.seg.ap50):
        print(f"  {m.names[int(i)]:18} mask mAP50 {ap50:.2f}")
    print(f"-> {dest}")


if __name__ == "__main__":
    main()
