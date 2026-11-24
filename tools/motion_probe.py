"""Prototype: motion timeline around every fight of a scan, plus reference moments.

    python tools/motion_probe.py out/kanal_full match.mp4 [--layout 3x2_stretched]

For each sample time t (every --step s from --before s before a fight to its end) it compares
the frames at t and t + --gap and classifies still / active (r6hud.motion): '.' still,
'~' active, '?' unclear, 'd' on a drone.
Reference sets to check the thresholds against:
  doorways   on-foot room changes (the player walked from one room to another): should be moving
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r6hud.layout import load_layout  # noqa: E402
from r6hud.motion import estimate  # noqa: E402


def frame_at(cap, t):
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, f = cap.read()
    return f if ok else None


def probe(cap, layout, t, gap):
    a, b = frame_at(cap, t), frame_at(cap, t + gap)
    if a is None or b is None:
        return None
    return estimate(a, b, layout)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("prefix")
    ap.add_argument("video")
    ap.add_argument("--layout", default="3x2_stretched")
    ap.add_argument("--before", type=float, default=5.0)
    ap.add_argument("--step", type=float, default=0.25)
    ap.add_argument("--gap", type=float, default=0.1)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    layout = load_layout(a.layout)
    cap = cv2.VideoCapture(a.video)
    frames = list(csv.DictReader(open(a.prefix + "_frames.csv", encoding="utf-8")))
    fights = list(csv.DictReader(open(a.prefix + "_fights.csv", encoding="utf-8")))
    drone = {round(float(r["video_s"]), 2) for r in frames if r["drone_view"] == "1"}
    out = []

    def near_drone(t):
        return any(abs(t - d) <= 0.5 for d in drone)

    for f in fights:
        s0, s1 = float(f["start_s"]), float(f["end_s"])
        line = []
        for t in np.arange(s0 - a.before, s1 + a.step / 2, a.step):
            t = round(float(t), 2)
            if near_drone(t):
                line.append("d")
                continue
            m = probe(cap, layout, t, a.gap)
            if m is None:
                continue
            out.append({"set": f"fight{f['fight']}", "t": t, "rel": round(t - s0, 2), **m.as_dict()})
            line.append({"still": ".", "active": "~", "unclear": "?"}[m.state])
        print(f"#{f['fight']:>2} R{f['round']} {f['side']:7} {f['room'][:26]:26} {f['outcome']:10} "
              f"first={f['initiated']:7} moved_in={f['moved_in']:5} | {''.join(line)} |")

    # doorways: on-foot room changes
    prev, doors = None, []
    for r in frames:
        if r["drone_view"] == "1" or not r.get("room_stable"):
            continue
        if prev and r["room_stable"] != prev and r.get("phase") == "action":
            doors.append(float(r["video_s"]))
        prev = r["room_stable"]
    states = Counter()
    for t in doors:
        for dt in (-0.5, -0.25, 0.0):
            m = probe(cap, layout, t + dt, a.gap)
            if m:
                states[m.state] += 1
                out.append({"set": "doorway", "t": round(t + dt, 2), "rel": dt, **m.as_dict()})
    print(f"doorways ({len(doors)} room changes, 3 samples each): {dict(states)}")
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out[0]))
            w.writeheader()
            w.writerows(out)


if __name__ == "__main__":
    main()
