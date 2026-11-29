"""Scene plan step 3 (docs/plan_scene_model.md): frames around fights, ready for labelling.

    python tools/sample_scene_frames.py out/batch out/demo out/match_0325 --out datasets/scene --val-map chalet

For every analysed recording (<prefix>_fights.csv, <prefix>_frames.csv, the video in
<prefix>_meta.json), takes on-foot frames from 5 s before each fight to 1 s after it (one a
second), skips near-duplicates (a quick 32x18 thumbnail comparison), and blurs the HUD
(round header, bottom HUD, pop-ups, kill feed) so labels are about the world, not the
overlay. One whole map goes to 'val' (--val-map) to test on a map the model never saw.
Writes images/<split>/*.jpg and manifest.csv (recording, time, fight, map, side, room).

Game-world frames: recordings only (r6playbook.guard).
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BEFORE, AFTER, STEP = 5.0, 1.0, 1.0
DUPLICATE = 6.0          # mean thumbnail difference (0-255) below this = the same view
HUD_BANDS = [(0.0, 0.0, 1.0, 0.12), (0.0, 0.80, 1.0, 1.0)]     # x0, y0, x1, y1: header, bottom HUD
HUD_BOXES = ("popups", "killfeed")


def hide_hud(frame, layout) -> None:
    h, w = frame.shape[:2]
    boxes = [(int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)) for x0, y0, x1, y1 in HUD_BANDS]
    for name in HUD_BOXES:
        try:
            boxes.append(layout.box(name, w, h))
        except KeyError:
            pass
    k = max(31, (h // 15) | 1)
    for x0, y0, x1, y1 in boxes:
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
        if x1 > x0 and y1 > y0:
            frame[y0:y1, x0:x1] = cv2.GaussianBlur(frame[y0:y1, x0:x1], (k, k), 0)


def recordings(folders):
    for folder in folders:
        for fights in sorted(Path(folder).glob("*_fights.csv")):
            prefix = str(fights)[:-len("_fights.csv")]
            if Path(prefix + "_m1_fights.csv").exists():
                continue
            meta = Path(prefix + "_meta.json")
            info = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
            frames = Path(prefix + "_frames.csv")
            if not frames.exists():
                frames = Path(prefix.rsplit("_m", 1)[0] + "_frames.csv")
            if info.get("video") and Path(info["video"]).exists() and frames.exists():
                yield prefix, fights, frames, info["video"], info.get("map") or "unknown"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default="datasets/scene")
    ap.add_argument("--val-map", default="chalet")
    ap.add_argument("--layout", default="3x2_stretched")
    a = ap.parse_args(argv)
    from r6playbook.guard import require_recording
    from r6playbook.layout import load_layout
    from r6playbook.priority import lower
    lower("idle")
    layout = load_layout(a.layout)
    out = Path(a.out)
    manifest = []
    for prefix, fights_csv, frames_csv, video, map_name in recordings(a.folders):
        require_recording(video)
        split = "val" if map_name == a.val_map else "train"
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        # (time, on a drone/camera, health showing): health showing = alive, own HUD up (not the
        # scoreboard, the death screen or a menu)
        rows = [(float(r["video_s"]), r.get("drone_view"), bool(r.get("health")))
                for r in csv.DictReader(open(frames_csv, encoding="utf-8"))]
        ts = [t for t, _, _ in rows]
        import bisect
        fights = list(csv.DictReader(open(fights_csv, encoding="utf-8")))
        cap = FrameReader(video)
        last_thumb = None
        n = 0
        for f in fights:
            start = float(f["start_s"])
            for t in np.arange(start - BEFORE, start + AFTER + 0.01, STEP):
                i = bisect.bisect_right(ts, t) - 1
                if i < 0 or rows[i][1] in ("1", 1) or not rows[i][2]:
                    continue                    # on a drone/camera, or no HUD (scoreboard, dead)
                frame = cap.at(t)
                ok = frame is not None
                if not ok:
                    continue
                thumb = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (32, 18)).astype(float)
                if last_thumb is not None and np.abs(thumb - last_thumb).mean() < DUPLICATE:
                    continue
                last_thumb = thumb
                hide_hud(frame, layout)
                name = f"{Path(video).stem.replace(' ', '_')}_{t:08.2f}.jpg"
                cv2.imwrite(str(out / "images" / split / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
                manifest.append({"image": f"images/{split}/{name}", "recording": Path(prefix).name, "video_s": round(t, 2),
                                 "fight": f["fight"], "seconds_to_fight": round(t - start, 1), "map": map_name,
                                 "side": f["side"], "room": f["room"], "outcome": f["outcome"]})
                n += 1
        cap.close()
        print(f"{Path(prefix).name} ({map_name}, {split}): {n} frames")
    with open(out / "manifest.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(manifest[0]))
        w.writeheader()
        w.writerows(manifest)
    print(f"{len(manifest)} frames -> {out} (val = {a.val_map})")


if __name__ == "__main__":
    main()
