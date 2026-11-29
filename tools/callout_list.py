"""A readable list of the callouts heard in analysed matches (Markdown), grouped by match and round.

    python tools/callout_list.py out/batch export/callouts_2026-11-21.md

Each callout shows the video time, the round clock, who said it, what was said (your own
words; teammates' calls as their parts only, their speech isn't stored), its parts and, for
your calls, the points (1 per part: operator, location, action, health).
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r6playbook.operators import load  # noqa: E402
from r6playbook.score import callout_parts  # noqa: E402

WHO = {"mic": "You", "team": "Team", "game": "Announcer", "mix": "Someone"}
LINES = {"site_found_own": "“Your drone has located the bomb”", "last_standing": "“Last operator standing”"}


def mmss(s) -> str:
    s = int(float(s))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def main(folder: str, out: str) -> None:
    d = load()
    names = {k: v["name"] for side in ("attackers", "defenders") for k, v in d[side].items()}
    lines = ["# Callouts heard", "",
             "Your callouts score 1 point per part: **operator** (an enemy), **location**, **action**, "
             "**health**. A ping on its own (\"on my ping\") scores 0. Teammates' calls aren't scored for you; "
             "they count as intel for your next fight. Their words aren't stored, only the parts heard.", "",
             "Video = time in the recording · Clock = round timer", ""]
    total = 0
    for ev_path in sorted(Path(folder).glob("*_events.csv")):
        prefix = str(ev_path)[:-len("_events.csv")]
        meta = Path(prefix + "_meta.json")
        rounds_csv = Path(prefix + "_rounds.csv")
        if not meta.exists() or not rounds_csv.exists() or Path(prefix + "_m1_events.csv").exists():
            continue        # a multi-match recording: its _m1/_m2 parts are listed instead
        m = json.loads(meta.read_text(encoding="utf-8"))
        sides = {r["round"]: r["side"] for r in csv.DictReader(open(rounds_csv, encoding="utf-8"))}
        ev = [e for e in csv.DictReader(open(ev_path, encoding="utf-8"))
              if e["event"] == "callout" and e.get("live") != "False"]
        if not ev:
            continue
        mine = 0
        body, cur, header = [], None, None

        def add(row):
            nonlocal header
            if header:          # a round's header only once it has a row
                body.extend(header)
                header = None
            body.append(row)
        for e in ev:
            if e["round"] != cur:
                cur = e["round"]
                header = ["", f"**Round {cur}** · {sides.get(cur, '?')}", "",
                          "| Video | Clock | Who | Said / heard | Parts | Points |", "|---|---|---|---|---|---|"]
            c = e["clock_s"]
            clock = f"{int(float(c)) // 60}:{int(float(c)) % 60:02d}" if c else "–"
            if e["phase"] == "prep" and c:
                clock = "prep " + clock
            if e["kind"] == "announcer":
                if e["value"] == "site_found":
                    what = ("“Drone has located the bomb” (attackers found your site)" if sides.get(cur) == "defense"
                            else "“Drone has located the bomb” (a teammate's drone)")
                else:
                    what = LINES.get(e["value"], e["value"])
                add(f"| {mmss(e['video_s'])} | {clock} | Announcer | {what} | | |")
                continue
            ev2 = {**e, "self": e.get("self") == "True", "clock_s": float(c) if c else None}
            parts = callout_parts(ev2)
            shown = {k: ", ".join(names.get(x.strip(), x.strip()) for x in v.split(",")) if k == "operator" else v
                     for k, v in parts.items()}
            part_txt = " · ".join(f"{k}: {v}" for k, v in shown.items())
            if e["source"] == "mic":
                pts = len(parts) if parts else (0 if e.get("ping") == "True" else None)
                if pts is None:
                    continue            # talk that isn't a callout
                mine += pts
                said = f"“{e['text']}”"
                part_txt = part_txt or "ping only"
                add(f"| {mmss(e['video_s'])} | {clock} | You | {said} | {part_txt} | **{pts}** |")
            else:
                if not parts:
                    continue
                add(f"| {mmss(e['video_s'])} | {clock} | {WHO.get(e['source'], e['source'])} | – | {part_txt} | |")
        title = (m.get("map") or "?").title()
        video = Path(m.get("video") or prefix).stem
        suffix = " (2nd match)" if prefix.endswith("_m2") else " (1st match)" if prefix.endswith("_m1") else ""
        lines += [f"## {title} · {video.split('_')[-1] if '_' in video else video}{suffix}", "",
                  f"Your callout points: **{mine}**."] + body + [""]
        total += mine
    lines.insert(2, f"Total callout points across these matches: **{total}**.\n")
    Path(out).write_text("\n".join(lines), encoding="utf-8")
    print(f"-> {out} ({total} points)")


if __name__ == "__main__":
    main(*sys.argv[1:3])
