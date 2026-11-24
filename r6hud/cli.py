"""Command line: r6hud scan | overlay | layouts."""
from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

import cv2

from . import detectors as d
from . import ocr
from .calibrate import detect_layout
from .events import build, detect_side
from .layout import available_layouts, load_layout
from .source import VideoSource


def read_frame(frame, layout, use_ocr: bool) -> dict:
    r = {"enemies": d.read_roster(frame, layout, "enemy"),
         "drone_view": int(d.is_drone_view(frame, layout))}
    if use_ocr:
        r.update(clock_s=d.read_clock(frame, layout), callout=d.read_callout(frame, layout),
                 unique=d.read_counter(frame, layout, "unique"),
                 row_upper=d.read_counter(frame, layout, "row_upper"),
                 row_lower=d.read_counter(frame, layout, "row_lower"),
                 death=d.read_death(frame, layout), popups="|".join(d.read_popups(frame, layout)))
    return r


def write_csv(path: Path, rows: list[dict]):
    with open(path, "w", newline="", encoding="utf-8") as f:
        if rows:
            keys = list(dict.fromkeys(k for r in rows for k in r))
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)


def cmd_scan(a):
    src = VideoSource(a.video, a.fps, a.start, a.end)
    if a.layout:
        layout = load_layout(a.layout)
    else:
        layout, scores = detect_layout(src.sample(12))
        print("layout scores:", ", ".join(f"{k}={v:g}" for k, v in scores.items()))
    use_ocr = ocr.AVAILABLE and not a.no_ocr
    if not use_ocr:
        print("OCR off (" + ("--no-ocr" if a.no_ocr else "tesseract not found") +
              "): only roster and drone view are read.")
    print(f"layout: {layout.name}  video: {src.width}x{src.height} @ {src.video_fps:g} fps")

    rows, t0 = [], time.time()
    for t, frame in src:
        rows.append({"video_s": t, **read_frame(frame, layout, use_ocr)})
    side = a.side or detect_side(rows)
    rows, events = build(rows, side)
    out = Path(a.out)
    write_csv(out.with_name(out.name + "_frames.csv"), rows)
    write_csv(out.with_name(out.name + "_events.csv"), events)
    dt = time.time() - t0
    print(f"side: {side or 'unknown'}  {len(rows)} frames in {dt:.1f}s "
          f"({dt / max(1, len(rows)):.2f}s/frame), {len(events)} events -> {out}_frames.csv, {out}_events.csv")


def cmd_overlay(a):
    """Draw every region of a layout on an image or a video frame, to check a profile by eye."""
    p = Path(a.input)
    if p.suffix.lower() in (".mp4", ".mkv", ".mov", ".avi"):
        cap = cv2.VideoCapture(str(p))
        cap.set(cv2.CAP_PROP_POS_MSEC, a.at * 1000)
        ok, frame = cap.read()
        if not ok:
            sys.exit("could not read a frame at that time")
    else:
        frame = cv2.imread(str(p))
        if frame is None:
            sys.exit(f"could not read image: {p}")
    layout = load_layout(a.layout) if a.layout else detect_layout([(0, frame)])[0]
    h, w = frame.shape[:2]
    for name in layout.elements:
        x0, y0, x1, y1 = layout.box(name, w, h)
        cv2.rectangle(frame, (x0, y0), (x1, y1), (0, 255, 0), 1)
        cv2.putText(frame, name, (x0, max(10, y0 - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 0), 1)
    for side, col in (("enemy", (255, 0, 255)), ("own", (255, 255, 0))):
        for b in layout.slots(side, w, h):
            cv2.rectangle(frame, b[:2], b[2:], col, 1)
    roster = d.read_roster(frame, layout, "enemy")
    cv2.imwrite(a.out, frame)
    print(f"layout {layout.name}, enemy roster {roster} -> {a.out}")


def cmd_layouts(a):
    for n in available_layouts():
        lay = load_layout(n)
        print(f"{n:16} stretch={lay.stretch:g} inset=({lay.inset_x:g}, {lay.inset_y:g}) "
              f"scale={lay.scale:g}  {lay.description}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="r6hud", description="Rainbow Six Siege HUD reader")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="read the HUD from a video and write frames/events CSVs")
    s.add_argument("video")
    s.add_argument("--out", default="out/hud", help="output prefix (default out/hud)")
    s.add_argument("--fps", type=float, default=2.0, help="samples per second (default 2)")
    s.add_argument("--start", type=float, default=0.0, help="start time in seconds")
    s.add_argument("--end", type=float, default=None, help="end time in seconds")
    s.add_argument("--layout", choices=available_layouts(), help="HUD profile (default: auto-detect)")
    s.add_argument("--side", choices=["attack", "defense"], help="override attack/defense detection")
    s.add_argument("--no-ocr", action="store_true", help="skip OCR (fast: roster + drone view only)")
    s.set_defaults(func=cmd_scan)

    o = sub.add_parser("overlay", help="draw a layout's regions on an image or video frame")
    o.add_argument("input")
    o.add_argument("--out", default="overlay.png")
    o.add_argument("--at", type=float, default=0.0, help="video time in seconds")
    o.add_argument("--layout", choices=available_layouts(), help="HUD profile (default: auto-detect)")
    o.set_defaults(func=cmd_overlay)

    sub.add_parser("layouts", help="list HUD profiles").set_defaults(func=cmd_layouts)
    a = ap.parse_args(argv)
    if getattr(a, "out", None) and a.cmd == "scan":
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    a.func(a)


if __name__ == "__main__":
    main()
