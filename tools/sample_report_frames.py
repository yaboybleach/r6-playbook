"""Player frames from the moments the match report places on each recording (r6playbook.dissect):
your kills and knock-downs (the enemy you shot) and your deaths (the enemy who shot you is
usually on screen just before). For the player detector's next labelling batch
(docs/player_labelling.md, batch 3).

    python tools/sample_report_frames.py                 # -> datasets/players/report
    python tools/labelling/make_player_tasks.py datasets/players/report --first 300 --val 0 \
        --skip datasets/players/export.json --model r6playbook/models/players.pt --rank --name labelstudio_tasks_3.json

Only recordings whose scan reads frames by their real time (the frame timing fix; Outplayed's
recordings always did): elsewhere the report's moments wouldn't land on the right frames. The
held-out test match is left out (--exclude), so the model's score stays comparable.
Recordings only: frames saved from recordings, never the live screen.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KILL_OFFSETS = (-1.0, -0.5, 0.0)       # the report's time is the round clock: ±1 s
DEATH_OFFSETS = (-1.5, -1.0, -0.5)     # just before you died: the one who shot you


def real_time(prefix: str, n: int = 400) -> bool:
    """The scan's frames sit on its 2-a-second grid of real time (not frame number / average fps)."""
    with open(prefix + "_frames.csv", encoding="utf-8") as f:
        ts = [float(r["video_s"]) for _, r in zip(range(n), csv.DictReader(f))]
    return bool(ts) and sum(abs(t * 2 - round(t * 2)) < 0.011 for t in ts) / len(ts) >= 0.8


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "datasets" / "players" / "report"))
    ap.add_argument("--exclude", nargs="*", default=["full"], help="recordings left out (the held-out test match)")
    ap.add_argument("--val", nargs="*", default=[], help="recordings whose frames go to images/val (more held-out matches)")
    ap.add_argument("--prep-every", type=float, default=0, help="also a frame every this many s of prep on foot (teammates)")
    ap.add_argument("--extra", action="store_true", help="two more moments per kill (-1.5 s, +0.5 s) and death (-2 s, 0 s)")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from r6playbook.app import service as svc
    from r6playbook.frames import FrameReader
    from PIL import Image

    s = svc.Service(settings_path=Path(svc.SETTINGS))
    s._log = lambda *x: None
    out = Path(a.out)
    (out / "images" / "train").mkdir(parents=True, exist_ok=True)
    (out / "images" / "val").mkdir(parents=True, exist_ok=True)
    kill_o = KILL_OFFSETS + ((-1.5, 0.5) if a.extra else ())
    death_o = DEATH_OFFSETS + ((-2.0, 0.0) if a.extra else ())
    rows, skipped = [], []
    for m in s.matches():
        if m["limited"] or not m["video"] or m["name"] in a.exclude:
            continue
        rec = s._match(m["id"])
        if not real_time(rec["prefix"]):
            skipped.append(f"{m['name']} (scanned before the frame timing fix: scan it again)")
            continue
        d = s.match_detail(m["id"])
        wanted = []
        for r in d["intel"]:
            for e in r["events"]:
                t = e.get("video_s")
                if t is None:
                    continue
                if e["type"] in ("kill", "down") and e["by_me"]:
                    wanted += [(t + o, f"kill {o:+.1f}s", r["round"], r.get("role")) for o in kill_o]
                elif e["type"] in ("kill", "death") and e["on_me"]:
                    wanted += [(t + o, f"death {o:+.1f}s", r["round"], r.get("role")) for o in death_o]
        if a.prep_every:
            last = -1e9
            for row in csv.DictReader(open(rec["prefix"] + "_frames.csv", encoding="utf-8")):
                t = float(row["video_s"])
                if row.get("phase") == "prep" and row.get("drone_view") not in ("1", "True") and t - last >= a.prep_every:
                    wanted.append((t, "prep", row.get("round"), ""))
                    last = t
        if not wanted:
            continue
        stem = m["name"].replace(" ", "_")
        split = "val" if m["name"] in a.val else "train"
        with FrameReader(rec["video"]) as fr:
            for t, why, rnd, side in sorted(wanted):
                img = fr.at(max(0.0, t))
                if img is None:
                    continue
                name = f"{stem}_{t:08.2f}.jpg"
                Image.fromarray(img[:, :, ::-1]).save(out / "images" / split / name, quality=92)
                rows.append({"image": f"images/{split}/{name}", "recording": m["name"], "video_s": round(t, 2),
                             "why": why, "fight": rnd, "side": side or "", "map": (rec.get("map") or "")})
        print(f"{m['name']}: {len(wanted)} frames ({split})")
    with open(out / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["image", "recording", "video_s", "why", "fight", "side", "map"])
        w.writeheader()
        w.writerows(rows)
    for x in skipped:
        print("left out:", x)
    print(f"{len(rows)} frames -> {out}")


if __name__ == "__main__":
    main()
