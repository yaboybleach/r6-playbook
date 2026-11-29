"""Kill feed boxes per frame, for tracking entries over time (r6playbook.killfeed).

    python tools/killfeed_boxes.py out/match_0325/full [out/batch/...]

For every frame of the live round in <prefix>_frames.csv (clock, health or the planted defuser
showing), runs the HUD model and keeps its kill feed boxes. Writes <prefix>_killfeed.jsonl:
one line per frame, {"t": video_s, "kf": [[side, conf, x0, y0, x1, y1], ...]} with side 'E'
(an enemy died) or 'A' (someone on your team), coordinates as fractions of the frame.
Reads the video front to back (grab, decode only the frames needed): about 3 minutes for a
40-minute match on the GPU. HUD only, so nothing here reads the game world.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def live(r: dict) -> bool:
    return bool(r.get("clock_s") or r.get("health") or r.get("planted") in ("1", "True", "true"))


def run(prefix: str, model, log=print) -> Path:
    meta = json.loads(Path(prefix + "_meta.json").read_text(encoding="utf-8"))
    frames = Path(prefix + "_frames.csv")
    if not frames.exists():
        frames = Path(prefix.rsplit("_m", 1)[0] + "_frames.csv")
    times = sorted({float(r["video_s"]) for r in csv.DictReader(open(frames, encoding="utf-8")) if live(r)})
    out = Path(prefix + "_killfeed.jsonl")
    cap = cv2.VideoCapture(meta["video"])
    fps = cap.get(cv2.CAP_PROP_FPS) or 60
    want = iter(times)
    t_next = next(want, None)
    i = 0
    n = 0
    with open(out, "w", encoding="utf-8") as fh:
        while t_next is not None:
            if not cap.grab():
                break
            t = i / fps
            i += 1
            if t + 0.5 / fps < t_next:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            kf = [["E" if name == "kf_enemy_died" else "A", round(conf, 3),
                   round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)]
                  for name, conf, (x0, y0, x1, y1) in model.detect(frame) if name.startswith("kf_")]
            fh.write(json.dumps({"t": t_next, "kf": kf}) + "\n")
            n += 1
            t_next = next(want, None)
            while t_next is not None and t_next < t - 0.5 / fps:
                t_next = next(want, None)
    cap.release()
    log(f"{Path(prefix).name}: {n} frames -> {out}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("prefixes", nargs="+")
    a = ap.parse_args(argv)
    from r6playbook.hud_model import HudModel
    from r6playbook.priority import lower
    lower("below_normal")
    model = HudModel()
    for p in a.prefixes:
        run(p, model)


if __name__ == "__main__":
    main()
