"""Builds r6playbook/templates/status_icons.npz: the glyph of each status-effect icon
(r6playbook/status.py), cut from the examples in tools/status_labels.json.

    python tools/build_status_templates.py [--replays DIR] [--check]

--check only prints, for every example, the ring counts and the best match against the current
templates. A glyph already matched above 0.9 by a template of the same name isn't added again.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from r6playbook import status  # noqa: E402
from r6playbook.frames import frames_at  # noqa: E402
from r6playbook.layout import crop, load_layout  # noqa: E402
from r6playbook.paths import data  # noqa: E402

OUT = ROOT / "r6playbook" / "templates" / "status_icons.npz"


def layout_for(video: Path) -> str:
    log = data("recorded", video.stem + "_scan.log")
    if log.exists():
        m = re.search(r"layout: (\S+)", log.read_text("utf8", "ignore"))
        if m:
            return m.group(1)
    return "16x9"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replays", default=str(ROOT / "replays"))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    ex = json.loads((ROOT / "tools" / "status_labels.json").read_text("utf8"))["examples"]
    by_video: dict[str, list] = {}
    for video, t, slot, name in ex:
        by_video.setdefault(video, []).append((float(t), int(slot), name))
    keep: dict[str, np.ndarray] = {}
    for video, items in by_video.items():
        path = Path(a.replays) / video
        lay = load_layout(layout_for(path))
        frames = dict(frames_at(str(path), [t for t, _, _ in items]))
        for t, slot, name in items:
            f = min(frames.items(), key=lambda kv: abs(kv[0] - t))[1]
            h, w = f.shape[:2]
            outer, inner = lay.status_slots(w, h)[slot]
            m = status.glyph_mask(crop(f, inner))
            read = status.read_slot(f, outer, inner)
            if m is None:
                print(f"  no glyph: {video} {t} slot {slot} ({name})")
                continue
            got, score = status.classify_glyph(m)
            print(f"{name:9s} {video[:24]:24s} {t:7.1f} slot {slot}: read {read or '-':12s} best {got} {score:.2f}")
            same = [k for k in keep if k.split("|")[0] == name]
            if any(float(np.corrcoef(keep[k].ravel(), m.ravel())[0, 1]) > 0.9 for k in same):
                continue
            keep[f"{name}|{len(same)}"] = m.astype(np.float32)
    if not a.check:
        np.savez_compressed(OUT, **keep)
        print(f"wrote {len(keep)} templates to {OUT}")


if __name__ == "__main__":
    main()
