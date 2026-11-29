"""Prototype: motion timeline around every fight of a scan, plus reference moments.

    python tools/motion_probe.py out/kanal_full match.mp4 [--layout 3x2_stretched]

For each sample time t (every --step s from --before s before a fight to its end) it compares
the frames at t and t + --gap and classifies them (r6playbook.motion, smoothed): '.' still,
'~' turning, 'M' moving, '?' unclear, 'd' on a drone, '|' where the fight starts.
The 2 s before the fight's first signal are summed up as held / moved / mixed.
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

from r6playbook.layout import load_layout  # noqa: E402
from r6playbook.motion import estimate, smooth  # noqa: E402
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)


def frame_at(cap, t):
    f = cap.at(t)
    ok = f is not None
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
    ap.add_argument("--step", type=float, default=0.125)
    ap.add_argument("--gap", type=float, default=0.1)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    layout = load_layout(a.layout)
    cap = FrameReader(a.video)
    frames = list(csv.DictReader(open(a.prefix + "_frames.csv", encoding="utf-8")))
    fights = list(csv.DictReader(open(a.prefix + "_fights.csv", encoding="utf-8")))
    drone = {round(float(r["video_s"]), 2) for r in frames if r["drone_view"] == "1"}
    out = []

    def near_drone(t):
        return any(abs(t - d) <= 0.5 for d in drone)

    sym = {"still": ".", "turning": "~", "moving": "M", "unclear": "?", "drone": "d"}
    for f in fights:
        s0, s1 = float(f["start_s"]), float(f["end_s"])
        ts = [round(float(t), 3) for t in np.arange(s0 - a.before, s1 + a.step / 2, a.step)]
        raw = []
        for t in ts:
            m = None if near_drone(t) else probe(cap, layout, t, a.gap)
            raw.append("drone" if near_drone(t) else (m.state if m else "unclear"))
            if m:
                out.append({"set": f"fight{f['fight']}", "t": t, "rel": round(t - s0, 3), **m.as_dict()})
        st = smooth(raw)
        pre = [x for t, x in zip(ts, st) if s0 - 2.0 <= t < s0 and x not in ("unclear", "drone")]
        share = sum(x == "moving" for x in pre) / len(pre) if pre else None
        lead = ("?" if share is None else "held" if share < 0.3 else "moved" if share > 0.6 else "mixed")
        line = "".join(("|" if i and ts[i - 1] < s0 <= t else "") + sym[x] for i, (t, x) in enumerate(zip(ts, st)))
        print(f"#{f['fight']:>2} R{f['round']} {f['side']:7} {f['room'][:24]:24} {f['outcome']:10} "
              f"first={f['initiated']:7} lead-in={lead:5} | {line}")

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
