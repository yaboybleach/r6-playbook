"""Step 2 of docs/plan_scene_model.md: depth measures before each fight, compared with how
fights went. Recordings only (r6playbook.guard); runs at idle priority.

    python tools/scene_baseline.py out/batch out/demo --out out/scene_baseline

For every analysed recording (<prefix>_fights.csv + the video in <prefix>_meta.json):
r6playbook.scene.fight_scene adds the depth measures per fight -> <out>_fights.csv. Then each
measure is compared between fights that went badly (died, or caught: took damage before
firing) and the rest: the mean in each group and the AUC (0.5 = no signal; above 0.5 = higher
values come with bad fights; below = lower values do). Until the team's own verdicts exist
(plan step 0), these outcomes stand in for good/bad.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MEASURES = ("open_share", "near_share", "angles", "centre_angles", "centre_far")


def recordings(folders):
    for folder in folders:
        for fights in sorted(Path(folder).glob("*_fights.csv")):
            prefix = str(fights)[:-len("_fights.csv")]
            if Path(prefix + "_m1_fights.csv").exists():
                continue            # a multi-match recording: its _m1/_m2 parts are used
            meta = Path(prefix + "_meta.json")
            video = json.loads(meta.read_text(encoding="utf-8")).get("video") if meta.exists() else None
            frames = Path(prefix + "_frames.csv")
            if not frames.exists():
                base = prefix.rsplit("_m", 1)[0]
                frames = Path(base + "_frames.csv")
            if video and Path(video).exists() and frames.exists():
                yield prefix, fights, frames, video


def auc(bad: list[float], good: list[float]) -> float | None:
    """P(a bad fight's value > a good fight's value), ties half."""
    if not bad or not good:
        return None
    wins = sum((b > g) + 0.5 * (b == g) for b in bad for g in good)
    return wins / (len(bad) * len(good))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default="out/scene_baseline")
    a = ap.parse_args(argv)
    from r6playbook.priority import lower
    lower("idle")
    from r6playbook.scene import DepthModel, fight_scene
    model = DepthModel()
    allrows = []
    for prefix, fights_csv, frames_csv, video in recordings(a.folders):
        fights = [f for f in csv.DictReader(open(fights_csv, encoding="utf-8"))
                  if f.get("outcome") in ("won", "traded", "died", "survived")]
        if not fights:
            continue
        for f in fights:
            f["start_s"] = float(f["start_s"])
        rows = []
        for r in csv.DictReader(open(frames_csv, encoding="utf-8")):
            rows.append({"video_s": float(r["video_s"]), "drone_view": r.get("drone_view")})
        scene = fight_scene(video, fights, rows, model=model)
        for f, s in zip(fights, scene):
            allrows.append({"recording": Path(prefix).name, "fight": f["fight"], "round": f["round"],
                            "side": f["side"], "room": f["room"], "outcome": f["outcome"],
                            "initiated": f["initiated"], "moved_in": f["moved_in"],
                            "died_unanswered": f.get("died_unanswered"), "score": f.get("score"), **s})
        print(f"{Path(prefix).name}: {len(fights)} fights")
    out = Path(a.out + "_fights.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(allrows[0]))
        w.writeheader()
        w.writerows(allrows)
    usable = [r for r in allrows if r["frames"]]
    lines = [f"# Depth baseline: {len(usable)} fights with on-foot frames before them", ""]
    for label, is_bad in (("died (or traded)", lambda r: r["outcome"] in ("died", "traded")),
                          ("caught (took damage before firing)", lambda r: r["initiated"] == "enemy"),
                          ("walked in and died", lambda r: r["moved_in"] == "True" and r["outcome"] in ("died", "traded"))):
        bad = [r for r in usable if is_bad(r)]
        good = [r for r in usable if not is_bad(r)]
        lines += [f"## Bad = {label}: {len(bad)} bad, {len(good)} other", "",
                  "| measure | bad mean | other mean | AUC |", "|---|---|---|---|"]
        for m in MEASURES:
            b = [float(r[m]) for r in bad]
            g = [float(r[m]) for r in good]
            u = auc(b, g)
            lines.append(f"| {m} | {sum(b) / max(1, len(b)):.3f} | {sum(g) / max(1, len(g)):.3f} | "
                         + (f"{u:.2f}" if u is not None else "–") + " |")
        lines.append("")
    Path(a.out + "_report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"-> {out}, {a.out}_report.md")


if __name__ == "__main__":
    main()
