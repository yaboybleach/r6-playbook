"""Train the player detector (YOLO) on the boxes from Label Studio (docs/player_labelling.md).

    python tools/labelling/ls_to_yolo_det.py export.json --out datasets/players_yolo
    python tools/train_players.py                   # -> r6playbook/models/players.pt

Pretraining on a public set first (tools/fetch_roboflow.py), then fine-tuning on ours:

    python tools/train_players.py --data datasets/public/<set>/data_abs.yaml --imgsz 640 --name players_pre --no-install
    python tools/train_players.py --model runs/players_pre/weights/best.pt --name players_ft

Distant enemies are a few pixels tall, so training is at the full 1280 px width. Left-right
flips are on (a player is a player either way round); mild scale and shift. The best weights
are copied to r6playbook/models/players.pt (local only, not in git) and the scores on the held-out
match are printed per class.

Recordings only: the model is used by r6playbook.players, which refuses in a live process
(r6playbook/guard.py). Training runs at idle priority.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "datasets" / "players_yolo" / "players.yaml"))
    ap.add_argument("--model", default="yolo11n.pt", help="starting weights (yolo11n.pt is on disk; yolo11s.pt is more accurate)")
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--imgsz", type=int, default=1280)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--name", default="players")
    ap.add_argument("--workers", type=int, default=0, help="image loader processes (0: in this one; more crashed on Windows)")
    ap.add_argument("--mosaic", type=float, default=0.0,
                    help="share of training images tiled 2x2 (shrinks the already small players; off by default)")
    ap.add_argument("--scale", type=float, default=0.2, help="random zoom range")
    ap.add_argument("--patience", type=int, default=30, help="stop after this many epochs without improvement")
    ap.add_argument("--hours", type=float, default=0, help="stop after this long (0: no limit)")
    ap.add_argument("--no-install", action="store_true",
                    help="keep the result in runs/<name> only (a pretraining stage: don't replace players.pt)")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from r6playbook.priority import lower
    lower("idle")
    from ultralytics import YOLO
    model = YOLO(a.model)
    model.train(data=a.data, epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=0, workers=a.workers,
                project=str(ROOT / "runs"), name=a.name, exist_ok=True, patience=a.patience,
                fliplr=0.5, flipud=0.0, mosaic=a.mosaic, scale=a.scale, translate=0.05, degrees=0.0, plots=True,
                **({"time": a.hours} if a.hours else {}))
    best = ROOT / "runs" / a.name / "weights" / "best.pt"
    dest = best if a.no_install else ROOT / "r6playbook" / "models" / "players.pt"
    if not a.no_install:
        shutil.copy(best, dest)
    metrics = YOLO(str(dest)).val(data=a.data, imgsz=a.imgsz, device=0, plots=False)
    names = metrics.names
    print("\nper class on the held-out match (mAP50):")
    for i, ap50 in zip(metrics.box.ap_class_index, metrics.box.ap50):
        print(f"  {names[int(i)]:10} {ap50:.2f}")
    print(f"overall mAP50 {metrics.box.map50:.3f}, mAP50-95 {metrics.box.map:.3f} -> {dest}")


if __name__ == "__main__":
    main()
