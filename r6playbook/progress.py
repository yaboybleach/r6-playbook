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
STAGES = {"starting": (0.0, 0.02), "reading": (0.02, 0.80), "drones": (0.80, 0.82), "fights": (0.82, 0.92),
          "motion": (0.92, 0.94), "listening": (0.94, 0.99), "analysis": (0.99, 1.0)}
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
