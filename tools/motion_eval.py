"""Score r6playbook.motion against moments the player labelled (Kanal, 11-21 23:21 recording).

    python tools/motion_eval.py "<path to the Kanal recording>"

Times are the video file's seconds (the player's timestamps run ~1 s ahead of the file). Every
0.125 s in a window is classified (smoothed) and compared with the label: 'moving' vs anything
else. The thresholds in r6playbook/motion.py were tuned on these same windows, so new labelled
moments are the real test: add them here.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r6playbook.layout import load_layout  # noqa: E402
from r6playbook.motion import estimate, smooth  # noqa: E402
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)

LABELS = [  # (label, start s, end s, player's note)
    ("moving", 1335.0, 1337.0, "22:15 swing, vault onto a desk, then ADS and kill Sentry"),
    ("moving", 1048.5, 1050.0, "17:29 running towards the open breach, then ADS"),
    ("moving", 1043.0, 1044.75, "17:23 sprinting (seen on the frames)"),
    ("turning", 1355.0, 1357.0, "22:35 standing still, turning left to right"),
    ("turning", 716.5, 718.5, "11:57 standing mostly still, only turning the aim"),
    ("still", 1045.0, 1048.0, "17:25 holding scoped (seen on the frames)"),
    ("still", 463.0, 465.5, "7:43 prone and completely still during a Lion scan"),
    ("still", 540.5, 542.5, "9:01 Anna's POV, completely still holding a doorway"),
]


def main(argv=None):
    argv = argv or sys.argv[1:]
    layout = load_layout(argv[1] if len(argv) > 1 else "3x2_stretched")
    cap = FrameReader(argv[0])

    def frame(t):
        return cap.at(t)

    ok = n = 0
    for label, a, b, note in LABELS:
        st = smooth([estimate(frame(t), frame(t + 0.1), layout).state for t in np.arange(a, b, 0.125)])
        clear = [x for x in st if x != "unclear"]
        good = sum((x == "moving") == (label == "moving") for x in clear)
        ok, n = ok + good, n + len(clear)
        print(f"{label:8} {good:>2}/{len(clear):<2} {dict(Counter(st))}  {note}")
    print(f"moving vs not: {ok}/{n} samples ({ok / max(1, n):.0%})")


if __name__ == "__main__":
    main()
