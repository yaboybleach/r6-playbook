"""Player motion from two nearby frames (PROTOTYPE, not used in scoring yet).

Tracks ~200 corner points between two shrunken frames 0.1 s apart (HUD and weapon model
masked: they're fixed to the screen) and measures how much the view changed.

What works (checked by eye on Kanal): STILL vs ACTIVE. A median point displacement under
STILL_FLOW px means the view didn't change: standing still, or holding an angle scoped in.
Costs ~4.5 ms per frame pair.

What doesn't yet: telling turning from moving. In theory a turn is a pure rotation (no
parallax) and walking leaves parallax that a rotation can't explain, so fit_rotation's
leftover should separate them. On Kanal it doesn't: over 0.1 s the parallax of walking is
smaller than the tracking noise of a turn (blur), and samples at doorways (known walking)
look like the rest. Residual and zoom are kept as data for when we have labelled moments.
Field of view: a vertical FOV of ~90 deg fits the player's footage best (fit_rotation search).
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
    state: str          # 'still', 'active' or 'unclear' (too little texture to track)
    flow: float
    residual: float
    scale: float
    points: int

    def as_dict(self) -> dict:
        return {"motion": self.state, "flow": round(self.flow, 2), "residual": round(self.residual, 2),
                "zoom": round(self.scale, 3), "points": self.points}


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


def estimate(frame_a, frame_b, layout: Layout) -> Motion:
    full_h, full_w = frame_a.shape[:2]
    a, b = _small(frame_a), _small(frame_b)
    mask = _mask(a.shape, layout, full_w, full_h)
    p0 = cv2.goodFeaturesToTrack(a, maxCorners=150, qualityLevel=0.01, minDistance=6, mask=mask)
    if p0 is None or len(p0) < MIN_POINTS:
        return Motion("unclear", 0.0, 0.0, 0.0, 0 if p0 is None else len(p0))
    p1, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p0, None, winSize=(15, 15), maxLevel=3)
    back, st2, _ = cv2.calcOpticalFlowPyrLK(b, a, p1, None, winSize=(15, 15), maxLevel=3)
    ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm(back - p0, axis=2).ravel() < 1.0)
    p0, p1 = p0[ok].reshape(-1, 2), p1[ok].reshape(-1, 2)
    if len(p0) < MIN_POINTS:
        return Motion("unclear", 0.0, 0.0, 0.0, len(p0))
    flow = float(np.median(np.linalg.norm(p1 - p0, axis=1)))
    H, _ = cv2.findHomography(p0, p1, cv2.RANSAC, 1.0)
    if H is None:
        return Motion("unclear", flow, 0.0, 0.0, len(p0))
    proj = cv2.perspectiveTransform(p0.reshape(-1, 1, 2), H).reshape(-1, 2)
    residual = float(np.median(np.linalg.norm(proj - p1, axis=1)))
    scale = float(np.sqrt(abs(np.linalg.det(H[:2, :2] / H[2, 2]))) - 1.0)
    state = "still" if flow < STILL_FLOW else "active"
    return Motion(state, flow, residual, scale, len(p0))
