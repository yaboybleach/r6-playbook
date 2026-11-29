"""Learn operator icon templates (r6playbook/templates/operator_icons.npz) from lineup screens.

Every lineup card shows the operator's icon next to its name. For each scanned recording this
reads the lineup screens (filling the frames CSV's 'lineup' column if the scan predates it,
and saving it back), takes the icon of every card whose name was read, and keeps the
per-pixel median of up to PER_OP icons per operator. Existing templates for operators that
weren't seen are kept, so the library grows with every batch of recordings.

  python tools/learn_operator_icons.py out/batch/*_meta.json
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r6playbook.cli import load_frames                     # noqa: E402
from r6playbook.lineup import LineupReader                  # noqa: E402
from r6playbook.reader import fill_column                   # noqa: E402
from r6playbook.roster_icons import TEMPLATES, card_icon, templates  # noqa: E402
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)

PER_OP = 40


def ensure_lineup(frames_csv: Path, video: str) -> list[dict]:
    """The frames CSV's rows with a 'lineup' column, reading the video once if it's missing."""
    with open(frames_csv, encoding="utf-8") as f:
        raw = list(csv.DictReader(f))
    if raw and "lineup" in raw[0]:
        return load_frames(frames_csv)
    rows = load_frames(frames_csv)
    fill_column(video, rows, "lineup", LineupReader().read)
    for r, lu in zip(raw, rows):
        r["lineup"] = lu.get("lineup") or ""
    with open(frames_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(raw[0]))
        w.writeheader()
        w.writerows(raw)
    return rows


def collect(meta_path: Path, icons: dict[str, list]) -> int:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    video = meta.get("video")
    frames = Path(str(meta_path)[:-len("_meta.json")] + "_frames.csv")
    if not video or not frames.exists():
        return 0
    rows = ensure_lineup(frames, video)
    want = defaultdict(list)            # video_s -> [(slot, slug)]
    taken = defaultdict(int)
    for r in rows:
        for slot, slug in enumerate((r.get("lineup") or "").split(",")):
            if slug and taken[slug] < PER_OP // 4:     # spread over recordings
                want[r["video_s"]].append((slot, slug))
                taken[slug] += 1
    cap = FrameReader(video)
    n = 0
    for t in sorted(want):
        frame = cap.at(t)
        ok = frame is not None
        if not ok:
            continue
        for slot, slug in want[t]:
            icons[slug].append(card_icon(frame, slot))
            n += 1
    cap.close()
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("metas", nargs="+")
    a = ap.parse_args()
    icons: dict[str, list] = defaultdict(list)
    for m in a.metas:
        n = collect(Path(m), icons)
        print(f"{Path(m).name}: {n} card icons", flush=True)
    out = dict(templates())
    for slug, ims in icons.items():
        shape = max(set(i.shape for i in ims), key=[i.shape for i in ims].count)
        ims = [i for i in ims if i.shape == shape][:PER_OP]
        out[slug] = np.median(np.stack(ims), axis=0).astype(np.uint8)
    np.savez_compressed(TEMPLATES, **out)
    print(f"{len(out)} operator icons -> {TEMPLATES}: {', '.join(sorted(out))}")
    sheet = [cv2.resize(out[k], (52, 40), interpolation=cv2.INTER_NEAREST) for k in sorted(out)]
    sheet += [np.zeros_like(sheet[0])] * (-len(sheet) % 10)
    cv2.imwrite(str(ROOT / "out" / "operator_icons.png"),
                np.vstack([np.hstack(sheet[i:i + 10]) for i in range(0, len(sheet), 10)]))


if __name__ == "__main__":
    main()
