"""Label Studio tasks for the sampled scene frames (scene plan step 4).

    python tools/labelling/make_scene_tasks.py datasets/scene --first 400

Writes datasets/scene/labelstudio_tasks.json: one task per image, served by Label Studio's
local file storage (set LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED=true and
LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT to the project folder; nothing is uploaded anywhere).
Takes an even spread over recordings and fights (--first N), so the first batch covers every
map. The labelling interface is tools/labelling/scene_label_config.xml.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?", default="datasets/scene")
    ap.add_argument("--first", type=int, default=400, help="how many images in this batch")
    ap.add_argument("--split", default="train")
    a = ap.parse_args(argv)
    root = Path(a.folder).resolve()
    rows = [r for r in csv.DictReader(open(root / "manifest.csv", encoding="utf-8")) if f"/{a.split}/" in r["image"]]
    by_rec = defaultdict(list)
    for r in rows:
        by_rec[r["recording"]].append(r)
    picked, i = [], 0
    while len(picked) < a.first and any(by_rec.values()):       # round-robin over recordings
        for rec in list(by_rec):
            if by_rec[rec]:
                picked.append(by_rec[rec].pop(i % len(by_rec[rec]) if by_rec[rec] else 0))
            if len(picked) >= a.first:
                break
        i += 7
    project = root.parents[1] if root.parent.name == "datasets" else root.parent
    tasks = [{"data": {"image": "/data/local-files/?d=" + str((root / r["image"]).relative_to(project)).replace("\\", "/"),
                       **{k: r[k] for k in ("recording", "video_s", "fight", "map", "side", "room", "outcome")}}}
             for r in picked]
    out = root / "labelstudio_tasks.json"
    out.write_text(json.dumps(tasks, indent=1), encoding="utf-8")
    maps = sorted({r["map"] for r in picked})
    print(f"{len(tasks)} tasks ({', '.join(maps)}) -> {out}")


if __name__ == "__main__":
    main()
