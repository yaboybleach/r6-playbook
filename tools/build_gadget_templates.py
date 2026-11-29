"""Build secondary-gadget icon templates (r6playbook/templates/gadgets.npz) from scanned recordings.

For every round: the player's operator comes from the lineup screen (r6playbook.lineup), and the
icon left of the G counter is averaged over on-foot action frames. Rounds whose icons look
alike are grouped; a group's gadget is the one every member's operator could have taken. A
group that narrows to exactly one gadget becomes its template. Also writes a sheet image of
the groups (one row each) so the labels can be checked by eye.

  python tools/build_gadget_templates.py out/batch/*_meta.json --sheet out/gadget_groups.png --write
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
from pathlib import Path

from collections import Counter

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r6playbook.calibrate import detect_layout              # noqa: E402
from r6playbook.cli import load_frames, split_matches        # noqa: E402
from r6playbook.events import build                          # noqa: E402
from r6playbook.layout import crop                           # noqa: E402
from r6playbook.lineup import LineupReader, icon_mask, own_operators, round_lineups  # noqa: E402
from r6playbook.operators import load                        # noqa: E402
from r6playbook.reader import fill_column                    # noqa: E402
from r6playbook.roster_icons import read_team                # noqa: E402
from r6playbook.source import VideoSource                    # noqa: E402
from r6playbook.frames import FrameReader  # noqa: E402  (frames by their real time)

LABELS = json.loads((Path(__file__).parent / "gadget_labels.json").read_text(encoding="utf-8"))["labels"]
PER_ROUND = 12      # frames averaged per round
SAME = 0.80         # correlation for two rounds' icons to count as the same gadget


def corr(a, b) -> float:
    a, b = a - a.mean(), b - b.mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / den) if den else 0.0


def options(op: str) -> set[str]:
    d = load()
    o = d["attackers"].get(op) or d["defenders"].get(op)
    return set(o["gadgets"]) if o else set()


def round_icons(meta_path: Path) -> list[dict]:
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    video = meta.get("video")
    frames = Path(str(meta_path)[:-len("_meta.json")] + "_frames.csv")
    if not video or not frames.exists():
        return []
    rows = load_frames(frames)
    n = fill_column(video, rows, "lineup", LineupReader().read) if rows and rows[0].get("lineup") is None else 0
    layout = detect_layout(VideoSource(video).sample(12))[0]
    out = []
    cap = FrameReader(video)
    for part, match in enumerate(split_matches(rows), 1):
        match, _ = build(match)
        own = own_operators(round_lineups(match))
        rounds = sorted({r["round"] for r in match if r.get("round")})
        for rnd in rounds:
            op = own.get(rnd)
            picks = [r for r in match if r["round"] == rnd and r["phase"] == "action" and not r["drone_view"]
                     and r.get("secondary") is not None and r.get("secondary_row")]
            picks = picks[:: max(1, len(picks) // PER_ROUND)][:PER_ROUND]
            masks, crops, seen = [], [], Counter()
            for r in picks:
                f = cap.at(r["video_s"])
                ok = f is not None
                if not ok:
                    continue
                h, w = f.shape[:2]
                mine = read_team(f, layout).split(",")[-1]   # the in-game roster beats the lineup
                if mine:
                    seen[mine] += 1
                roi = crop(f, layout.box(r["secondary_row"].replace("row_", "icon_"), w, h))
                m = icon_mask(roi)
                if m is not None:
                    masks.append(m)
                    crops.append(roi)
            if seen:
                op = seen.most_common(1)[0][0]
            if len(masks) < 3 or not op:
                continue
            # keep the frames that agree with the majority (the held gadget enlarges its row)
            mean = np.mean(masks, axis=0)
            good = [i for i, m in enumerate(masks) if corr(m, mean) > 0.6] or list(range(len(masks)))
            out.append({"src": f"{meta_path.name[:-len('_meta.json')]} m{part} R{rnd}", "op": op,
                        "mask": np.mean([masks[i] for i in good], axis=0),
                        "crop": crops[good[0]]})
    cap.close()
    print(f"{meta_path.name}: {n} lineup reads, {len(out)} rounds with an icon", flush=True)
    return out


def group(items: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for it in items:
        best = max(groups, key=lambda g: corr(it["mask"], np.mean([x["mask"] for x in g], axis=0)), default=None)
        if best is not None and corr(it["mask"], np.mean([x["mask"] for x in best], axis=0)) >= SAME:
            best.append(it)
        else:
            groups.append([it])
    return groups


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("metas", nargs="+", help="scan meta files (<prefix>_meta.json)")
    ap.add_argument("--sheet", default=str(ROOT / "out" / "gadget_groups.png"))
    ap.add_argument("--write", action="store_true", help="save resolved groups as templates")
    ap.add_argument("--cached", action="store_true", help="reuse the per-round icons of the last run")
    a = ap.parse_args()
    cache = Path(a.sheet).with_suffix(".pkl")
    if a.cached and cache.exists():   # note: holds per-round results; rerun without --cached after
                                      # changing how lineups are voted
        items = pickle.loads(cache.read_bytes())
    else:
        items = [it for m in a.metas for it in round_icons(Path(m))]
        cache.write_bytes(pickle.dumps(items))
    groups = group(items)
    rows, templates = [], {}
    for gi, g in enumerate(sorted(groups, key=len, reverse=True)):
        # The gadget most members' operators can take. The operator table can be out of date
        # (the footage shows Hibana and Dokkaebi with Claymores), so a minority that can't
        # take it doesn't veto the label; it's reported instead.
        tally = Counter(gd for x in g for gd in options(x["op"]))
        top = tally.most_common()
        cands = {gd for gd, n in top if n == top[0][1]} if top else set()
        label = next(iter(cands)) if len(cands) == 1 and top[0][1] * 2 > len(g) else None
        given = {LABELS[x["src"]] for x in g if x["src"] in LABELS}
        if len(given) == 1 and not label:
            label = given.pop()
            if any(label not in options(x["op"]) for x in g):
                print(f"    labels file says {label}, but not every operator here can take it")
        elif len(given) > 1:
            print(f"    labels file disagrees within this group: {sorted(given)}")
        if label:
            odd = sorted({x["op"] for x in g if label not in options(x["op"])})
            if odd:
                print(f"    table says {', '.join(odd)} can't take {label}: check operators.json")
        print(f"group {gi}: {len(g)} rounds, ops {sorted({x['op'] for x in g})} -> "
              f"{label or sorted(cands) or 'CONFLICT'}")
        print("    " + "; ".join(f"{x['src'][len('Rainbow 6 Siege_11-21-2026_'):]} {x['op']}" for x in g))
        if label:   # a second group with the same gadget (greyed out at 0, red background) is a variant
            key = label if label not in templates else f"{label}|{sum(k.split('|')[0] == label for k in templates)}"
            templates[key] = (np.mean([x["mask"] for x in g], axis=0) > 0.5).astype(np.uint8)
        tiles = [cv2.resize(x["crop"], (64, 48), interpolation=cv2.INTER_NEAREST) for x in g[:14]]
        strip = np.hstack(tiles + [np.zeros((48, 64, 3), np.uint8)] * (14 - len(tiles)))
        head = np.zeros((48, 220, 3), np.uint8)
        cv2.putText(head, f"{gi}: {label or '?'}", (4, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
        rows.append(np.hstack([head, strip]))
    if rows:
        cv2.imwrite(a.sheet, np.vstack(rows))
        print(f"sheet -> {a.sheet}")
    if a.write and templates:
        p = ROOT / "r6playbook" / "templates" / "gadgets.npz"
        np.savez_compressed(p, **templates)
        print(f"{len(templates)} templates -> {p}: {', '.join(sorted(templates))}")


if __name__ == "__main__":
    main()
