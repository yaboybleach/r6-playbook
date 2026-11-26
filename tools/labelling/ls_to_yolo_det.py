"""Label Studio export (JSON, boxes) -> a YOLO detection dataset for the player detector.

    python tools/labelling/ls_to_yolo_det.py export.json [more.json] --out datasets/players_yolo

Each submitted frame becomes images/<split>/<name>.jpg + labels/<split>/<name>.txt with one
line per box: "class x_centre y_centre width height" (0..1). A submitted frame with no boxes is
kept with an empty label file: "no player here" teaches the model too. Frames marked "skip",
cancelled, or never submitted are left out. The split follows the folder the image came from
(val = the held-out match). Writes players.yaml for tools/train_players.py.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

CLASSES = ["enemy", "teammate", "body"]


def image_path(task: dict, project: Path) -> Path:
    url = task["data"]["image"]
    q = parse_qs(urlparse(url).query).get("d")
    return project / q[0] if q else project / url.lstrip("/")


def boxes(task: dict) -> list | None:
    """YOLO lines for the latest submitted annotation, None when the frame is left out."""
    anns = [a for a in task.get("annotations", []) if not a.get("was_cancelled")]
    if not anns:
        return None
    res = max(anns, key=lambda a: a.get("updated_at") or a.get("created_at") or "").get("result", [])
    if any(r.get("type") == "choices" and "skip" in r["value"].get("choices", []) for r in res):
        return None
    lines = []
    for r in res:
        if r.get("type") != "rectanglelabels":
            continue
        v = r["value"]
        label = v["rectanglelabels"][0]
        if label not in CLASSES or v["width"] <= 0 or v["height"] <= 0:
            continue
        x0, y0 = max(0.0, v["x"]), max(0.0, v["y"])
        x1, y1 = min(100.0, v["x"] + v["width"]), min(100.0, v["y"] + v["height"])
        lines.append(f"{CLASSES.index(label)} {(x0 + x1) / 200:.5f} {(y0 + y1) / 200:.5f} "
                     f"{(x1 - x0) / 100:.5f} {(y1 - y0) / 100:.5f}")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("exports", nargs="+")
    ap.add_argument("--out", default="datasets/players_yolo")
    ap.add_argument("--project", default=".")
    a = ap.parse_args(argv)
    project = Path(a.project).resolve()
    out = Path(a.out)
    seen: dict = {}
    for e in a.exports:                         # a later export wins for the same frame
        for task in json.loads(Path(e).read_text(encoding="utf-8")):
            seen[task["data"]["image"]] = task
    count = {"train": [0, 0], "val": [0, 0]}
    per_class = [0] * len(CLASSES)
    for task in seen.values():
        lines = boxes(task)
        if lines is None:
            continue
        src = image_path(task, project)
        split = "val" if "/val/" in str(src).replace("\\", "/") else "train"
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)
        shutil.copy(src, out / "images" / split / src.name)
        (out / "labels" / split / (src.stem + ".txt")).write_text("\n".join(lines), encoding="utf-8")
        count[split][0] += 1
        count[split][1] += len(lines)
        for ln in lines:
            per_class[int(ln.split()[0])] += 1
    (out / "players.yaml").write_text(f"path: {out.resolve().as_posix()}\ntrain: images/train\nval: images/val\nnames:\n"
                                      + "".join(f"  {i}: {c}\n" for i, c in enumerate(CLASSES)), encoding="utf-8")
    print(f"train {count['train'][0]} frames / {count['train'][1]} boxes, val {count['val'][0]} / {count['val'][1]}; "
          + ", ".join(f"{c} {n}" for c, n in zip(CLASSES, per_class)) + f" -> {out}")


if __name__ == "__main__":
    sys.exit(main())
