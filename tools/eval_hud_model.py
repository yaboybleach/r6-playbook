"""Compare the HUD model (r6playbook.hud_model) with the current reader on a scanned recording: how
often they agree per field, where they differ, and how long each takes per frame.

    python tools/eval_hud_model.py out/demo/villa_2026-11-24 --n 300

Uses the scan's frames CSV for the reader's values and the video named in its meta file. The
demo export is the model's validation video (never trained on), so it's the fair test.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import time
from collections import Counter
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r6playbook.detectors import is_planted, read_popups  # noqa: E402
from r6playbook.hud_model import HudModel  # noqa: E402
from r6playbook.layout import load_layout  # noqa: E402
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("prefix")
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--layout", default="3x2_stretched")
    ap.add_argument("--model", default=None)
    a = ap.parse_args(argv)
    from r6playbook.priority import lower
    lower("idle")
    rows = list(csv.DictReader(open(a.prefix + "_frames.csv", encoding="utf-8")))
    video = json.loads(Path(a.prefix + "_meta.json").read_text(encoding="utf-8"))["video"]
    layout = load_layout(a.layout)
    rng = random.Random(1)
    # half of the sample where the reader saw something, half at random
    busy = [r for r in rows if r.get("popups") or r.get("death") or r.get("drone_view") == "1"]
    sample = rng.sample(busy, min(len(busy), a.n // 2)) + rng.sample(rows, min(len(rows), a.n // 2))
    sample = sorted({r["video_s"]: r for r in sample}.values(), key=lambda r: float(r["video_s"]))
    model = HudModel(a.model) if a.model else HudModel()
    cap = FrameReader(video)
    agree, total, diffs = Counter(), Counter(), []
    t_model = t_reader = 0.0
    first = True
    for r in sample:
        frame = cap.at(float(r["video_s"]))
        ok = frame is not None
        if not ok:
            continue
        a0 = time.perf_counter()
        m = model.read(frame)
        dt = time.perf_counter() - a0
        if not first:                   # the first call loads the model onto the GPU
            t_model += dt
        first = False
        a0 = time.perf_counter()
        reader_pops = "|".join(read_popups(frame, layout))   # the OCR path the model would replace
        t_reader += time.perf_counter() - a0
        checks = {
            "popups": (m["popups"], reader_pops),
            "drone_view": (m["drone_view"], r.get("drone_view") == "1"),
            "death_card": (m["death_card"], bool(r.get("death"))),
            "planted": (m["planted"], is_planted(frame, layout)),
        }
        if r.get("clock_s") and len(r.get("enemies") or "") == 5:
            checks["enemies"] = (m["enemies"], r["enemies"])
        for k, (mv, rv) in checks.items():
            total[k] += 1
            if mv == rv:
                agree[k] += 1
            elif len(diffs) < 40:
                diffs.append(f"{float(r['video_s']):8.2f} {k}: model={mv!r} reader={rv!r}")
    n = max(1, len(sample) - 1)
    print(f"{len(sample)} frames of {Path(video).name}")
    for k in total:
        print(f"  {k:11} agree {agree[k]}/{total[k]} ({agree[k] / total[k]:.0%})")
    print(f"time per frame: model {t_model / n * 1000:.0f} ms (all HUD elements), "
          f"reader pop-up OCR alone {t_reader / len(sample) * 1000:.0f} ms")
    print("first differences:")
    for d in diffs:
        print("  " + d)


if __name__ == "__main__":
    main()
