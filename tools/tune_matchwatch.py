"""Check the recorder's match watcher on recordings that were already scanned.

    python tools/tune_matchwatch.py out/batch out/demo out/match_0325 out/recorded [--step 2] [--device cpu]

For each scanned recording: looks at a frame every --step s with the same check the recorder
makes live (the HUD model finds the enemy roster: r6playbook.capture.matchwatch.HudProbe), runs
the MatchTracker over those looks, and prints the matches it would cut next to the rounds the
scan found (the first and last time the clock or health showed, per match). Reads saved files
only: nothing looks at the screen.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def scanned(folders):
    for folder in folders:
        for f in sorted(Path(folder).glob("*_frames.csv")):
            prefix = str(f)[:-len("_frames.csv")]
            if re.search(r"_m\d+$", Path(prefix).name) or Path(prefix).name.startswith("live"):
                continue
            meta = Path(prefix + "_meta.json")
            if meta.exists():
                v = json.loads(meta.read_text(encoding="utf-8")).get("video")
                if v and Path(v).exists():
                    yield prefix, v


def scan_matches(prefix: str) -> list[tuple[float, float]]:
    """(first, last) in-round HUD time per match the scan found (_m1, _m2 parts, or the whole)."""
    parts = sorted(Path(prefix).parent.glob(Path(prefix).name + "_m*_fights.csv"))
    rows = list(csv.DictReader(open(prefix + "_frames.csv", encoding="utf-8")))
    hud = [float(r["video_s"]) for r in rows if r.get("clock_s") or r.get("health")]
    if not parts:
        return [(hud[0], hud[-1])] if hud else []
    out = []
    for p in parts:
        fights = list(csv.DictReader(open(p, encoding="utf-8")))
        if fights:
            lo, hi = float(fights[0]["start_s"]), float(fights[-1]["end_s"])
            inside = [t for t in hud if lo - 400 <= t <= hi + 120]
            out.append((min(inside, default=lo), max(inside, default=hi)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--step", type=float, default=2.0)
    ap.add_argument("--device", default="cpu")
    a = ap.parse_args(argv)
    from r6playbook.capture.matchwatch import MatchTracker, ROSTER_CONF, ROSTER_MIN
    from r6playbook.hud_model import HudModel
    from r6playbook.priority import lower
    lower("idle")
    model = HudModel(device=a.device)
    spent = []
    for prefix, video in scanned(a.folders):
        cap = cv2.VideoCapture(video)
        fps = cap.get(cv2.CAP_PROP_FPS) or 60
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        tracker = MatchTracker()
        events, looks = [], 0
        i, step = 0, max(1, round(a.step * fps))
        while i < n:
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, frame = cap.read()
            if not ok:
                break
            if frame.shape[1] > 1280:
                frame = cv2.resize(frame, (1280, round(frame.shape[0] * 1280 / frame.shape[1])))
            t0 = time.perf_counter()
            dets = model.detect(frame)
            spent.append(time.perf_counter() - t0)
            hud = sum(1 for name, c, _ in dets if name.startswith("enemy_") and c >= ROSTER_CONF) >= ROSTER_MIN
            events += tracker.update(i / fps, hud)
            looks += 1
            i += step
        events += tracker.close(n / fps)
        cut = [(round(e[1]), round(e[2])) for e in events if e[0] == "end"]
        print(f"{Path(prefix).name}: {looks} looks")
        print(f"   watcher's matches (first HUD, last HUD): {cut}")
        print(f"   scan's matches:                         {[(round(x), round(y)) for x, y in scan_matches(prefix)]}")
    if spent:
        spent.sort()
        print(f"HUD check: median {1000 * spent[len(spent) // 2]:.0f} ms a look on {a.device}")


if __name__ == "__main__":
    main()
