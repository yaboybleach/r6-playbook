"""Scan several recordings in parallel and collect their reports in one folder.

    python tools/batch_report.py match1.mp4 match2.mp4 ... [--jobs 7] [--export export]

Each recording is scanned with `r6hud scan` in its own process (a scan uses one core) into
out/batch/<recording>; its console output goes to out/batch/<recording>.log. Finished reports
are copied to --export as <date>_<time>_<map>.html. A recording that already has a report in
out/batch is not scanned again (delete its files to redo it).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
R6HUD = ROOT / ".venv" / "Scripts" / "r6hud.exe"


def stamp(video: Path) -> str:
    m = re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})_(\d{1,2})-(\d{1,2})-(\d{1,2})", video.name)
    if not m:
        return video.stem
    mo, d, y, hh, mm, _ = map(int, m.groups())
    return f"{y}-{mo:02d}-{d:02d}_{hh:02d}-{mm:02d}"


def run(video: Path, out_dir: Path) -> tuple[Path, int, float]:
    prefix = out_dir / video.stem
    if (out_dir / f"{video.stem}_report.html").exists():
        return video, 0, 0.0
    t0 = time.time()
    with open(out_dir / f"{video.stem}.log", "w", encoding="utf-8") as log:
        code = subprocess.call([str(R6HUD), "scan", str(video), "--out", str(prefix)],
                               stdout=log, stderr=subprocess.STDOUT, cwd=ROOT)
    return video, code, time.time() - t0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("videos", nargs="+")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--export", default=str(ROOT / "export"))
    a = ap.parse_args(argv)
    out_dir = ROOT / "out" / "batch"
    out_dir.mkdir(parents=True, exist_ok=True)
    export = Path(a.export)
    export.mkdir(parents=True, exist_ok=True)
    videos = [Path(v) for v in a.videos]
    with ThreadPoolExecutor(a.jobs) as pool:
        for video, code, dt in pool.map(lambda v: run(v, out_dir), videos):
            status = "ok" if code == 0 else f"FAILED (exit {code}, see out/batch/{video.stem}.log)"
            print(f"{video.name}: {status} in {dt / 60:.1f} min", flush=True)
    for video in videos:
        report = out_dir / f"{video.stem}_report.html"
        if not report.exists():
            continue
        meta_p = out_dir / f"{video.stem}_meta.json"
        meta = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
        name = f"{stamp(video)}_{meta.get('map') or 'unknown-map'}.html"
        shutil.copy2(report, export / name)
        print(f"-> {export / name}  ({meta.get('rounds', '?')} rounds, score {meta.get('total', '?'):+})"
              if isinstance(meta.get("total"), int) else f"-> {export / name}")


if __name__ == "__main__":
    sys.exit(main())
