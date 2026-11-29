"""Player detection step 1: frames where players are likely on screen, ready for boxing.

    python tools/sample_player_frames.py out/batch out/demo out/match_0325 --out datasets/players --val bank_nov25

Per analysed recording (<prefix>_fights.csv, _events.csv, _frames.csv, the video in _meta.json):
- every fight: from FIGHT_BEFORE s before it starts to FIGHT_AFTER s after, every STEP s, on foot
  (not on a drone or camera, own HUD showing);
- every "Kill" pop-up: KILL_OFFSETS s before it. The enemy you killed is near your crosshair
  there, which gives a free draft box (tools/labelling/prelabel_players.py);
- every "Enemy Identified" pop-up: you just pinged an enemy, so one is usually in view.
Near-duplicate frames are skipped (32x18 thumbnail). Unlike the scene frames the HUD is NOT
blurred: the detector will see real frames with the HUD on them.

One whole recording is kept aside for testing (--val, a substring of its name): the model is
measured on a match it never saw. Writes images/<split>/*.jpg and manifest.csv (recording,
time, why the frame was picked, map, side, fight).

Game-world frames: recordings only (r6playbook.guard).
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

FIGHT_BEFORE, FIGHT_AFTER, STEP = 3.0, 1.0, 0.5
KILL_OFFSETS = (0.5, 0.25)          # s before the Kill pop-up: the enemy is still standing
SPOT_OFFSETS = (0.25,)              # s before "Enemy Identified"
DUPLICATE = 5.0                     # mean thumbnail difference (0-255) below this = same view


def recordings(folders):
    """(prefix, video, map) for every analysed recording; a recording split into matches
    (_m1, _m2) is read through its parts."""
    for folder in folders:
        for fights in sorted(Path(folder).glob("*_fights.csv")):
            prefix = str(fights)[:-len("_fights.csv")]
            if Path(prefix + "_m1_fights.csv").exists() or prefix.endswith("live"):
                continue
            meta = Path(prefix + "_meta.json")
            info = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
            if info.get("video") and Path(info["video"]).exists() and Path(prefix + "_events.csv").exists():
                yield prefix, info["video"], info.get("map") or "unknown"


def frames_csv(prefix: str) -> Path:
    f = Path(prefix + "_frames.csv")
    return f if f.exists() else Path(prefix.rsplit("_m", 1)[0] + "_frames.csv")


def wanted_times(prefix: str) -> list[tuple[float, str, str, str]]:
    """(time, why, fight number, side) in time order."""
    out = []
    for f in csv.DictReader(open(prefix + "_fights.csv", encoding="utf-8")):
        start = float(f["start_s"])
        for t in np.arange(start - FIGHT_BEFORE, start + FIGHT_AFTER + 0.01, STEP):
            out.append((round(float(t), 2), "fight", f.get("fight", ""), f.get("side", "")))
    for e in csv.DictReader(open(prefix + "_events.csv", encoding="utf-8")):
        if e["event"] != "popup":
            continue
        t = float(e["video_s"])
        if e["detail"] == "Kill":
            out += [(round(t - d, 2), "kill", "", "") for d in KILL_OFFSETS]
        elif e["detail"] == "Enemy Identified":
            out += [(round(t - d, 2), "spotted", "", "") for d in SPOT_OFFSETS]
    # one entry per time; a kill frame keeps its reason (it gets the crosshair draft box)
    rank = {"kill": 0, "spotted": 1, "fight": 2}
    best: dict = {}
    for t, why, fight, side in out:
        if t not in best or rank[why] < rank[best[t][0]]:
            best[t] = (why, fight, side)
    return [(t, *best[t]) for t in sorted(best)]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default="datasets/players")
    ap.add_argument("--val", default="3-12-29", help="part of the recording name kept for testing")
    a = ap.parse_args(argv)
    from r6playbook.guard import require_recording
    from r6playbook.priority import lower
    lower("idle")
    out = Path(a.out)
    manifest = []
    for prefix, video, map_name in recordings(a.folders):
        require_recording(video)
        split = "val" if a.val in Path(video).stem else "train"
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        rows = [(float(r["video_s"]), r.get("drone_view"), bool(r.get("health")))
                for r in csv.DictReader(open(frames_csv(prefix), encoding="utf-8"))]
        ts = [t for t, _, _ in rows]
        cap = FrameReader(video)
        last_thumb = None
        n = 0
        for t, why, fight, side in wanted_times(prefix):
            i = bisect.bisect_right(ts, t) - 1
            if i < 0 or rows[i][1] in ("1", 1) or not rows[i][2]:
                continue                        # on a drone/camera, or no own HUD (dead, menu)
            frame = cap.at(t)
            ok = frame is not None
            if not ok:
                continue
            thumb = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (32, 18)).astype(float)
            if why == "fight" and last_thumb is not None and np.abs(thumb - last_thumb).mean() < DUPLICATE:
                continue
            last_thumb = thumb
            name = f"{Path(video).stem.replace(' ', '_')}_{t:08.2f}.jpg"
            cv2.imwrite(str(out / "images" / split / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
            manifest.append({"image": f"images/{split}/{name}", "recording": Path(prefix).name, "video_s": t,
                             "why": why, "fight": fight, "side": side, "map": map_name})
            n += 1
        cap.close()
        print(f"{Path(prefix).name} ({map_name}, {split}): {n} frames", flush=True)
    with open(out / "manifest.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(manifest[0]))
        w.writeheader()
        w.writerows(manifest)
    print(f"{len(manifest)} frames -> {out}")


if __name__ == "__main__":
    main()
