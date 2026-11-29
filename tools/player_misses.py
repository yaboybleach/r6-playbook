"""A visual report of the player detector on the held-out frames: each labelled player found
(green) or missed (red), and what the model boxed that isn't a labelled player (orange), with a
close-up of every labelled player. Frames with misses first.

    python tools/player_misses.py                       # -> out/reports/player_misses.html
    python tools/player_misses.py --model runs/players_pre/weights/best.pt --conf 0.2
"""
from __future__ import annotations

import argparse
import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMES = {0: "enemy", 1: "teammate", 2: "body"}


def iou(a, b) -> float:
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(ROOT / "r6playbook" / "models" / "players.pt"))
    ap.add_argument("--data", default=str(ROOT / "datasets" / "players_yolo"))
    ap.add_argument("--split", default="val")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--imgsz", type=int, default=1280)
    ap.add_argument("--iou", type=float, default=0.3, help="overlap that counts as found (players are tiny)")
    ap.add_argument("--out", default=str(ROOT / "out" / "reports" / "player_misses.html"))
    a = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from PIL import Image, ImageDraw
    from ultralytics import YOLO

    out = Path(a.out)
    pics = out.parent / (out.stem + "_img")
    pics.mkdir(parents=True, exist_ok=True)
    images = sorted((Path(a.data) / "images" / a.split).glob("*.*"))
    model = YOLO(a.model)
    frames, totals = [], {"found": 0, "missed": 0, "false": 0, "labelled": 0}
    for img_path in images:
        im = Image.open(img_path).convert("RGB")
        W, H = im.size
        lab = Path(a.data) / "labels" / a.split / (img_path.stem + ".txt")
        gts = []
        for line in (lab.read_text().splitlines() if lab.exists() else []):
            if line.strip():
                c, x, y, w, h = map(float, line.split())
                gts.append((int(c), ((x - w / 2) * W, (y - h / 2) * H, (x + w / 2) * W, (y + h / 2) * H)))
        res = model.predict(str(img_path), imgsz=a.imgsz, conf=a.conf, verbose=False, device=0)[0]
        preds = [(int(c), float(p), tuple(b)) for c, p, b in zip(res.boxes.cls.tolist(), res.boxes.conf.tolist(),
                                                               res.boxes.xyxy.tolist())]
        used, gt_found = set(), []
        for c, box in gts:
            best = max(((iou(box, pb), i) for i, (_, _, pb) in enumerate(preds) if i not in used), default=(0, None))
            hit = best[0] >= a.iou
            if hit:
                used.add(best[1])
            gt_found.append(hit)
        false = [p for i, p in enumerate(preds) if i not in used]
        n_miss = gt_found.count(False)
        totals["labelled"] += len(gts)
        totals["found"] += gt_found.count(True)
        totals["missed"] += n_miss
        totals["false"] += len(false)
        if not gts and not false:
            continue
        # the frame with boxes, and a close-up of each labelled player
        d = ImageDraw.Draw(im)
        for (c, box), hit in zip(gts, gt_found):
            d.rectangle([box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3], outline=(61, 220, 151) if hit else (255, 59, 48), width=3)
        for c, p, box in false:
            d.rectangle(box, outline=(255, 159, 67), width=2)
        scale = 1100 / W
        im.resize((1100, round(H * scale))).save(pics / f"{img_path.stem}.jpg", quality=80)
        crops = []
        src = Image.open(img_path).convert("RGB")
        for k, ((c, box), hit) in enumerate(zip(gts, gt_found)):
            w, h = box[2] - box[0], box[3] - box[1]
            pad = max(w, h) * 1.2 + 20
            cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            crop = src.crop((max(0, cx - pad), max(0, cy - pad), min(W, cx + pad), min(H, cy + pad)))
            crop = crop.resize((180, round(180 * crop.height / max(1, crop.width))))
            name = f"{img_path.stem}_{k}.jpg"
            crop.save(pics / name, quality=85)
            crops.append((name, c, hit, round(h)))
        frames.append({"stem": img_path.stem, "miss": n_miss, "found": gt_found.count(True), "false": len(false),
                       "crops": crops, "conf": [round(p, 2) for _, p, _ in false]})
    frames.sort(key=lambda f: (-f["miss"], -f["false"]))
    rel = pics.name
    E = html.escape
    rows = []
    for f in frames:
        chips = "".join(f'<figure class="{"hit" if hit else "miss"}"><img src="{rel}/{E(n)}" alt=""><figcaption>'
                        f'{"found" if hit else "missed"} · {NAMES.get(c, c)} · {px}px tall</figcaption></figure>'
                        for n, c, hit, px in f["crops"])
        rows.append(f'<section><h3>{E(f["stem"][:60])}</h3><div class="tags"><span class="m">{f["miss"]} missed</span>'
                    f'<span class="h">{f["found"]} found</span><span class="f">{f["false"]} false alarm'
                    f'{"s" if f["false"] != 1 else ""}</span></div><img class="frame" src="{rel}/{E(f["stem"])}.jpg" alt="">'
                    f'<div class="crops">{chips}</div></section>')
    t = totals
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Player detector: what it missed</title><style>
:root{{color-scheme:dark}}body{{margin:0;background:#0b0d10;color:#eef1f5;font:14px/1.45 "Segoe UI",system-ui,sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:24px}}h1{{margin:0 0 4px}}.sub{{color:#8b95a3}}
.sum{{display:flex;gap:12px;margin:16px 0 24px;flex-wrap:wrap}}.sum div{{background:#151920;border:1px solid #252b35;border-radius:12px;padding:10px 16px}}
.sum b{{display:block;font-size:24px}}section{{background:#151920;border:1px solid #252b35;border-radius:14px;padding:14px;margin-bottom:18px}}
h3{{margin:0 0 6px;font-size:14px;color:#8b95a3;font-weight:500}}.tags{{display:flex;gap:10px;margin-bottom:8px;font-weight:600}}
.m{{color:#ff3b30}}.h{{color:#3ddc97}}.f{{color:#ff9f43}}.frame{{width:100%;border-radius:8px;display:block}}
.crops{{display:flex;gap:10px;flex-wrap:wrap;margin-top:10px}}figure{{margin:0;width:180px}}figure img{{width:180px;border-radius:6px;display:block;border:2px solid}}
figure.hit img{{border-color:#3ddc97}}figure.miss img{{border-color:#ff3b30}}figcaption{{font-size:12px;color:#8b95a3;margin-top:3px}}
.key span{{margin-right:16px}}</style></head><body><main>
<h1>Player detector: what it missed</h1>
<div class="sub">{E(Path(a.model).name)} on the held-out frames ({E(a.split)}, {len(images)} frames) · confidence ≥ {a.conf} · found = overlap ≥ {a.iou}</div>
<div class="sum"><div>Labelled players<b>{t["labelled"]}</b></div><div>Found<b class="h">{t["found"]}</b></div>
<div>Missed<b class="m">{t["missed"]}</b></div><div>False alarms<b class="f">{t["false"]}</b></div></div>
<div class="sub key"><span class="h">■ found</span><span class="m">■ missed</span><span class="f">■ boxed, but no labelled player there</span></div><br>
{"".join(rows)}</main></body></html>"""
    out.write_text(page, encoding="utf-8")
    print(f"{t['labelled']} labelled: {t['found']} found, {t['missed']} missed; {t['false']} false alarms -> {out}")


if __name__ == "__main__":
    main()
