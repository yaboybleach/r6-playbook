"""Kill feed entries followed over time, so each kill counts once.

Counting the HUD model's kill feed boxes frame by frame (events.killfeed_events) was right only
about half the time: a box missed for a frame looks like an entry leaving, and the same entry
read twice looks like two. Here each entry is followed as an object instead:

- an entry keeps its width for its whole life (the two player names don't change), and keeps
  its right edge once it has slid in;
- new entries appear at the bottom and push older ones up, and when one expires the others
  close the gap: an entry moves a row or two at a time, up or down;
- it stays about 5 s.

Each frame's boxes are paired one to one with the live tracks (seen in the last TRACK_GAP s),
cheapest first: same width, same row or higher. A box left over starts a new track. A track
is a kill when it was seen at least MIN_SEEN times, and its side (an enemy died, or someone on your team) is
the confidence-weighted vote over its boxes (the side flips on single frames).

Input: <prefix>_killfeed.jsonl from tools/killfeed_boxes.py, or live boxes from the HUD model.
"""
from __future__ import annotations

from dataclasses import dataclass, field

TRACK_GAP = 1.6          # s an entry may go unseen and still be the same entry
WIDTH_TOL = 0.02         # of the frame width
ROW = 0.03               # one feed row, as a share of the frame height
MIN_CONF = 0.45          # weaker boxes are ignored (junk on walls, prep-phase messages)
MIN_SEEN = 3             # an entry stays ~5 s: 10+ frames at 2 fps; 1-2 sightings are glitches
SURE_CONF = 0.8          # and at least one box this sure (real entries: 0.85-0.93; junk at round start: 0.6-0.75)
SURE_TWICE = 0.88         # twice is enough when one box is this sure (spectating is read at ~1 fps)
MAX_LIFE = 6.0           # s: an entry stays 5-5.5 s (107 tracks, 9 matches). Longer = a new entry
                         # took the same row with the same width (same killer, similar names)
SLIDING = 0.995          # x1 at the screen edge: the entry is still sliding in (width not final)


@dataclass
class Track:
    first: float
    last: float
    y: float
    width: float | None
    votes: dict = field(default_factory=lambda: {"E": 0.0, "A": 0.0})
    seen: int = 0
    best: float = 0.0

    @property
    def side(self) -> str:
        return "E" if self.votes["E"] >= self.votes["A"] else "A"

    @property
    def real(self) -> bool:
        return self.best >= SURE_CONF and (self.seen >= MIN_SEEN or (self.seen >= 2 and self.best >= SURE_TWICE))


def _merge(boxes: list) -> list:
    """One box per row: overlapping boxes (the model sometimes gives both sides) are merged,
    keeping the confidence per side."""
    rows: list[dict] = []
    for side, conf, x0, y0, x1, y1 in sorted(boxes, key=lambda b: -b[1]):
        if conf < MIN_CONF:
            continue
        for r in rows:
            if min(y1, r["y1"]) - max(y0, r["y0"]) > 0.5 * (y1 - y0):
                r["votes"][side] = max(r["votes"].get(side, 0.0), conf)
                break
        else:
            rows.append({"x0": x0, "x1": x1, "y0": y0, "y1": y1, "conf": conf, "votes": {side: conf}})
    return rows


def _cost(b: dict, w, k: Track, t: float) -> float | None:
    """How well box b continues track k (lower is better), None when it can't: the entry
    moved down, or its width changed."""
    dy = k.y - b["y0"]                      # > 0: moved up (a new entry below), < 0: down (one below expired)
    if abs(dy) > 2.5 * ROW:
        return None
    if t - k.first > MAX_LIFE:
        return None
    if w is not None and k.width is not None:
        dw = abs(w - k.width)
        if dw > WIDTH_TOL:
            return None
    else:
        dw = WIDTH_TOL / 2                  # sliding in: no width yet
    return dw / WIDTH_TOL + abs(dy) / ROW


