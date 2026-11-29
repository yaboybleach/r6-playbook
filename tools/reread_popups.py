"""Re-read the score pop-ups of an existing scan after the pop-up reader or its box changed.

Only frames near a pop-up the scan already saw (within --pad s) are re-read, because a change
to the reader changes what a pop-up says, not whether there is one.

    python tools/reread_popups.py out/kanal_full match.mp4 [--layout 3x2_stretched]
then
    r6playbook analyze out/kanal_full
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r6playbook import detectors as d  # noqa: E402
from r6playbook.calibrate import detect_layout  # noqa: E402
from r6playbook.cli import load_frames, write_csv  # noqa: E402
from r6playbook.layout import load_layout  # noqa: E402
from r6playbook.source import VideoSource  # noqa: E402
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("prefix")
    ap.add_argument("video")
    ap.add_argument("--layout")
    ap.add_argument("--pad", type=float, default=1.0)
    a = ap.parse_args(argv)
    path = Path(a.prefix + "_frames.csv")
    rows = load_frames(path)
    layout = load_layout(a.layout) if a.layout else detect_layout(VideoSource(a.video).sample(12))[0]
    seen = [r["video_s"] for r in rows if r.get("popups")]
    todo = [r for r in rows if any(abs(r["video_s"] - t) <= a.pad for t in seen)]
    cap = FrameReader(a.video)
    changed = 0
    for r in todo:
        frame = cap.at(r["video_s"])
        ok = frame is not None
        if not ok:
            continue
        new = "|".join(d.read_popups(frame, layout))
        changed += new != (r.get("popups") or "")
        r["popups"] = new
    cap.close()
    write_csv(path, rows)
    print(f"re-read {len(todo)} frames near pop-ups, {changed} changed -> {path}")


if __name__ == "__main__":
    main()
