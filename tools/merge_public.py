"""Merge public Roboflow sets into one pretraining set with our classes (enemy, teammate, body).

Each set's classes are mapped by name; anything not mapped (heads, markers) is dropped. Images are
hard-linked (same drive, no extra space), labels rewritten. Images left with no boxes are kept:
they teach "nobody here".

    python tools/merge_public.py            # -> datasets/public/merged_players/data.yaml
"""
from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "datasets" / "public"
OURS = ["enemy", "teammate", "body"]
SETS = {   # set folder -> {its class name: ours}
    "r6-siege-all-in-one-jdimc-v9": {"enemy": "enemy", "ally": "teammate"},
    "r6-f0i2u-v2": {"Enemy": "enemy", "Ally": "teammate"},
}


def merge(sets: dict, out: Path) -> dict:
    if out.exists():
        shutil.rmtree(out)
    counts = {}
    for name, cmap in sets.items():
        src = PUBLIC / name
        names = yaml.safe_load((src / "data.yaml").read_text(encoding="utf-8"))["names"]
        names = list(names.values()) if isinstance(names, dict) else names
        idx = {i: OURS.index(cmap[n]) for i, n in enumerate(names) if n in cmap}
        for split, dest in (("train", "train"), ("valid", "val")):
            imgs = src / split / "images"
            if not imgs.is_dir():
                continue
            (out / "images" / dest).mkdir(parents=True, exist_ok=True)
            (out / "labels" / dest).mkdir(parents=True, exist_ok=True)
            for img in imgs.iterdir():
                stem = f"{name}__{img.stem}"
                target = out / "images" / dest / (stem + img.suffix)
                try:
                    os.link(img, target)
                except OSError:
                    shutil.copy2(img, target)
                lab = src / split / "labels" / (img.stem + ".txt")
                lines = []
                if lab.exists():
                    for ln in lab.read_text(encoding="utf-8").splitlines():
                        p = ln.split()
                        if len(p) == 5 and int(p[0]) in idx:      # boxes only (no polygons)
                            lines.append(" ".join([str(idx[int(p[0])])] + p[1:]))
                            counts[(dest, OURS[idx[int(p[0])]])] = counts.get((dest, OURS[idx[int(p[0])]]), 0) + 1
                (out / "labels" / dest / (stem + ".txt")).write_text("\n".join(lines), encoding="utf-8")
                counts[(dest, "images")] = counts.get((dest, "images"), 0) + 1
    (out / "data.yaml").write_text(yaml.safe_dump(
        {"path": str(out).replace("\\", "/"), "train": "images/train", "val": "images/val",
         "names": dict(enumerate(OURS))}, sort_keys=False), encoding="utf-8")
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(PUBLIC / "merged_players"))
    a = ap.parse_args(argv)
    for k, v in sorted(merge(SETS, Path(a.out)).items()):
        print(f"{k[0]:5} {k[1]:9} {v}")
    print("->", Path(a.out) / "data.yaml")


if __name__ == "__main__":
    main()
