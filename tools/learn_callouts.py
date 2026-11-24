"""Learn a map's room names from footage.

Reads the callout on every sampled frame, cleans the floor prefix, groups near-identical
reads and prints each group with its most common spelling. Groups seen at least
--min-count times are written as candidates you can review and add to r6hud/maps/<map>.txt.

    python tools/learn_callouts.py clubhouse clip1.mp4 clip2.mp4 [--fps 2] [--write]

--write appends new names to r6hud/maps/<map>.txt (existing names are kept; review the
file afterwards, since a read that's wrong in the same way twice can still slip through).
"""
from __future__ import annotations

import argparse
from collections import Counter

from r6hud import ocr
from r6hud.callouts import MAP_DIR, PREFIX_RE, clean, full_similarity, load_rooms
from r6hud.calibrate import detect_layout
from r6hud.detectors import is_drone_view, read_callout
from r6hud.layout import load_layout
from r6hud.source import VideoSource

GROUP_SCORE = 0.8


def collect(video: str, layout_name: str | None, fps: float) -> Counter:
    src = VideoSource(video, fps)
    layout = load_layout(layout_name) if layout_name else detect_layout(src.sample(12))[0]
    reads = Counter()
    for _, f in src:
        for raw in read_callout(f, layout):
            c = clean(raw)
            if PREFIX_RE.match(c) and len(c) > 5:
                reads[c] += 1
    print(f"{video}: {sum(reads.values())} reads ({layout.name})")
    return reads


def group(reads: Counter) -> list[tuple[str, int, list[str]]]:
    """Greedy grouping, most frequent spelling first; a read joins the first group whose
    leading spelling it resembles. Returns (spelling, total count, variants)."""
    groups: list[list] = []
    for s, n in reads.most_common():
        for g in groups:
            if full_similarity(s, g[0]) >= GROUP_SCORE:
                g[1] += n
                g[2].append(s)
                break
        else:
            groups.append([s, n, [s]])
    return sorted(((g[0], g[1], g[2]) for g in groups), key=lambda g: -g[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("map")
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--layout")
    ap.add_argument("--min-count", type=int, default=2)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    if not ocr.AVAILABLE:
        raise SystemExit("tesseract is needed")

    reads = Counter()
    for v in a.videos:
        reads += collect(v, a.layout, a.fps)
    known = load_rooms(a.map)
    new = []
    print(f"\n{'count':>5}  name  (variants)")
    for name, n, variants in group(reads):
        tag = "known" if any(full_similarity(name, k) >= GROUP_SCORE for k in known) else (
            "NEW" if n >= a.min_count else "rare")
        others = [v for v in variants if v != name][:4]
        print(f"{n:5}  {name}  [{tag}]" + (f"  ({', '.join(others)})" if others else ""))
        if tag == "NEW":
            new.append(name)

    if a.write and new:
        MAP_DIR.mkdir(exist_ok=True)
        path = MAP_DIR / f"{a.map}.txt"
        with open(path, "a", encoding="utf-8") as f:
            if not path.exists() or path.stat().st_size == 0:
                f.write(f"# {a.map}: room callouts as printed in game, learned from footage\n")
            for name in new:
                f.write(name + "\n")
        print(f"\nadded {len(new)} names to {path}")


if __name__ == "__main__":
    main()
