"""Build clock digit templates (r6playbook/templates/clock.npz) from footage.

Labelling is automatic: the round clock ticks down one second per second of video, so after
tesseract reads a handful of frames we fit clock = floor(offset - t) and use it to label
every frame, including the ones tesseract can't read. Each clip must be one continuous
stretch of a single phase (no cuts, no prep->action boundary).

    python tools/build_digit_templates.py clipA.mp4 clipB.mp4 [--layout 16x9] [--fps 5]
    python tools/build_digit_templates.py clipA.mp4 --test clipB.mp4   # train on A, test on B
"""
from __future__ import annotations

import argparse
import math
from collections import defaultdict

import numpy as np

from r6playbook import ocr
from r6playbook.calibrate import detect_layout
from r6playbook.detectors import read_clock_ocr as read_clock  # labels must come from tesseract
from r6playbook.digits import TEMPLATE_DIR, cell, classify, split_clock
from r6playbook.layout import crop, load_layout
from r6playbook.source import VideoSource


def fit_offset(reads: list[tuple[float, int]]) -> tuple[float, int]:
    """Offset o maximising how many tesseract reads satisfy read == floor(o - t)."""
    if not reads:
        raise SystemExit("no tesseract clock reads to fit against")
    lo = min(c + t for t, c in reads) - 1
    hi = max(c + t for t, c in reads) + 1
    best = max(np.arange(lo, hi, 0.02),
               key=lambda o: sum(math.floor(o - t + 1e-9) == c for t, c in reads))
    return float(best), sum(math.floor(best - t + 1e-9) == c for t, c in reads)


def labelled_cells(video: str, layout_name: str | None, fps: float):
    src = VideoSource(video, fps)
    layout = load_layout(layout_name) if layout_name else detect_layout(src.sample(12))[0]
    frames = list(src)
    reads = []
    for t, f in frames[::3]:  # tesseract on a subset is enough for the fit
        c = read_clock(f, layout)
        if c is not None:
            reads.append((t, c))
    o, ok = fit_offset(reads)
    print(f"{video}: layout {layout.name}, offset {o:.2f} fits {ok}/{len(reads)} tesseract reads")
    out = []
    for t, f in frames:
        h, w = f.shape[:2]
        found = split_clock(crop(f, layout.box("clock", w, h)), layout.stretch)
        if not found:
            continue
        # Skip frames near a tick: the fitted offset is only good to a fraction of a second,
        # and a mislabelled frame there would teach the template the neighbouring digit.
        frac = (o - t) % 1
        if frac < 0.25 or frac > 0.75:
            continue
        label = math.floor(o - t + 1e-9)
        m, s = divmod(label, 60)
        mask, digits = found
        for g, d in zip(digits, (m, s // 10, s % 10)):
            out.append((d, cell(mask, g, layout.stretch)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--test", nargs="*", default=[], help="videos to evaluate on (not used for training)")
    ap.add_argument("--layout")
    ap.add_argument("--fps", type=float, default=5.0)
    ap.add_argument("--out", default=str(TEMPLATE_DIR / "clock.npz"))
    a = ap.parse_args()
    if not ocr.AVAILABLE:
        raise SystemExit("tesseract is needed to label the training clips")

    groups = defaultdict(list)
    for v in a.videos:
        for d, c in labelled_cells(v, a.layout, a.fps):
            groups[d].append(c)
    templates = {d: np.mean(cs, axis=0) for d, cs in groups.items()}
    print("samples per digit:", {d: len(groups[d]) for d in sorted(groups)})
    missing = sorted(set(range(10)) - set(templates))
    if missing:
        print("WARNING: no samples for digits", missing)

    def evaluate(cells, name):
        right = sum(classify(c, templates)[0] == d for d, c in cells)
        wrong = [(d, classify(c, templates)[0]) for d, c in cells if classify(c, templates)[0] != d]
        print(f"{name}: {right}/{len(cells)} digits correct" + (f", errors (true, read): {wrong[:10]}" if wrong else ""))

    evaluate([(d, c) for d, cs in groups.items() for c in cs], "training set")
    for v in a.test:
        evaluate(labelled_cells(v, a.layout, a.fps), f"test {v}")

    TEMPLATE_DIR.mkdir(exist_ok=True)
    np.savez_compressed(a.out, **{str(d): t.astype(np.float32) for d, t in templates.items()})
    print("saved", a.out)


if __name__ == "__main__":
    main()
