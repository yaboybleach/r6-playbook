"""Check the player detector on a match nobody labelled: how often it finds someone at the moments
a player is usually on screen (just before your kills and deaths, placed by the match report) and
how often it "sees" an enemy in prep, when none is near (a false-alarm rate). Several models side
by side, plus a picture page of what each found at those moments.

    python tools/player_check.py "2026-11-28_03-43 Lair" --models r6playbook/models/players.pt r6playbook/models/players_v3.pt
"""
from __future__ import annotations

import argparse
import csv
import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("match", help="the match's name in Matches")
    ap.add_argument("--models", nargs="+", default=[str(ROOT / "r6playbook" / "models" / "players.pt")])
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--prep-every", type=float, default=3.0)
    ap.add_argument("--out", default=str(ROOT / "out" / "reports" / "player_check.html"))
    a = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from PIL import Image, ImageDraw
    from ultralytics import YOLO
    from r6playbook.app import service as svc
    from r6playbook.frames import FrameReader

    s = svc.Service(settings_path=Path(svc.SETTINGS))
    s._log = lambda *x: None
    m = next(x for x in s.matches() if x["name"] == a.match)
    rec = s._match(m["id"])
    d = s.match_detail(m["id"])
    likely = []                                  # (t, why)
    for r in d["intel"]:
        for e in r["events"]:
            t = e.get("video_s")
            if t is None:
                continue
            if e["type"] in ("kill", "down") and e["by_me"]:
                likely += [(t - 0.5, f"R{r['round']} your {e['type']} −0.5 s"), (t, f"R{r['round']} your {e['type']}")]
            elif e["type"] in ("kill", "death") and e["on_me"]:
                likely += [(t - 1.0, f"R{r['round']} before your death −1 s"), (t - 0.5, f"R{r['round']} before your death −0.5 s")]
    prep, last = [], -1e9
    for row in csv.DictReader(open(rec["prefix"] + "_frames.csv", encoding="utf-8")):
        t = float(row["video_s"])
        if row.get("phase") == "prep" and t - last >= a.prep_every and not row.get("drone_view") in ("1", "True"):
            prep.append((t, f"R{row['round']} prep"))
            last = t
    frames = {}
    with FrameReader(rec["video"]) as fr:
        for t, _ in sorted(likely + prep):
            img = fr.at(t)
            if img is not None:
                frames[t] = img[:, :, ::-1].copy()
    pics = Path(a.out).with_name(Path(a.out).stem + "_img")
    pics.mkdir(parents=True, exist_ok=True)
    results, cards = [], []
    for mp in a.models:
        model = YOLO(mp)
        hit = enemy_in_prep = 0
        found = {}
        for t, why in likely + prep:
            if t not in frames:
                continue
            res = model.predict(frames[t], imgsz=1280, conf=a.conf, verbose=False, device=0)[0]
            boxes = [(model.names[int(c)], float(p), b) for c, p, b in
                     zip(res.boxes.cls.tolist(), res.boxes.conf.tolist(), res.boxes.xyxy.tolist())]
            found[t] = boxes
            if (t, why) in likely and boxes:
                hit += 1
            if (t, why) in prep and any(n == "enemy" for n, _, _ in boxes):
                enemy_in_prep += 1
        results.append((Path(mp).name, hit, sum(1 for t, _ in likely if t in frames),
                        enemy_in_prep, sum(1 for t, _ in prep if t in frames)))
        if mp == a.models[0]:                    # pictures for the first model
            for t, why in sorted(likely):
                if t not in frames:
                    continue
                im = Image.fromarray(frames[t])
                dr = ImageDraw.Draw(im)
                for n, p, b in found[t]:
                    col = {"enemy": (255, 59, 48), "teammate": (61, 220, 151), "body": (255, 181, 71)}.get(n, (255, 255, 255))
                    dr.rectangle(b, outline=col, width=4)
                    dr.text((b[0] + 4, b[1] - 14), f"{n} {p:.2f}", fill=col)
                name = f"{t:08.2f}.jpg"
                im.resize((960, round(im.height * 960 / im.width))).save(pics / name, quality=80)
                cards.append(f'<figure><img src="{pics.name}/{name}" alt=""><figcaption>{html.escape(why)} · '
                             f'{len(found[t])} found</figcaption></figure>')
    rows = "".join(f"<tr><td>{html.escape(n)}</td><td>{h}/{n_l} ({h / max(1, n_l):.0%})</td><td>{e}/{n_p} ({e / max(1, n_p):.0%})</td></tr>"
                   for n, h, n_l, e, n_p in results)
    Path(a.out).write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Player detector on {html.escape(a.match)}</title><style>
:root{{color-scheme:dark}}body{{margin:0;background:#0b0d10;color:#eef1f5;font:14px/1.45 "Segoe UI",system-ui,sans-serif}}main{{max-width:1240px;margin:0 auto;padding:24px}}
table{{border-collapse:collapse;margin:12px 0 24px}}td,th{{border-top:1px solid #252b35;padding:6px 14px;text-align:left}}.sub{{color:#8b95a3}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:12px}}figure{{margin:0}}figure img{{width:100%;border-radius:8px}}figcaption{{color:#8b95a3;font-size:12.5px}}
</style></head><body><main><h1>Player detector on an unlabelled match: {html.escape(a.match)}</h1>
<div class="sub">Moments a player is usually on screen: just before your kills, knock-downs and deaths (from the match report). Prep: every {a.prep_every:g} s of the preparation phase, when no enemy is near you (teammates may be).</div>
<table><tr><th>Model</th><th>Found someone at those moments</th><th>Saw an "enemy" in prep (false alarms)</th></tr>{rows}</table>
<h2>What {html.escape(Path(a.models[0]).name)} found at those moments</h2><div class="sub">red = enemy, green = teammate, orange = body</div><br>
<div class="grid">{"".join(cards)}</div></main></body></html>""", encoding="utf-8")
    for n, h, n_l, e, n_p in results:
        print(f"{n}: found someone at {h}/{n_l} likely moments; enemy in prep {e}/{n_p}")
    print("->", a.out)


if __name__ == "__main__":
    main()
