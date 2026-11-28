"""Player motion from two frames 0.1 s apart: still, turning, or moving (PROTOTYPE, not scored).

Tracks ~200 corner points between two shrunken frames (HUD and weapon model masked: they're
fixed to the screen), then fits the pure rotation (a turn, vertical FOV ~90 deg, fitted from
the player's footage) that best maps one set onto the other. What a rotation can't explain is
the player moving: near objects slide further than far ones (parallax, 90th-percentile
leftover) and walking forward makes the view expand from the centre (divergence).

Checked against moments the player labelled (tools/motion_eval.py): 88% of samples right
after smoothing, every window's majority right. The thresholds were tuned on those same
moments, so they need new labels to confirm. Known weak spots: very fast flicks (blur looks
like parallax), strafing past far walls (little parallax), smoke/dark (too few points).
~4.5 ms per frame pair.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .layout import Layout

WIDTH = 320                     # frames are shrunk to this width
STILL_FLOW = 0.6                # px at WIDTH: below this the view barely changed
MIN_POINTS = 25

# Screen areas that move with the camera, not the world (fractions of the frame):
# the weapon model and hands (bottom right / bottom centre), plus every HUD element.
VIEWMODEL = [(0.45, 0.55, 1.0, 1.0), (0.30, 0.70, 0.60, 1.0)]


@dataclass
class Motion:
    state: str          # 'still', 'turning', 'moving' or 'unclear' (too little texture)
    flow: float         # median point displacement, px at WIDTH
    parallax: float     # 90th-percentile leftover after the best pure rotation, px
    divergence: float   # leftover pointing away from the centre (forward motion), px
    points: int

    def as_dict(self) -> dict:
        return {"motion": self.state, "flow": round(self.flow, 2), "parallax": round(self.parallax, 2),
                "divergence": round(self.divergence, 2), "points": self.points}


def _mask(shape, layout: Layout, full_w: int, full_h: int) -> np.ndarray:
    h, w = shape
    m = np.full((h, w), 255, np.uint8)
    sx, sy = w / full_w, h / full_h
    for name in layout.elements:
        x0, y0, x1, y1 = layout.box(name, full_w, full_h)
        m[max(0, int(y0 * sy) - 2):int(y1 * sy) + 2, max(0, int(x0 * sx) - 2):int(x1 * sx) + 2] = 0
    for fx0, fy0, fx1, fy1 in VIEWMODEL:
        m[int(fy0 * h):int(fy1 * h), int(fx0 * w):int(fx1 * w)] = 0
    m[:int(0.10 * h)] = 0          # top bar (roster, clock, header)
    return m


def _small(frame):
    h, w = frame.shape[:2]
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, (WIDTH, int(round(h * WIDTH / w))), interpolation=cv2.INTER_AREA)


def tracked_points(frame_a, frame_b, layout: Layout):
    """Matched points (p0, p1) in shrunken-frame pixels, HUD/weapon masked, forward-backward
    checked. None when the view has too little texture (smoke, dark, flash)."""
    full_h, full_w = frame_a.shape[:2]
    a, b = _small(frame_a), _small(frame_b)
    mask = _mask(a.shape, layout, full_w, full_h)
    p0 = cv2.goodFeaturesToTrack(a, maxCorners=200, qualityLevel=0.01, minDistance=6, mask=mask)
    if p0 is None or len(p0) < MIN_POINTS:
        return None
    p1, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p0, None, winSize=(15, 15), maxLevel=3)
    back, st2, _ = cv2.calcOpticalFlowPyrLK(b, a, p1, None, winSize=(15, 15), maxLevel=3)
    ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back - p0, axis=2).ravel() < 1.0)
    p0, p1 = p0[ok].reshape(-1, 2), p1[ok].reshape(-1, 2)
    return (p0, p1, a.shape) if len(p0) >= MIN_POINTS else None


def rays(p, shape, focal: float, stretch: float) -> np.ndarray:
    """Pixel points -> unit view rays. focal in shrunken-frame pixels (vertical); the x axis
    is un-stretched first (3:2 stretched footage)."""
    h, w = shape
    x = (p[:, 0] - w / 2) / stretch
    y = p[:, 1] - h / 2
    v = np.stack([x, y, np.full(len(p), focal)], axis=1)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def fit_rotation(u0: np.ndarray, u1: np.ndarray, keep: float = 0.7, rounds: int = 3):
    """Rotation R with R @ u0 ~ u1 (Kabsch), refit on the best `keep` share of points so moving
    enemies and tracking slips don't drag it. Returns (R, per-point angular error, radians)."""
    idx = np.arange(len(u0))
    for _ in range(rounds):
        H = u0[idx].T @ u1[idx]
        U, _, Vt = np.linalg.svd(H)
        D = np.diag([1, 1, np.sign(np.linalg.det(Vt.T @ U.T))])
        R = Vt.T @ D @ U.T
        err = np.arccos(np.clip(np.sum((u0 @ R.T) * u1, axis=1), -1, 1))
        idx = np.argsort(err)[:max(MIN_POINTS, int(len(err) * keep))]
    return R, err


