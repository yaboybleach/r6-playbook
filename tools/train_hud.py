"""Train the HUD element detector (YOLO) on the auto-labelled set from build_hud_dataset.py.

    python tools/train_hud.py                       # datasets/hud -> r6playbook/models/hud.pt
    python tools/train_hud.py --epochs 80 --model yolo11s.pt

HUD text is small, so training is at the full 1280 px width. No left-right flips (mirrored
text and HUD positions would teach the wrong thing); mild scale/shift so the model doesn't
depend on the exact HUD position of one layout. The best weights are copied to
r6playbook/models/hud.pt (local only, not in git) and the validation scores are printed per class.
"""
from __future__ import annotations

import argparse
import sys
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "datasets" / "hud" / "hud.yaml"))
    ap.add_argument("--model", default="yolo11n.pt", help="starting weights (yolo11n.pt small/fast, yolo11s.pt more accurate)")
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--imgsz", type=int, default=1280)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--name", default="hud")
    ap.add_argument("--workers", type=int, default=2,
                    help="data loading processes (each loads PyTorch: on Windows 4 can exhaust committed memory)")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from r6playbook.priority import lower
    lower("idle")                   # only spare CPU/GPU time: the game comes first
    from ultralytics import YOLO
    model = YOLO(a.model)
    model.train(data=a.data, epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=0, workers=a.workers,
                project=str(ROOT / "runs"), name=a.name, exist_ok=True, patience=15,
                fliplr=0.0, flipud=0.0, mosaic=0.5, scale=0.25, translate=0.05, degrees=0.0, plots=True)
    best = ROOT / "runs" / a.name / "weights" / "best.pt"
    dest = ROOT / "r6playbook" / "models" / "hud.pt"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(best, dest)
    metrics = YOLO(str(dest)).val(data=a.data, imgsz=a.imgsz, device=0, plots=False)
    names = metrics.names
    print("\nper class on the validation video (mAP50):")
    for i, ap50 in zip(metrics.box.ap_class_index, metrics.box.ap50):
        print(f"  {names[int(i)]:24} {ap50:.2f}")
    print(f"overall mAP50 {metrics.box.map50:.3f}, mAP50-95 {metrics.box.map:.3f} -> {dest}")


if __name__ == "__main__":
    main()
