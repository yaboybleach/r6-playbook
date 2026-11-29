"""Build a YOLO training set for HUD elements from scanned recordings, labelled automatically
by what the current readers already decided (no hand labelling).

    python tools/build_hud_dataset.py out/batch out/demo --out datasets/hud --per-video 600

For each recording (a scan's <prefix>_frames.csv + the video named in <prefix>_meta.json) a
sample of frames is saved with YOLO labels:
  popup_*      each score pop-up entry ("+10" over "Enemy Identified"): the reader's text says
               what it is, the bright text lines in the pop-up area say where. A frame whose
               lines don't pair up exactly with the text read is left out (unclean label).
  death_card   the "KILLED BY" card
  drone_bar    the drone/camera selector bar (Q ... E) at the bottom
  enemy_unknown / enemy_known / enemy_dead   the five enemy roster slots
  defuser_planted   the clock box turned red with the site letter (after a plant)
  kf_enemy_died / kf_ally_died   kill feed entries, by the colour of the victim's name plate
Frames with nothing are kept too (negatives), so the model learns what isn't there. A frame
with pop-ups that don't pair up is left out; one with an unreadable kill feed row gets the
feed area blurred out, so the rest of the frame still counts.
The recording of the last folder given (default: the demo export) goes to 'val' only: the
model is checked on a video it never saw.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from hud_labels import KF_X, KF_Y, defuser_box, killfeed_entries  # noqa: E402
from r6playbook.layout import crop, load_layout  # noqa: E402

CLASSES = ["popup_kill", "popup_headshot", "popup_assist", "popup_enemy_identified", "popup_reinforced",
           "popup_camera_destroyed", "popup_drone_destroyed", "popup_gadget_destroyed", "popup_other",
           "death_card", "drone_bar", "enemy_unknown", "enemy_known", "enemy_dead",
           # v2 (2026-11-25): the planted defuser and kill feed entries (tools/hud_labels.py)
           "defuser_planted", "kf_enemy_died", "kf_ally_died"]
POPUP_CLASS = {"Kill": "popup_kill", "Head Shot": "popup_headshot", "Assist": "popup_assist",
               "Enemy Identified": "popup_enemy_identified", "Reinforced": "popup_reinforced",
               "Camera Destroyed": "popup_camera_destroyed", "Drone Destroyed": "popup_drone_destroyed",
               "Gadget Destroyed": "popup_gadget_destroyed"}
SLOT_CLASS = {"U": "enemy_unknown", "K": "enemy_known", "D": "enemy_dead"}


def text_bands(roi, thresh=200, min_rows=2):
    """(y0, y1, x0, x1) of each horizontal band of bright text in a region, top to bottom."""
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) > thresh
    rows = g.sum(1) >= 2
    bands, y = [], 0
    while y < len(rows):
        if rows[y]:
            y0 = y
            while y < len(rows) and rows[y]:
                y += 1
            if y - y0 >= min_rows:
                cols = np.nonzero(g[y0:y].any(0))[0]
                bands.append((y0, y, int(cols.min()), int(cols.max()) + 1))
        y += 1
    return bands


def blue_bars(roi):
    """(column x0, x1, [(y0, y1), ...]) of the blue bar at the right edge of the pop-up
    entries (one segment per entry), or None. The bar is light blue (BGR about 209,177,106);
    the voice-chat indicator above the pop-ups has a white bar, and backgrounds rarely match."""
    b, g, r = (roi[..., i].astype(int) for i in range(3))
    blue = (b > 170) & (b - r > 70) & (g > 110) & (g < b)
    cols = blue.sum(0)
    if cols.max(initial=0) < 6:
        return None
    best = int(cols.argmax())
    xs = [x for x in range(max(0, best - 4), min(roi.shape[1], best + 5)) if cols[x] >= cols[best] * 0.5]
    rows = blue[:, xs].any(1)
    segs, y = [], 0
    while y < len(rows):
        if rows[y]:
            y0 = y
            while y < len(rows) and (rows[y] or (y + 1 < len(rows) and rows[y + 1])):
                y += 1
            if y - y0 >= 6:
                segs.append((y0, y))
        y += 1
    return (min(xs), max(xs) + 1, segs) if segs else None


def popup_boxes(frame, layout, labels: list[str]):
    """[(class, x0, y0, x1, y1)] for the pop-up entries, or None when the entries found (one
    per blue bar segment) don't match the labels read, one for one, top to bottom."""
    h, w = frame.shape[:2]
    X0, Y0, X1, Y1 = layout.box("popups", w, h)
    roi = frame[Y0:Y1, X0:X1]
    bars = blue_bars(roi)
    if not labels or bars is None or len(bars[2]) != len(labels):
        return None
    bx0, bx1, segs = bars
    bright = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) > 200
    reach = int(0.16 * h)               # entries are at most this wide, left of the bar
    out = []
    for lab, (y0, y1) in zip(labels, segs):
        band = bright[y0:y1, max(0, bx0 - reach):bx0]
        cols = np.nonzero(band.sum(0) >= 1)[0]
        left = (max(0, bx0 - reach) + int(cols.min())) if len(cols) else bx0 - reach // 2
        out.append((POPUP_CLASS.get(lab, "popup_other"), X0 + left - 2, Y0 + y0 - 1, X0 + bx1 + 1, Y0 + y1 + 1))
    return out


