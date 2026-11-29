"""Re-read both rosters (enemies, team_roster) in existing scans after a roster reader fix,
then re-analyse. Rewrites <prefix>_frames.csv.

    python tools/reread_rosters.py out/match_0325/full out/batch/... [--layout 3x2_stretched]
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("prefixes", nargs="+")
    ap.add_argument("--layout", default="3x2_stretched")
    a = ap.parse_args(argv)
    from r6playbook import detectors as d
    from r6playbook.layout import load_layout
    from r6playbook.priority import lower
    from r6playbook.reader import fill_column
    lower("below_normal")
    lay = load_layout(a.layout)
    exe = Path(sys.executable).with_name("r6playbook.exe")
    for p in a.prefixes:
        path = Path(p + "_frames.csv")
        rows = list(csv.DictReader(open(path, encoding="utf-8")))
        fields = list(rows[0].keys())
        for r in rows:
            r["video_s"] = float(r["video_s"])
        video = json.loads(Path(p + "_meta.json").read_text(encoding="utf-8"))["video"]
        todo = [r for r in rows if r.get("enemies") or r.get("team_roster")]
        keep = {id(r): (bool(r.get("enemies")), bool(r.get("team_roster"))) for r in todo}
        for r in todo:
            r["_both"] = None
        fill_column(video, todo, "_both", lambda f: (d.read_roster(f, lay, "enemy"), d.read_roster(f, lay, "own")))
        changed = 0
        for r in todo:
            e, t = r.pop("_both") or (r["enemies"], r["team_roster"])
            ke, kt = keep[id(r)]
            new_e, new_t = (e if ke else r["enemies"]), (t if kt else r["team_roster"])
            changed += (new_e != r["enemies"]) + (new_t != r["team_roster"])
            r["enemies"], r["team_roster"] = new_e, new_t
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        rc = subprocess.run([str(exe), "analyze", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        print(f"{Path(p).name}: {len(todo)} frames re-read, {changed} roster readings changed, analyze rc={rc}", flush=True)


if __name__ == "__main__":
    main()
