"""Index a folder of recordings: HUD layout, resolution, length, map and when the map is
first shown (the first operator-select screen). Writes out/recordings.json.

    python tools/survey_recordings.py "E:/.../Rainbow 6 Siege" [--scan-minutes 6]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import cv2

from r6playbook.calibrate import detect_layout
from r6playbook.detectors import read_map_name
from r6playbook.source import VideoSource


def find_map(path: str, layout, minutes: float, step: float = 3.0):
    """First (time, map) where the operator-select screen shows a readable map name."""
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    t = 0.0
    try:
        while t < minutes * 60:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
            ok, f = cap.read()
            if not ok:
                break
            m = read_map_name(f, layout)
            if m:
                return t, m
            t += step
    finally:
        cap.release()
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--scan-minutes", type=float, default=6.0)
    ap.add_argument("--out", default="out/recordings.json")
    a = ap.parse_args()

    files = sorted(Path(a.folder).rglob("*.mp4"), key=os.path.getmtime)
    index = []
    for p in files:
        src = VideoSource(str(p), 1)
        try:
            layout, _ = detect_layout(src.sample(16))
            lname = layout.name
        except RuntimeError:
            layout, lname = None, None
        t, m = find_map(str(p), layout, a.scan_minutes) if layout else (None, None)
        entry = {"path": str(p), "minutes": round(src.duration / 60, 1),
                 "resolution": f"{src.width}x{src.height}", "fps": round(src.video_fps),
                 "layout": lname, "map": m, "map_seen_s": t}
        index.append(entry)
        print(f"{p.name:46} {entry['minutes']:5} min {entry['resolution']:>9} {lname or '?':14} "
              f"map={m or '?'}" + (f" @ {t:.0f}s" if t is not None else ""))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(index, indent=1), encoding="utf-8")
    print("wrote", a.out)


if __name__ == "__main__":
    main()
