"""Scan progress for the app's Scans tab: small JSON files a scan keeps up to date.

    r6playbook scan video.mp4 --out out/x --progress out/x_progress.json

The scan writes {"stage": ..., "done": n, "total": n} to that file. Each parallel reading part
writes its own file next to it (<file>.p0, <file>.p1, ...), so no two processes write the
same file. overall() turns them into one percentage. Writes are throttled (every WRITE_S) and
atomic (a temp file, then a rename), so a reader never sees half a file.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

WRITE_S = 1.0
# share of the whole scan each stage takes (roughly, from scan timings)
# (measured on a 24-min match: reading 62%, fight re-reads 12%, listening 18%)
STAGES = {"starting": (0.0, 0.03), "reading": (0.03, 0.65), "drones": (0.65, 0.67), "fights": (0.67, 0.79),
          "motion": (0.79, 0.81), "listening": (0.81, 0.98), "analysis": (0.98, 1.0)}
LABELS = {"starting": "starting", "reading": "reading the HUD", "drones": "checking drone views",
          "fights": "re-reading fights", "motion": "reading motion", "listening": "listening for callouts", "analysis": "scoring plays"}


def _write(path: str, data: dict) -> None:
    tmp = f"{path}.tmp{os.getpid()}"
    try:
        Path(tmp).write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass                                    # progress is a nicety: never fail a scan over it


class Progress:
    """Progress of one stage (or one reading part) into one file. path None: does nothing."""

    def __init__(self, path: str | None, stage: str = "starting", total: int = 0):
        self.path, self.stage, self.total, self.done = path, stage, total, 0
        self._last = 0.0
        self._flush()

    def set(self, stage: str, total: int = 0) -> None:
        self.stage, self.total, self.done = stage, total, 0
        self._flush()

    def step(self, n: int = 1) -> None:
        self.done += n
        if time.monotonic() - self._last >= WRITE_S:
            self._flush()

    def _flush(self) -> None:
        if self.path:
            self._last = time.monotonic()
            _write(self.path, {"stage": self.stage, "done": self.done, "total": self.total})


def part_path(path: str | None, i: int) -> str | None:
    return f"{path}.p{i}" if path else None


def overall(path: str) -> dict | None:
    """{'stage': label, 'percent': 0-100} from a scan's progress files, None if there are none."""
    p = Path(path)
    try:
        main = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    stage = main.get("stage", "starting")
    done, total = main.get("done", 0), main.get("total", 0)
    if stage == "reading":                      # the parallel parts carry the counts
        parts = []
        for f in p.parent.glob(p.name + ".p*"):
            if ".tmp" in f.name:
                continue
            try:
                parts.append(json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        if parts:
            done, total = sum(x.get("done", 0) for x in parts), sum(x.get("total", 0) for x in parts)
    lo, hi = STAGES.get(stage, (0.0, 1.0))
    frac = lo + (hi - lo) * (min(1.0, done / total) if total else 0.0)
    return {"stage": LABELS.get(stage, stage), "percent": round(100 * frac)}


def clear(path: str) -> None:
    p = Path(path)
    for f in [p, *p.parent.glob(p.name + ".p*")]:
        try:
            f.unlink()
        except OSError:
            pass


# ---- how long scans take: the Scans tab's ETA ----------------------------------------------------

DEFAULT_RATE = 0.3          # seconds of scanning per second of video, before this PC has timed a scan
TIMING = "_timing.json"     # next to a scan's other files: {"video_s", "scan_s", "jobs", "at"}


def save_timing(out: str, video_s: float, scan_s: float, jobs: int) -> None:
    if video_s > 60:
        _write(out + TIMING, {"video_s": round(video_s, 1), "scan_s": round(scan_s, 1), "jobs": jobs,
                              "at": time.time()})


def scan_rate(folder, last: int = 5, jobs: int | None = None) -> float:
    """Seconds per second of video: the median of the last few timed scans on this PC (with the
    same number of parts when there are enough of those)."""
    rows = []
    for f in Path(folder).glob("*" + TIMING):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
            if float(t["video_s"]) > 60 and float(t["scan_s"]) > 0:
                rows.append(t)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if jobs is not None and sum(1 for t in rows if t.get("jobs") == jobs) >= 2:
        rows = [t for t in rows if t.get("jobs") == jobs]
    rows = sorted(rows, key=lambda t: t.get("at", 0))[-last:]
    if not rows:
        return DEFAULT_RATE
    rates = sorted(float(t["scan_s"]) / float(t["video_s"]) for t in rows)
    return rates[len(rates) // 2]


def remaining(video_s: float, elapsed: float, percent: float, rate: float) -> float:
    """Seconds left on a running scan: the past scans' pace at first, its own pace as it goes."""
    expected = max(0.0, rate * video_s - elapsed)
    if percent < 5 or elapsed < 20:
        return expected
    own = elapsed * (100 - percent) / percent
    w = min(1.0, percent / 60)
    return max(0.0, w * own + (1 - w) * expected)