KF_SHOWN = 7.0          # s a kill feed entry stays up


def roster_sides(entries, deaths, t):
    """The kill feed entries' classes from the rosters (v3, 2026-11-25): the colour rule got
    the side wrong too often (teammate entries matched a real teammate death 12 of 34 times).
    The entries on screen, top (oldest) to bottom, are the deaths of the last KF_SHOWN s in
    order; deaths: [(time, 'ally'|'enemy')] from both rosters. None when the counts differ."""
    recent = [side for tt, side in sorted(deaths) if t - KF_SHOWN < tt <= t + 0.3]
    if deaths is None or len(recent) != len(entries):
        return None
    ordered = sorted(entries, key=lambda e: e[2])
    return [("kf_enemy_died" if side == "enemy" else "kf_ally_died", *e[1:]) for side, e in zip(recent, ordered)]


def frame_labels(frame, layout, row, deaths=None) -> list[tuple] | None:
    h, w = frame.shape[:2]
    out = []
    pops = [p for p in (row.get("popups") or "").split("|") if p]
    if pops:
        boxes = popup_boxes(frame, layout, pops)
        if boxes is None:
            return None                 # unclean: skip the frame
        out += boxes
    if row.get("death"):
        out.append(("death_card", *layout.box("death", w, h)))
    if row.get("drone_view") == "1":
        out.append(("drone_bar", *layout.box("drone_keys", w, h)))
    planted = defuser_box(frame, layout)
    if planted:
        out.append(("defuser_planted", *planted))
    in_game = bool(row.get("clock_s") or planted or row.get("health"))
    if in_game:                         # menus and loading screens have no kill feed
        feed = killfeed_entries(frame)
        if feed is not None and deaths is not None:
            feed = roster_sides(feed, deaths, float(row["video_s"]))
        if feed is None:
            # a kill feed row that couldn't be read cleanly, or entries that don't line up with
            # the rosters' deaths: blur the feed area out rather than lose the frame (its
            # pop-ups, roster...), so no entry is left there unlabelled
            hide_killfeed(frame)
        else:
            out += feed
    enemies = row.get("enemies") or ""
    if len(enemies) == 5 and (row.get("clock_s") or planted):
        for s, b in zip(enemies, layout.slots("enemy", w, h)):
            if s in SLOT_CLASS:
                out.append((SLOT_CLASS[s], *b))
    return out