def track(frames: list[dict]) -> list[Track]:
    """frames: [{'t': s, 'kf': [[side, conf, x0, y0, x1, y1], ...]}] in time order (one per
    frame read, empty 'kf' included: a frame with nothing is information too). Returns every
    track, real or not."""
    tracks: list[Track] = []
    for fr in frames:
        t = fr["t"]
        active = [k for k in tracks if t - k.last <= TRACK_GAP]
        boxes = _merge(fr["kf"])
        widths = [None if b["x1"] >= SLIDING else b["x1"] - b["x0"] for b in boxes]
        pairs = sorted((c, i, j) for i, b in enumerate(boxes) for j, k in enumerate(active)
                       if (c := _cost(b, widths[i], k, t)) is not None)
        got: dict = {}
        used: set = set()
        for c, i, j in pairs:                   # cheapest pairs first, one to one
            if i not in got and j not in used:
                got[i] = active[j]
                used.add(j)
        for i, b in enumerate(boxes):
            k = got.get(i)
            if k is None:
                k = Track(first=t, last=t, y=b["y0"], width=widths[i])
                tracks.append(k)
            k.last, k.y = t, b["y0"]
            if widths[i] is not None and k.width is None:
                k.width = widths[i]
            k.seen += 1
            k.best = max(k.best, b["conf"])
            for s, c in b["votes"].items():
                k.votes[s] += c
    return _join(tracks)


def _join(tracks: list[Track]) -> list[Track]:
    """An entry lost for a moment and picked up again as a new track (same width and side,
    starting right after the first ended) is one entry."""
    out: list[Track] = []
    for k in sorted(tracks, key=lambda k: k.first):
        prev = next((p for p in reversed(out) if 0 <= k.first - p.last <= TRACK_GAP and p.side == k.side
                     and k.last - p.first <= MAX_LIFE
                     and p.width is not None and k.width is not None and abs(p.width - k.width) <= WIDTH_TOL
                     and abs(k.y - p.y) <= 2.5 * ROW), None)
        if prev is None:
            out.append(k)
            continue
        prev.last, prev.y, prev.seen, prev.best = k.last, k.y, prev.seen + k.seen, max(prev.best, k.best)
        for s, c in k.votes.items():
            prev.votes[s] += c
    return out


def kills(frames: list[dict], live_at=None) -> list[dict]:
    """Kill feed deaths: [{'video_s': first seen, 'side': 'E' or 'A', 'conf': best}] for real
    tracks. live_at(t) -> bool, when given, keeps only tracks that started in the live round."""
    out = []
    for k in track(frames):
        if k.real and (live_at is None or live_at(k.first)):
            out.append({"video_s": k.first, "side": k.side, "conf": round(k.best, 2), "seen": k.seen})
    return sorted(out, key=lambda d: d["video_s"])


# Boxes as a frames-CSV column ('kf_boxes'): "E91:744,261,959,292|A88:..." (side, confidence in
# %, x0, y0, x1, y1 in thousandths of the frame), "-" for an empty feed (so a filled column
# isn't mistaken for a missing one), None/"" when the frame wasn't read.
def encode_boxes(boxes) -> str:
    if not boxes:
        return "-"
    return "|".join(f"{s}{round(c * 100)}:" + ",".join(str(round(v * 1000)) for v in (x0, y0, x1, y1))
                    for s, c, x0, y0, x1, y1 in boxes)


def decode_boxes(text) -> list | None:
    if text in (None, ""):
        return None
    if text == "-":
        return []
    out = []
    for part in str(text).split("|"):
        head, coords = part.split(":")
        x0, y0, x1, y1 = (int(v) / 1000 for v in coords.split(","))
        out.append([head[0], int(head[1:]) / 100, x0, y0, x1, y1])
    return out


def frames_from_rows(rows: list[dict]) -> list[dict]:
    """Tracker input from frame rows that have a kill feed reading (kf_boxes)."""
    out = []
    for r in rows:
        b = decode_boxes(r.get("kf_boxes"))
        if b is not None:
            out.append({"t": r["video_s"], "kf": b})
    return out
