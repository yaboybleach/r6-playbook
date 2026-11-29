"""Player detection: frames from the moment of each kill, found to the frame.

The first sampler (tools/sample_player_frames.py) took frames a fixed time before each Kill
pop-up as the scan saw it. The scan reads the HUD a few times a second, so that time can be up
to half a second late, and half its frames showed no one. Its fight-window and "Enemy
Identified" frames were almost all empty (1 of 53 had a player).

Here, around each Kill pop-up the scan found, every other frame of the last KILL_SEARCH s is
read with the HUD model to find the first frame the new Kill pop-up shows: that's the shot. The
frames OFFSETS before it show the enemy you shot, at your crosshair. Frames on a drone or
camera, or with the death card, are left out.

    python tools/sample_kill_frames.py out/batch out/recorded out/match_0325 out/kanal_full --out datasets/players/kills

Writes images/<split>/*.jpg and manifest.csv in the same form as sample_player_frames.py, so
tools/labelling/make_player_tasks.py makes the Label Studio tasks from it. Recordings only
(r6playbook.guard): the game world is never read live.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

KILL_SEARCH = 1.2                   # s before the scan's pop-up time to look for its first frame
OFFSETS = (0.50, 0.75, 1.00)        # s before the side pop-up: it shows ~0.4 s after the kill (the +N at the crosshair)
EVERY = 2                           # read every 2nd frame (~33 ms at 60 fps)
DUPLICATE = 4.0                     # mean thumbnail difference below this = the same view


def kill_times(prefix: str) -> list[float]:
    out = []
    for e in csv.DictReader(open(prefix + "_events.csv", encoding="utf-8")):
        if e["event"] == "popup" and e["detail"] == "Kill":
            out.append(float(e["video_s"]))
    return sorted(out)


def window(container, stream, t0: float, t1: float):
    """(time, BGR frame) for every frame from t0 to t1."""
    container.seek(int(max(0.0, t0) / stream.time_base), stream=stream)
    for f in container.decode(stream):
        if f.time is None or f.time < t0:
            continue
        if f.time > t1:
            break
        yield f.time, f.to_ndarray(format="bgr24")


def onset(model, frames: list[tuple[float, np.ndarray]]) -> float | None:
    """The time of the first frame where one more Kill pop-up shows than at the start."""
    kills = lambda fr: model.read(fr)["popups"].split("|").count("Kill")
    if not frames:
        return None
    base = kills(frames[0][1])
    prev_t = frames[0][0]
    for i in range(EVERY, len(frames), EVERY):
        t, fr = frames[i]
        if kills(fr) > base:
            # refine between the last frame without it and this one
            for t2, fr2 in frames[i - EVERY + 1:i]:
                if kills(fr2) > base:
                    return t2
            return t
        prev_t = t
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default="datasets/players/kills")   # inside the Player project's file storage
    ap.add_argument("--val", default="3-12-29", help="part of the recording name kept for testing")
    a = ap.parse_args(argv)
    import av
    from r6playbook.guard import require_recording
    from r6playbook.hud_model import HudModel
    from r6playbook.priority import lower
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from sample_player_frames import recordings
    lower("below_normal")
    model = HudModel()
    out = Path(a.out)
    manifest, found, missed = [], 0, 0
    for prefix, video, map_name in recordings(a.folders):
        require_recording(video)
        split = "val" if a.val in Path(video).stem else "train"
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        n = 0
        last_thumb = None
        with av.open(video) as c:
            st = c.streams.video[0]
            for t in kill_times(prefix):
                frames = list(window(c, st, t - KILL_SEARCH - max(OFFSETS), t + 0.05))
                if not frames:
                    continue
                t_pop = onset(model, [f for f in frames if f[0] >= t - KILL_SEARCH])
                if t_pop is None:
                    missed += 1
                    continue
                found += 1
                for d in OFFSETS:
                    want = t_pop - d
                    ft, fr = min(frames, key=lambda f: abs(f[0] - want))
                    r = model.read(fr)
                    if r["drone_view"] or r["death_card"]:
                        continue
                    thumb = cv2.resize(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY), (32, 18)).astype(float)
                    if last_thumb is not None and np.abs(thumb - last_thumb).mean() < DUPLICATE:
                        continue
                    last_thumb = thumb
                    name = f"{Path(video).stem.replace(' ', '_')}_{ft:08.2f}.jpg"
                    cv2.imwrite(str(out / "images" / split / name), fr, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    manifest.append({"image": f"images/{split}/{name}", "recording": Path(prefix).name,
                                     "video_s": round(ft, 2), "why": f"kill -{d:.2f}s", "fight": "", "side": "",
                                     "map": map_name})
                    n += 1
        print(f"{Path(prefix).name} ({map_name}, {split}): {n} frames", flush=True)
    with open(out / "manifest.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(manifest[0]))
        w.writeheader()
        w.writerows(manifest)
    print(f"{found} kills found to the frame, {missed} not found; {len(manifest)} frames -> {out}")


if __name__ == "__main__":
    main()