def hide_killfeed(frame) -> None:
    """Blur the kill feed area (in place) so its entries can't be seen or learned from."""
    h, w = frame.shape[:2]
    x0, x1 = int(KF_X[0] * w), int(KF_X[1] * w)
    y0, y1 = int(KF_Y[0] * h), int(KF_Y[1] * h)
    k = (max(31, (h // 20) | 1), max(31, (h // 20) | 1))
    frame[y0:y1, x0:x1] = cv2.GaussianBlur(frame[y0:y1, x0:x1], k, 0)


def yolo_line(c, x0, y0, x1, y1, w, h) -> str:
    x0, x1 = max(0, x0), min(w, x1)
    y0, y1 = max(0, y0), min(h, y1)
    return f"{CLASSES.index(c)} {(x0 + x1) / 2 / w:.6f} {(y0 + y1) / 2 / h:.6f} {(x1 - x0) / w:.6f} {(y1 - y0) / h:.6f}"


def event_rows(rows, events_csv, rng, n):
    """Frames just after deaths (kill feed entries show for ~6 s) and while the clock is gone in
    the action phase (a planted defuser), up to n."""
    import bisect
    if not Path(events_csv).exists():
        return []
    deaths = [float(e["video_s"]) for e in csv.DictReader(open(events_csv, encoding="utf-8"))
              if e["event"] in ("enemy_down", "death")]
    want = sorted({round(t + d, 1) for t in deaths for d in (0.7, 2.0, 3.5)})
    by_t = sorted(rows, key=lambda r: float(r["video_s"]))
    ts = [float(r["video_s"]) for r in by_t]
    out = []
    for t in want:
        i = bisect.bisect_left(ts, t)
        if i < len(by_t) and abs(ts[i] - t) < 0.6:
            out.append(by_t[i])
    no_clock = [r for r in rows if r.get("phase") == "action" and not r.get("clock_s") and r.get("health")]
    rng.shuffle(no_clock)
    out += no_clock[:n // 3]
    rng.shuffle(out)
    return out[:n]


def pick(rows, n, rng):
    """A sample that over-represents what's rare: every pop-up/death/drone-lost frame (thinned
    to one per 0.5 s), then drone views, then the rest."""
    def key(r):
        return round(float(r["video_s"]) * 2)
    seen, special = set(), []
    for r in rows:
        if (r.get("popups") or r.get("death") or r.get("drone_lost") == "1") and key(r) not in seen:
            seen.add(key(r))
            special.append(r)
    drone = [r for r in rows if r.get("drone_view") == "1" and r not in special]
    rest = [r for r in rows if r not in special and r.get("drone_view") != "1"]
    rng.shuffle(special), rng.shuffle(drone), rng.shuffle(rest)
    take = special[:int(n * 0.55)]
    take += drone[:int(n * 0.15)]
    take += rest[:n - len(take)]
    return sorted(take, key=lambda r: float(r["video_s"]))


def recordings(folders):
    for folder in folders:
        for frames in sorted(Path(folder).glob("*_frames.csv")):
            prefix = str(frames)[:-len("_frames.csv")]
            if prefix.endswith(("_m1", "_m2", "_m3")):
                continue        # a multi-match recording: its whole-recording frames file is used
            meta = Path(prefix + "_meta.json")
            if not meta.exists():
                meta = Path(prefix + "_m1_meta.json")
            video = json.loads(meta.read_text(encoding="utf-8")).get("video") if meta.exists() else None
            if video and Path(video).exists():
                yield folder, frames, video


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--out", default="datasets/hud")
    ap.add_argument("--per-video", type=int, default=600)
    ap.add_argument("--layout", default="3x2_stretched")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from r6playbook.priority import lower
    lower("idle")                   # only spare CPU/GPU time: the game comes first
    layout = load_layout(a.layout)
    out = Path(a.out)
    for split in ("train", "val"):
        (out / "images" / split).mkdir(parents=True, exist_ok=True)
        (out / "labels" / split).mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)
    counts = {c: 0 for c in CLASSES}
    totals = {"train": 0, "val": 0}
    skipped = 0
    for folder, frames_csv, video in recordings(a.folders):
        split = "val" if folder == a.folders[-1] else "train"
        rows = list(csv.DictReader(open(frames_csv, encoding="utf-8")))
        deaths = None
        ev_path = Path(str(frames_csv)[:-len("_frames.csv")] + "_events.csv")
        if ev_path.exists():
            ev = list(csv.DictReader(open(ev_path, encoding="utf-8")))
            if any(e["event"] == "ally_down" for e in ev):      # needs the team roster (2026-11-25 scans)
                deaths = [(float(e["video_s"]), "ally" if e["event"] == "ally_down" else "enemy")
                          for e in ev if e["event"] in ("ally_down", "enemy_down")]
        sample = pick(rows, a.per_video, rng)
        extra = event_rows(rows, str(frames_csv)[:-len("_frames.csv")] + "_events.csv", rng, a.per_video // 2)
        seen = {r["video_s"] for r in sample}
        sample = sorted(sample + [r for r in extra if r["video_s"] not in seen], key=lambda r: float(r["video_s"]))
        cap = cv2.VideoCapture(video)
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        pos = 0
        name = Path(video).stem.replace(" ", "_")
        for r in sample:
            want = int(round(float(r["video_s"]) * fps))
            if want < pos or want - pos > 600:
                cap.set(cv2.CAP_PROP_POS_FRAMES, want)
                pos = want
            while pos < want and cap.grab():
                pos += 1
            ok, frame = cap.read()
            pos += 1
            if not ok:
                continue
            labels = frame_labels(frame, layout, r, deaths)  # (may blur the kill feed area)
            if labels is None:
                skipped += 1
                continue
            h, w = frame.shape[:2]
            stem = f"{name}_{float(r['video_s']):08.2f}"
            cv2.imwrite(str(out / "images" / split / f"{stem}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
            (out / "labels" / split / f"{stem}.txt").write_text(
                "\n".join(yolo_line(*lab, w, h) for lab in labels), encoding="utf-8")
            for lab in labels:
                counts[lab[0]] += 1
            totals[split] += 1
        cap.release()
        print(f"{Path(video).name}: {split}, {len(sample)} picked")
    (out / "hud.yaml").write_text(
        f"path: {out.resolve().as_posix()}\ntrain: images/train\nval: images/val\nnames:\n"
        + "".join(f"  {i}: {c}\n" for i, c in enumerate(CLASSES)), encoding="utf-8")
    print(f"images: {totals}; skipped (unclean pop-ups or kill feed): {skipped}")
    print("labels: " + ", ".join(f"{c} {n}" for c, n in counts.items()))


if __name__ == "__main__":
    main()
