"""Read a Siege game event log from the desktop shell (desktop/src/gep.ts).

    python tools/gep_log.py                 the newest log in <data>/gep
    python tools/gep_log.py <file.jsonl>    that log
    python tools/gep_log.py --all           every line, not just the summary

Prints what came (counts by feature and key), then a timeline of the events and of the info
keys that change match state (match, round, score, map, mode, phase), so a logged match can be
compared with the app's own match page (phase 2 of docs/plan_ow_electron.md).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TIMELINE_INFO = ("phase", "match_id", "map", "map_id", "game_mode", "mode", "score", "round", "round_number",
                 "round_outcome", "round_outcome_type", "match_outcome", "pseudo_match_id")


def newest(folder: Path) -> Path | None:
    logs = sorted(folder.glob("*.jsonl"))
    return logs[-1] if logs else None


def read(path: Path) -> list[dict]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                print(f"line {n}: not JSON", file=sys.stderr)
    return out


def clock(ms) -> str:
    s = int(ms or 0) // 1000
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


def short(v, n: int = 110) -> str:
    s = v if isinstance(v, str) else json.dumps(v, separators=(",", ":"))
    return s if len(s) <= n else s[: n - 1] + "…"


def summary(recs: list[dict]) -> list[str]:
    out = []
    counts = Counter((r.get("type"), r.get("feature"), r.get("key")) for r in recs)
    out.append(f"{len(recs)} lines over {clock(recs[-1].get('ms') if recs else 0)}")
    for r in recs:
        if r.get("type") == "note" and r.get("key") == "features":
            out.append("features: " + ", ".join(r.get("value") or []))
    out.append("")
    out.append("count  type   feature        key")
    for (t, f, k), c in sorted(counts.items(), key=lambda x: (str(x[0][0]), str(x[0][1]), str(x[0][2]))):
        out.append(f"{c:5d}  {t or '-':6} {f or '-':14} {k or '-'}")
    return out


def timeline(recs: list[dict], everything: bool = False) -> list[str]:
    out = []
    for r in recs:
        t, k = r.get("type"), r.get("key")
        if everything or t in ("event", "note") or (t == "info" and k in TIMELINE_INFO):
            where = r.get("feature") or ""
            if r.get("category"):
                where += "/" + r["category"]
            out.append(f"{clock(r.get('ms'))}  {t:5} {where:22} {k}: {short(r.get('value'))}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("log", nargs="?", help="a .jsonl log (default: the newest)")
    ap.add_argument("--all", action="store_true", help="every line in the timeline")
    a = ap.parse_args(argv)
    if a.log:
        path = Path(a.log)
    else:
        from r6playbook.paths import DATA
        path = newest(DATA / "gep")
        if path is None:
            print(f"no game event logs in {DATA / 'gep'} yet: play a match with the desktop shell running")
            return 1
    recs = read(path)
    print(path)
    print("\n".join(summary(recs)))
    print("\ntimeline")
    print("\n".join(timeline(recs, a.all)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
