"""Label Studio export (JSON, polygons) -> a YOLO segmentation dataset (scene plan step 5).

    python tools/labelling/ls_to_yolo_seg.py export.json --out datasets/scene_yolo

Each labelled image becomes images/<split>/<name>.jpg + labels/<split>/<name>.txt with one
line per outline: "class x1 y1 x2 y2 ..." (coordinates 0..1). Images marked "skip" are left
out. The split follows the folder the image came from (train / val = the held-out map).
Writes scene.yaml for tools/train_scene.py.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

CLASSES = ["wall", "soft_wall", "wall_hole", "doorway", "window", "hatch", "deployable_shield", "cover", "floor"]


def image_path(task: dict, project: Path) -> Path:
    url = task["data"]["image"]
    q = parse_qs(urlparse(url).query).get("d")
    return project / q[0] if q else project / url.lstrip("/")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("export")
    ap.add_argument("--out", default="datasets/scene_yolo")
    ap.add_argument("--project", default=".")
    a = ap.parse_args(argv)
    project = Path(a.project).resolve()
    out = Path(a.out)
    tasks = json.loads(Path(a.export).read_text(encoding="utf-8"))
    n_img = n_poly = skipped = 0
    for task in tasks:
        anns = [r for ann in task.get("annotations", []) for r in ann.get("result", [])]
        if any(r.get("type") == "choices" and any("skip" in c for c in r["value"].get("choices", [])) for r in anns):
            skipped += 1
            continue
        polys = [r for r in anns if r.get("type") == "polygonlabels"]
        if not polys:
            continue
        src = image_path(task, project)
        split = "val" if "/val/" in str(src).replace("\\", "/") else "train"
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)
        shutil.copy(src, out / "images" / split / src.name)
        lines = []
        for r in polys:
            label = r["value"]["polygonlabels"][0]
            if label not in CLASSES:
                continue
            pts = [f"{x / 100:.5f} {y / 100:.5f}" for x, y in r["value"]["points"]]   # LS uses percent
            if len(pts) >= 3:
                lines.append(f"{CLASSES.index(label)} " + " ".join(pts))
                n_poly += 1
        (out / "labels" / split / (src.stem + ".txt")).write_text("\n".join(lines), encoding="utf-8")
        n_img += 1
    (out / "scene.yaml").write_text(f"path: {out.resolve().as_posix()}\ntrain: images/train\nval: images/val\nnames:\n"
                                    + "".join(f"  {i}: {c}\n" for i, c in enumerate(CLASSES)), encoding="utf-8")
    print(f"{n_img} images, {n_poly} outlines ({skipped} skipped) -> {out}")


if __name__ == "__main__":
    sys.exit(main())