VFOV = 90.0             # vertical field of view (deg); fits the player's footage best
MOVE_DIVERGENCE = 0.3   # px: the view expanding from the centre after removing the turn
MOVE_PARALLAX = 4.8     # px: 90th-percentile leftover after the turn (near objects slide)


def estimate(frame_a, frame_b, layout: Layout) -> Motion:
    """Still / turning / moving for two frames ~0.1 s apart.

    Fit the pure rotation (a turn) that best maps the first frame's points onto the second's.
    Moving shows up in what the rotation can't explain: near objects slide further than far
    ones (the 90th-percentile leftover, 'parallax'), and walking forward makes the view expand
    from the centre ('divergence'). Labelled Kanal moments: moving 6.6-8.2 px / +0.38..+0.85;
    turning or holding 1.3-2.9 px / 0.00..0.06; still ~0."""
    tp = tracked_points(frame_a, frame_b, layout)
    if tp is None:
        return Motion("unclear", 0.0, 0.0, 0.0, 0)
    p0, p1, shape = tp
    flow = float(np.median(np.linalg.norm(p1 - p0, axis=1)))
    if flow < STILL_FLOW:
        return Motion("still", flow, 0.0, 0.0, len(p0))
    focal = (shape[0] / 2) / np.tan(np.radians(VFOV) / 2)
    u0, u1 = rays(p0, shape, focal, layout.stretch), rays(p1, shape, focal, layout.stretch)
    R, err = fit_rotation(u0, u1)
    ur = u0 @ R.T
    pred = np.stack([ur[:, 0] / ur[:, 2] * focal * layout.stretch + shape[1] / 2,
                     ur[:, 1] / ur[:, 2] * focal + shape[0] / 2], axis=1)
    out = (p0 - [shape[1] / 2, shape[0] / 2])
    out /= np.linalg.norm(out, axis=1, keepdims=True) + 1e-6
    divergence = float(np.median(np.sum((p1 - pred) * out, axis=1)))
    parallax = float(np.percentile(err, 90) * focal)
    state = "moving" if divergence > MOVE_DIVERGENCE or parallax > MOVE_PARALLAX else "turning"
    return Motion(state, flow, parallax, divergence, len(p0))


def smooth(states: list[str]) -> list[str]:
    """Majority of each sample and its neighbours (unclear samples don't vote): single-sample
    blips (a scope swaying, a tracking slip) don't flip the call."""
    from collections import Counter
    out = []
    for i in range(len(states)):
        w = [x for x in states[max(0, i - 1):i + 2] if x != "unclear"]
        out.append(Counter(w).most_common(1)[0][0] if w else "unclear")
    return out


SEEK_S = 10.0           # fill_motion: a row further ahead than this is reached by seeking
MOTION_GAP = 0.1        # s between the two frames compared


def paired(layout: Layout, out: dict):
    """on_pair for VideoSource(pair_gap=MOTION_GAP): the motion state of each sample, by time."""
    def on_pair(t, a, b):
        out[t] = estimate(a, b, layout).state if a is not None and b is not None else "unclear"
    return on_pair


def fill_motion(video_path: str, rows: list[dict], layout: Layout, gap: float = MOTION_GAP) -> int:
    """Add a 'motion' column (still / turning / moving / unclear, or 'drone' on a drone or
    camera) to rows that lack it, in one sequential pass: each row's frame is compared with the
    frame `gap` s later. Rows read with a pair (paired(), during the main read) already carry
    their result and need no frames; for the rest it jumps ahead instead of decoding the whole
    gap when the next row is far. Returns how many rows were filled."""
    todo = sorted((r for r in rows if not r.get("motion")), key=lambda r: r["video_s"])
    n = 0
    for r in todo:
        pre = r.pop("_motion", None)
        if r.get("drone_view"):
            r["motion"] = "drone"
        elif pre is not None:
            r["motion"] = pre
            n += 1
    for r in rows:
        r.pop("_motion", None)
    todo = [r for r in todo if not r.get("motion")]
    if not todo:
        return n
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    pos = 0
    far = int(SEEK_S * fps)

    def read_at(i):
        nonlocal pos
        if i < pos or i - pos > far:
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            pos = i
        while pos < i and cap.grab():
            pos += 1
        ok, f = cap.read()
        pos += 1
        return f if ok else None

    try:
        for r in todo:
            a = read_at(int(round(r["video_s"] * fps)))
            b = read_at(int(round((r["video_s"] + gap) * fps)))
            r["motion"] = estimate(a, b, layout).state if a is not None and b is not None else "unclear"
            n += 1
    finally:
        cap.release()
    return n
