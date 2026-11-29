"""Label Studio tasks for the player frames (docs/player_labelling.md).

    python tools/labelling/make_player_tasks.py --first 200 --val 60            # batch 1, by hand
    python tools/labelling/make_player_tasks.py --first 600 --skip export.json --model r6playbook/models/players.pt

Writes datasets/players/labelstudio_tasks.json (or --name). Every kill and "Enemy Identified"
frame comes first (a player is most likely in view), then fight frames spread evenly over the
recordings, plus --val frames from the held-out test match. --skip leaves out frames already in a Label Studio export. --model adds the
detector's boxes as predictions, so the next batch only needs correcting; --rank puts the frames
it most likely sees a player in first. Frames are served by
Label Studio's local file storage: nothing is uploaded anywhere.

Recordings only (r6playbook.guard): these are frames saved from recordings, never the live screen.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAMES = ("enemy", "teammate", "body")
DRAFT_CONF = 0.3
RANK_CONF = 0.05        # --rank: the model's best guess per frame, however unsure, orders the batch
EMPTY_EVERY = 5         # --rank: 1 in 5 of the batch is a frame the model saw no one in (its misses)


def labelled(exports: list[str]) -> set[str]:
    """Image file names already in Label Studio exports."""
    done = set()
    for e in exports:
        for t in json.loads(Path(e).read_text(encoding="utf-8")):
            done.add(Path(t["data"]["image"].split("?d=")[-1]).name)
    return done


def pick(rows: list[dict], n: int) -> list[dict]:
    first = [r for r in rows if r["why"].startswith(("kill", "death")) or r["why"] == "spotted"]   # "kill -0.50s": sample_kill_frames
    rest = defaultdict(list)
    for r in rows:
        if r["why"] == "fight":
            rest[r["recording"]].append(r)
    picked, i = first[:n], 0
    while len(picked) < n and any(rest.values()):          # round-robin over recordings
        for rec in list(rest):
            if rest[rec] and len(picked) < n:
                picked.append(rest[rec].pop((i * 7) % len(rest[rec])))
        i += 1
    return picked


def ranked(model, root: Path, rows: list[dict]) -> list[dict]:
    """Frames ordered by how sure the model is that a player is in them, with a frame it saw no one
    in after every EMPTY_EVERY - 1 (so its misses get labelled too)."""
    best = {}
    for r in rows:
        res = model(str(root / r["image"]), imgsz=1280, conf=RANK_CONF, verbose=False)[0]
        best[r["image"]] = max(res.boxes.conf.tolist(), default=0.0)
    seen = sorted((r for r in rows if best[r["image"]] >= DRAFT_CONF), key=lambda r: -best[r["image"]])
    none = sorted((r for r in rows if best[r["image"]] < DRAFT_CONF), key=lambda r: -best[r["image"]])
    out = []
    while seen or none:
        for _ in range(EMPTY_EVERY - 1):
            if seen:
                out.append(seen.pop(0))
        if none:
            out.append(none.pop(0))
    print(f"ranked: {sum(best[r['image']] >= DRAFT_CONF for r in rows)} of {len(rows)} frames with a likely player")
    return out


def predictions(model, path: Path) -> list[dict]:
    res = model(str(path), imgsz=1280, conf=DRAFT_CONF, verbose=False)[0]
    h, w = res.orig_shape
    out = []
    for (x0, y0, x1, y1), c, k in zip(res.boxes.xyxy.tolist(), res.boxes.conf.tolist(), res.boxes.cls.tolist()):
        out.append({"from_name": "label", "to_name": "image", "type": "rectanglelabels", "score": round(c, 3),
                    "original_width": w, "original_height": h, "image_rotation": 0,
                    "value": {"x": x0 / w * 100, "y": y0 / h * 100, "width": (x1 - x0) / w * 100,
                              "height": (y1 - y0) / h * 100, "rotation": 0,
                              "rectanglelabels": [model.names[int(k)]]}})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default="datasets/players")
    ap.add_argument("--first", type=int, default=250, help="how many frames in this batch")
    ap.add_argument("--val", type=int, default=60, help="frames from the held-out match, to measure the model")
    ap.add_argument("--skip", nargs="*", default=[], help="Label Studio exports whose frames are done")
    ap.add_argument("--model", help="detector weights: its boxes become draft predictions")
    ap.add_argument("--rank", action="store_true",
                    help="with --model: frames the model most likely sees a player in come first (1 in "
                         f"{EMPTY_EVERY} is one it saw no one in, to catch its misses)")
    ap.add_argument("--name", default="labelstudio_tasks.json")
    a = ap.parse_args(argv)
    root = Path(a.folder).resolve()
    done = labelled(a.skip)
    rows = [r for r in csv.DictReader(open(root / "manifest.csv", encoding="utf-8"))
            if Path(r["image"]).name not in done]
    train = [r for r in rows if "/train/" in r["image"]]
    val = [r for r in rows if "/val/" in r["image"]]
    model = None
    if a.model:
        sys.path.insert(0, str(ROOT))
        from r6playbook.priority import lower
        lower("below_normal")
        from ultralytics import YOLO
        model = YOLO(a.model)
    if a.rank and model is not None:
        train = ranked(model, root, train)
        picked = train[:a.first] + pick(val, a.val)
    else:
        picked = pick(train, a.first) + pick(val, a.val)
    tasks = []
    for r in picked:
        rel = (root / r["image"]).relative_to(ROOT)
        t = {"data": {"image": "/data/local-files/?d=" + str(rel).replace("\\", "/"),
                      **{k: r[k] for k in ("recording", "video_s", "why", "map", "side", "fight")}}}
        if model is not None:
            t["predictions"] = [{"model_version": Path(a.model).name, "result": predictions(model, root / r["image"])}]
        tasks.append(t)
    out = root / a.name
    out.write_text(json.dumps(tasks, indent=1), encoding="utf-8")
    kinds = defaultdict(int)
    for r in picked:
        kinds[r["why"]] += 1
    print(f"{len(tasks)} tasks ({dict(kinds)}; {min(a.val, len(val))} from the test match), "
          f"{len(rows) - len(picked)} frames left -> {out}")


if __name__ == "__main__":
    main()
