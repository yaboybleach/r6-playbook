"""Learn a map's room names from footage.

Reads the callout on every sampled frame, cleans the floor prefix, groups near-identical
reads and prints each group with its most common spelling. Groups seen at least
--min-count times are written as candidates you can review and add to r6playbook/maps/<map>.txt.

    python tools/learn_callouts.py clubhouse clip1.mp4 clip2.mp4 [--fps 2] [--write]
    python tools/learn_callouts.py clubhouse --index out/recordings.json --minutes 4

With --index (from tools/survey_recordings.py), every recording of that map is used, from
the first operator-select screen for --minutes (round 1: prep drone phase and action).

--write appends new names to r6playbook/maps/<map>.txt (existing names are kept; review the
file afterwards, since a read that's wrong in the same way twice can still slip through).
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from r6playbook import ocr
from r6playbook.callouts import MAP_DIR, PREFIX_RE, clean, consensus, full_similarity, load_rooms
from r6playbook.calibrate import detect_layout
from r6playbook.detectors import read_callout
from r6playbook.layout import load_layout
from r6playbook.source import VideoSource

GROUP_SCORE = 0.8
MIN_EXACT = 2  # reads that must spell a NEW name exactly
CACHE_DIR = Path("out/callout_cache")  # raw OCR reads per recording window


def collect(video: str, layout_name: str | None, fps: float, start: float = 0.0,
            end: float | None = None) -> Counter:
    span = f" {start:.0f}-{end:.0f}s" if end is not None else ""
    cache = CACHE_DIR / f"{Path(video).stem}_{start:.0f}_{end or 0:.0f}_{fps:g}_{layout_name or 'auto'}.json"
    if cache.exists():
        reads = Counter(json.loads(cache.read_text(encoding="utf-8")))
        print(f"{video}{span}: {sum(reads.values())} reads (cached)")
        return reads
    src = VideoSource(video, fps, start, end)
    layout = load_layout(layout_name) if layout_name else detect_layout(src.sample(12))[0]
    reads = Counter()
    for _, f in src:
        for raw in read_callout(f, layout):
            c = clean(raw)
            if PREFIX_RE.match(c) and len(c) > 5:
                reads[c] += 1
    print(f"{video}{span}: {sum(reads.values())} reads ({layout.name})")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(reads), encoding="utf-8")
    return reads


def group(reads: Counter) -> list[tuple[str, int, bool, Counter]]:
    """Group near-identical reads (most frequent spelling first), then build each group's
    name by word-level voting with spell correction. Groups that end up with the same name
    are merged. Returns (name, total count, confirmed, variant counts), most seen first."""
    groups: list[list] = []
    for s, n in reads.most_common():
        for g in groups:
            # only group reads on the same floor: "1F Central Stairs" and "2F Central Stairs"
            # differ by one character but are different callouts
            if s.split()[0] == g[0].split()[0] and full_similarity(s, g[0]) >= GROUP_SCORE:
                g[1][s] = n
                break
        else:
            groups.append([s, Counter({s: n})])
    merged: dict[str, list] = {}
    for _, variants in groups:
        name, ok = consensus(dict(variants))
        if not name:
            continue
        m = merged.setdefault(name, [name, 0, ok, Counter()])
        m[1] += sum(variants.values())
        m[3].update(variants)
    return sorted((tuple(m) for m in merged.values()), key=lambda g: -g[1])


def exact_reads(name: str, variants: Counter) -> int:
    """How many reads spelled the name exactly (after cleaning). A name built only from
    spell-corrected garbage ("EXT Seni Area" -> "EXT Garden Area") has none."""
    return sum(n for v, n in variants.items() if clean(v) == name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("map")
    ap.add_argument("videos", nargs="*")
    ap.add_argument("--index", help="recordings index from tools/survey_recordings.py")
    ap.add_argument("--frames", nargs="*", default=[],
                    help="frames CSVs from earlier scans: reuse their callout reads (no OCR)")
    ap.add_argument("--minutes", type=float, default=4.0, help="window per recording with --index")
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--layout")
    ap.add_argument("--min-count", type=int, default=3)
    ap.add_argument("--write", action="store_true",
                    help="append NEW names (all words confirmed) to r6playbook/maps/<map>.txt")
    a = ap.parse_args()
    if not ocr.AVAILABLE:
        raise SystemExit("tesseract is needed")

    jobs = [(v, 0.0, None) for v in a.videos]
    if a.index:
        for e in json.loads(Path(a.index).read_text(encoding="utf-8")):
            if e.get("map") == a.map:
                t0 = e["map_seen_s"] or 0.0
                jobs.append((e["path"], t0, t0 + a.minutes * 60))
    if not jobs and not a.frames:
        raise SystemExit(f"no recordings for {a.map}")
    reads = Counter()
    for fpath in a.frames:
        with open(fpath, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                if r.get("lineup"):      # the lineup screen's objective line, not a callout
                    continue
                for raw in (r.get("callout_raw") or "").split("|"):
                    c = clean(raw)
                    if raw and PREFIX_RE.match(c) and len(c) > 5:
                        reads[c] += 1
        print(f"{fpath}: {sum(reads.values())} reads so far (from scan)")
    for v, t0, t1 in jobs:
        reads += collect(v, a.layout, a.fps, t0, t1)
    known = load_rooms(a.map)
    new = []
    print(f"\n{'count':>5}  name  [status]  (most common raw reads)")
    for name, n, ok, variants in group(reads):
        if any(full_similarity(name, k) >= 0.95 for k in known):
            tag = "known"
        elif n < a.min_count:
            tag = "rare"
        else:
            tag = "NEW" if ok and exact_reads(name, variants) >= MIN_EXACT else "CHECK"
        raw = [v for v, _ in variants.most_common(4) if v != name]
        print(f"{n:5}  {name}  [{tag}]" + (f"  ({', '.join(raw)})" if raw else ""))
        if tag == "NEW":
            new.append(name)
    print("\nNEW = every word known and spelled exactly by at least 2 reads; CHECK = an unknown word, "
          "or a name only spell correction produced (look at it; add real words to "
          "r6playbook/maps/_words.txt); rare = seen < --min-count times")

    if a.write and new:
        path = MAP_DIR / f"{a.map}.txt"
        fresh = not path.exists() or path.stat().st_size == 0
        with open(path, "a", encoding="utf-8") as f:
            if fresh:
                f.write(f"# {a.map}: room callouts as printed in game, learned from footage\n")
            for name in new:
                f.write(name + "\n")
        print(f"added {len(new)} names to {path}")


if __name__ == "__main__":
    main()
