"""Score a batch of short clips and write a review table for the team's verdicts.

    python tools/review_clips.py "E:\\...\\clip1.mp4" "E:\\...\\clip2.mp4" --out docs/clip_review_new.md

Each clip is scanned at 4 fps (out/review/<name>), its plays scored with the current rules,
and the table lists per fight: map, side, room, what happened, the play's score and its
reasons, plus an empty "Your verdict" column. Fill that in and compare: where the score's
sign disagrees with the verdict, a rule is missing or wrong (that's how the clip-review rules
of 2026-11-25 were found).
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("clips", nargs="+")
    ap.add_argument("--out", default="docs/clip_review_new.md")
    ap.add_argument("--layout", default="3x2_stretched")
    a = ap.parse_args(argv)
    exe = Path(sys.executable).with_name("r6playbook.exe")
    exe = str(exe) if exe.exists() else "r6playbook"
    lines = ["# Clip review", "", "Scored with the current rules. Fill in **Your verdict** (good/bad and why).", "",
             "| # | Clip | Map, side, room | What happened | Score | Reasons | Your verdict |",
             "|---|---|---|---|---|---|---|"]
    for i, clip in enumerate(a.clips, 1):
        name = Path(clip).stem.replace(" ", "_")
        prefix = ROOT / "out" / "review" / name
        prefix.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([exe, "scan", clip, "--out", str(prefix), "--fps", "4", "--layout", a.layout],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        fights_csv = Path(str(prefix) + "_fights.csv")
        meta = Path(str(prefix) + "_meta.json")
        mp = json.loads(meta.read_text(encoding="utf-8")).get("map") if meta.exists() else "?"
        fights = list(csv.DictReader(open(fights_csv, encoding="utf-8"))) if fights_csv.exists() else []
        scored = [f for f in fights if f.get("score") not in ("", None)]
        if not scored:
            lines.append(f"| {i} | {Path(clip).name} | {mp} | no scored fight found | – | | |")
            continue
        for f in scored:
            what = f"{f['outcome']}" + (f", {f['kills']} kill(s)" if f.get("kills") not in ("0", "") else "") \
                + (f", {f['damage_taken']} damage" if f.get("damage_taken") not in ("0", "") else "")
            reasons = "; ".join(r for r in (f.get("reasons") or "").split("; ") if not r.split(": ")[0].endswith("+0"))
            lines.append(f"| {i} | {Path(clip).name} | {mp}, {f['side']}, {f['room'] or '?'} | {what} | "
                         f"{int(f['score']):+d} | {reasons.replace('|', '/')} | |")
        print(f"{i}: {Path(clip).name}: {len(scored)} scored fight(s)")
    Path(a.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
