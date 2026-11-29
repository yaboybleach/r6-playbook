"""Wait until a labelling batch is done in Label Studio, then rebuild the dataset and train.

Reads Label Studio's database read-only (tools/labelling/ls_db_export.py) every few minutes; the
batch is done when every task whose image is in the batch's folder has been submitted (or
skipped). Then: the export is saved, the YOLO dataset rebuilt, and the detector fine-tuned from
the pretrained weights until it stops improving (or the time cap). The new weights replace
players.pt only if they score better than the current model on the held-out frames. Never
trains while Siege is running: it waits for the game to close first.

    python tools/train_when_labelled.py --batch datasets/players/batch4
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "labelling"))


def siege_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq RainbowSix*"], capture_output=True, text=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return "RainbowSix" in out


def progress(project: str, batch: str) -> tuple[int, int, list]:
    from ls_db_export import export
    tasks = export(project)
    mine = [t for t in tasks if batch in t["data"].get("image", "").replace("\\", "/")]
    done = sum(1 for t in mine if t["annotations"])
    return done, len(mine), tasks


def score(weights: str, data: str) -> float:
    from ultralytics import YOLO
    return float(YOLO(weights).val(data=data, imgsz=1280, device=0, plots=False, verbose=False).box.map50)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default="datasets/players/batch4")
    ap.add_argument("--project", default="Players")
    ap.add_argument("--every", type=float, default=300, help="seconds between checks")
    ap.add_argument("--start", default=str(ROOT / "runs" / "players_pre" / "weights" / "best.pt"))
    ap.add_argument("--name", default="players_ft5")
    ap.add_argument("--hours", type=float, default=1.5)
    ap.add_argument("--patience", type=int, default=30)
    a = ap.parse_args(argv)
    batch = Path(a.batch).as_posix().strip("/")
    last = None
    while True:
        done, total, tasks = progress(a.project, batch)
        if (done, total) != last:
            print(f"{time.strftime('%H:%M')} {done}/{total} of {batch} labelled", flush=True)
            last = (done, total)
        if total and done >= total:
            break
        time.sleep(a.every)
    while siege_running():
        print(f"{time.strftime('%H:%M')} Siege is running: waiting to train", flush=True)
        time.sleep(a.every)
    import json
    exp = ROOT / "datasets" / "players" / "export.json"
    if exp.exists():
        shutil.copy(exp, exp.with_suffix(".before_" + Path(batch).name + ".json"))
    exp.write_text(json.dumps(tasks, indent=1), encoding="utf-8")
    py = sys.executable
    subprocess.run([py, str(ROOT / "tools" / "labelling" / "ls_to_yolo_det.py"), str(exp),
                    "--out", str(ROOT / "datasets" / "players_yolo")], check=True, cwd=ROOT)
    data = str(ROOT / "datasets" / "players_yolo" / "players.yaml")
    print(f"{time.strftime('%H:%M')} training (stops when stalled {a.patience} epochs, cap {a.hours} h)", flush=True)
    subprocess.run([py, str(ROOT / "tools" / "train_players.py"), "--model", a.start, "--name", a.name,
                    "--epochs", "400", "--patience", str(a.patience), "--hours", str(a.hours), "--no-install"],
                   check=True, cwd=ROOT)
    new = ROOT / "runs" / a.name / "weights" / "best.pt"
    cur = ROOT / "r6playbook" / "models" / "players.pt"
    s_new, s_cur = score(str(new), data), score(str(cur), data)
    print(f"held-out mAP50: new {s_new:.3f}, current {s_cur:.3f}")
    n = 1 + max([int(p.stem.split("_v")[-1]) for p in cur.parent.glob("players_v*.pt")], default=0)
    shutil.copy(new, cur.parent / f"players_v{n}.pt")
    if s_new > s_cur:
        shutil.copy(new, cur)
        print(f"installed as players.pt (also players_v{n}.pt)")
    else:
        print(f"kept the current model; the new one is players_v{n}.pt")


if __name__ == "__main__":
    main()
