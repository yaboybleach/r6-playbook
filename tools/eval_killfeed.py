"""How well kill feed deaths match the rosters, per round (r6playbook.killfeed vs the old
frame-count method in events.killfeed_events).

    python tools/eval_killfeed.py out/match_0325/full out/batch/... [--detail]

Truth per round: enemy deaths = dead marks on the enemy roster at the end of the round's live
part, team deaths = 5 - your team's roster count then (matched the banner 12 of 12). Needs
<prefix>_killfeed.jsonl (tools/killfeed_boxes.py) and <prefix>_frames.csv.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def truth(rows):
    out = {}
    for r in rows:
        if r.get("phase") != "action" or not r.get("round"):
            continue
        e, a = r.get("enemies_stable") or "", r.get("team_alive")
        d = out.setdefault(int(r["round"]), {"E": 0, "A": 0, "start": float(r["video_s"]), "end": float(r["video_s"])})
        d["end"] = float(r["video_s"])
        if len(e) == 5:
            d["E"] = max(d["E"], e.count("D"))
        if a not in ("", None):
            d["A"] = max(d["A"], 5 - int(float(a)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("prefixes", nargs="+")
    ap.add_argument("--detail", action="store_true")
    a = ap.parse_args(argv)
    from r6playbook.events import killfeed_events
    from r6playbook.killfeed import kills
    tot = {"new": [0, 0], "old": [0, 0]}
    for p in a.prefixes:
        frames = Path(p + "_frames.csv")
        rows = list(csv.DictReader(open(frames, encoding="utf-8")))
        tr = truth(rows)
        times = [float(r["video_s"]) for r in rows]
        live = {float(r["video_s"]) for r in rows if r.get("phase") == "action" and r.get("round")}
        rnd_at = lambda t: rows[max(0, bisect.bisect_right(times, t) - 1)].get("round")
        feed = [json.loads(line) for line in open(p + "_killfeed.jsonl", encoding="utf-8")]
        new = kills(feed, live_at=lambda t: t in live or rows[max(0, bisect.bisect_right(times, t) - 1)].get("phase") == "action")
        # the old method, on the same rows
        conv = []
        for r in rows:
            r2 = dict(r)
            r2["video_s"] = float(r["video_s"])
            r2["clock_s"] = float(r["clock_s"]) if r.get("clock_s") else None
            r2["health"] = r.get("health") or None
            r2["planted"] = r.get("planted") in ("1", "True", "true")
            r2["killfeed"] = r.get("killfeed") if r.get("killfeed") is not None else None
            r2["round"] = int(r["round"]) if r.get("round") else None
            conv.append(r2)
        old = [e for e in killfeed_events(conv) if e.get("phase") == "action"]
        for rnd, t in sorted(tr.items()):
            got_new = {s: sum(1 for k in new if k["side"] == s and str(rnd_at(k["video_s"])) == str(rnd)) for s in "EA"}
            got_old = {"E": sum(1 for e in old if e["event"] == "kf_enemy_down" and e["round"] == rnd),
                       "A": sum(1 for e in old if e["event"] == "ally_down" and e["round"] == rnd)}
            for name, got in (("new", got_new), ("old", got_old)):
                ok = got["E"] == t["E"] and got["A"] == t["A"]
                tot[name][0] += ok
                tot[name][1] += 1
            if a.detail and (got_new["E"] != t["E"] or got_new["A"] != t["A"]):
                print(f"  {Path(p).name[-20:]} R{rnd}: truth E{t['E']} A{t['A']}  new E{got_new['E']} A{got_new['A']}"
                      f"  old E{got_old['E']} A{got_old['A']}")
    for name, (ok, n) in tot.items():
        print(f"{name}: {ok}/{n} rounds exactly right ({ok / max(n, 1):.0%})")


if __name__ == "__main__":
    main()
