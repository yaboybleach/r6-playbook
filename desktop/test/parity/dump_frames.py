"""Frames for test/parity/readers.test.ts: from several recordings, frames in different states
(picked from each scan's frames CSV), decoded by r6playbook.frames as the scanner does, saved as
lossless PNGs in argv[2] with what the image-only readers say about each (frames.json)."""
import csv, json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import cv2
from r6playbook import detectors as d, roster_icons, status
from r6playbook.app.service import Service
from r6playbook.frames import FrameReader
from r6playbook.layout import load_layout
from r6playbook.lineup import is_lineup, read_icons
out_dir = Path(sys.argv[2]); out_dir.mkdir(parents=True, exist_ok=True)
per_video = int(sys.argv[3]) if len(sys.argv) > 3 else 12
s = Service()
lay = load_layout("16x9")
WANT = [("clock", lambda r: r.get("clock_s")), ("drone", lambda r: r.get("drone_view") in ("1", "True")), ("lineup", lambda r: (r.get("lineup") or "").strip(",")),
        ("death", lambda r: r.get("death")), ("versus", lambda r: r.get("versus")), ("popups", lambda r: r.get("popups")), ("map", lambda r: r.get("map_name")),
        ("planted", lambda r: r.get("planted") == "1"), ("scan", lambda r: r.get("lion_scan") == "1"), ("noclock", lambda r: not r.get("clock_s")),
        ("counter", lambda r: r.get("unique") not in (None, "")), ("health", lambda r: r.get("health") not in (None, "")), ("icon", lambda r: r.get("icon_upper") or r.get("icon_lower")),
        ("dead", lambda r: "D" in (r.get("enemies") or "")), ("team", lambda r: (r.get("team") or "").strip(",")),
        ("status", lambda r: r.get("status")), ("alert", lambda r: r.get("alert"))]
frames = []
ms = [m for m in s._history_matches() if m["video"] and os.path.exists(m["video"]) and os.path.exists(m["prefix"] + "_frames.csv")]
for m in ms[:: max(1, len(ms) // 6)][:6]:
    rows = list(csv.DictReader(open(m["prefix"] + "_frames.csv", encoding="utf-8")))
    picks = []
    for name, f in WANT:
        hits = [r for r in rows if f(r)]
        for r in hits[:: max(1, len(hits) // 2)][:2]:
            picks.append((float(r["video_s"]), name))
    picks = sorted(set(picks))[:per_video]
    with FrameReader(m["video"]) as fr:
        from r6playbook.calibrate import detect_layout
        sample = [(t, fr.at(t)) for t, _ in picks[:: max(1, len(picks) // 12)]]
        try:
            lay = detect_layout([(t, f) for t, f in sample if f is not None])[0]
        except RuntimeError:
            lay = load_layout("16x9")
        for t, why in picks:
            img = fr.at(t)
            if img is None:
                continue
            name = f"{m['id']}_{t:.2f}.png"
            cv2.imwrite(str(out_dir / name), img)
            roster_icons.clear_cache()
            res = {"clock_s": d.read_clock(img, lay), "unique": d.read_counter(img, lay, "unique"), "row_upper": d.read_counter(img, lay, "row_upper"),
                   "row_lower": d.read_counter(img, lay, "row_lower"), "health": d.read_health(img, lay),
                   "weapon_rows": {str(k): list(v) for k, v in d.weapon_rows(img, lay).items()},
                   "ammo_1": d.read_ammo(img, lay, 1), "ammo_2": d.read_ammo(img, lay, 2),
                   "enemies": d.read_roster(img, lay, "enemy"), "team_roster": d.read_roster(img, lay, "own"),
                   "drone_view": d.is_drone_view(img, lay), "drone_lost_score": d.drone_lost_score(img, lay), "lion": d.lion_scan_score(img, lay),
                   "planted": d.is_planted(img, lay), "lineup": is_lineup(img), "versus_present": d.versus_present(img), **read_icons(img, lay),
                   "team": roster_icons.read_team(img, lay), "enemy_ops": roster_icons.read_team(img, lay, "enemy"),
                   "status": status.read_status(img, lay), "alert_present": status.alert_present(status.alert_mask(img, lay))}
            frames.append({"file": name, "why": why, "layout": lay.name, "w": img.shape[1], "h": img.shape[0], "res": res})
# the status icons the templates were cut from (tools/status_labels.json), where the recordings are here
labels = json.load(open(Path(sys.argv[1]) / "tools" / "status_labels.json", encoding="utf-8"))["examples"]
for video, t, _slot, why in labels[::2]:
    p = Path(sys.argv[1]) / "replays" / video
    if not p.exists():
        continue
    slay = load_layout("3x2_stretched")
    with FrameReader(str(p)) as fr:
        img = fr.at(float(t))
    if img is None:
        continue
    name = f"status_{p.stem.replace(' ', '_')}_{float(t):.2f}.png"
    cv2.imwrite(str(out_dir / name), img)
    frames.append({"file": name, "why": "status " + why, "layout": slay.name, "w": img.shape[1], "h": img.shape[0],
                   "res": {"status": status.read_status(img, slay), "alert_present": status.alert_present(status.alert_mask(img, slay))}})
json.dump(frames, open(out_dir / "frames.json", "w"), indent=1)
print(len(frames), "frames")
