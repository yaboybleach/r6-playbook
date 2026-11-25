"""The scene around a fight, from recordings only (plan: docs/plan_scene_model.md, step 2).

This reads the game world, not the HUD, so like player detection it goes through
r6hud.guard: recordings after the match only, never in `r6hud live` (tests/test_guard.py
checks the live code can't reach this module).

Step 2 baseline, no labels: a pretrained depth model (Depth Anything V2 Small) gives a
relative "how far" map per frame. From the frames just before a fight, with the HUD and the
player's own gun left out:
  open_share     share of the view that's far away (open space, long sightlines)
  near_share     share that's close (walls, cover right next to the player)
  angles         sharp near-to-far edges, counted across the view: corners, door frames,
                 holes, where someone can stand hidden
  centre_angles  the same, near the crosshair (the angles the player is walking into)
  centre_far     how far the middle of the screen is (looking down a sightline vs at a wall)
Depth here is relative (no metres): each frame is scaled to its own near and far.
"""
from __future__ import annotations

import numpy as np

from .guard import require_recording

MODEL_ID = "depth-anything/Depth-Anything-V2-Small-hf"
HUD_TOP, HUD_BOTTOM, HUD_SIDE = 0.12, 0.80, 0.03     # the round header, the bottom HUD, the edges
VIEWMODEL = [(0.45, 0.55, 1.0, 1.0), (0.30, 0.70, 0.60, 1.0)]   # the gun and hands (x0, y0, x1, y1)
FAR, NEAR = 0.25, 0.70          # relative depth (0 far .. 1 near) bands
EDGE_STEP = 0.01                # compare depth this far apart (fraction of width)
EDGE_JUMP = 0.25                # a jump this big (relative depth) is an edge
EDGE_ROWS = 0.15                # ... over at least this share of the rows: a vertical edge
EDGE_MERGE = 0.02               # edge columns closer than this are one edge


class DepthModel:
    def __init__(self, device: int | str | None = None):
        import torch
        from transformers import pipeline
        if device is None:
            device = 0 if torch.cuda.is_available() else -1
        self.pipe = pipeline("depth-estimation", model=MODEL_ID, device=device)

    def disparity(self, frame_bgr) -> np.ndarray:
        """Relative inverse depth (larger = nearer), frame-sized."""
        import cv2
        from PIL import Image
        r = self.pipe(Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)))
        d = r["predicted_depth"]
        d = d.squeeze().cpu().numpy() if hasattr(d, "cpu") else np.asarray(d)
        return cv2.resize(d.astype(np.float32), (frame_bgr.shape[1], frame_bgr.shape[0]))


def valid_mask(h: int, w: int) -> np.ndarray:
    m = np.zeros((h, w), bool)
    m[int(HUD_TOP * h):int(HUD_BOTTOM * h), int(HUD_SIDE * w):int((1 - HUD_SIDE) * w)] = True
    for x0, y0, x1, y1 in VIEWMODEL:
        m[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = False
    return m


def measures(disp: np.ndarray) -> dict:
    """The step 2 numbers for one frame's disparity map (see top)."""
    h, w = disp.shape
    m = valid_mask(h, w)
    vals = disp[m]
    lo, hi = np.percentile(vals, 2), np.percentile(vals, 98)
    d = np.clip((disp - lo) / max(hi - lo, 1e-6), 0, 1)
    dv = d[m]
    k = max(2, int(EDGE_STEP * w))
    jump = np.abs(d[:, k:] - d[:, :-k]) > EDGE_JUMP
    both = m[:, k:] & m[:, :-k]
    rows = both.sum(0)
    share = np.where(rows > 0, (jump & both).sum(0) / np.maximum(rows, 1), 0)
    cols = np.nonzero(share >= EDGE_ROWS)[0]
    edges = []
    for x in cols:
        if not edges or x - edges[-1][-1] > EDGE_MERGE * w:
            edges.append([x])
        else:
            edges[-1].append(x)
    centres = [np.mean(e) / w for e in edges]
    cy0, cy1, cx0, cx1 = int(0.40 * h), int(0.60 * h), int(0.45 * w), int(0.55 * w)
    return {"open_share": float((dv < FAR).mean()), "near_share": float((dv > NEAR).mean()),
            "angles": len(edges), "centre_angles": sum(0.30 <= c <= 0.70 for c in centres),
            "centre_far": float(1 - np.median(d[cy0:cy1, cx0:cx1]))}


def fight_scene(video, fights: list[dict], rows: list[dict], before=(3.0, 2.0, 1.0, 0.5),
                model: DepthModel | None = None, log=print) -> list[dict]:
    """The step 2 measures averaged over the on-foot frames `before` s ahead of each fight.
    Recordings only (guard)."""
    import bisect
    import cv2
    path = require_recording(video)
    model = model or DepthModel()
    ts = [r["video_s"] for r in rows]
    cap = cv2.VideoCapture(str(path))
    out = []
    for f in fights:
        per = []
        for b in before:
            t = f["start_s"] - b
            i = bisect.bisect_right(ts, t) - 1
            if i < 0 or rows[i].get("drone_view") in (1, "1", True):
                continue                        # on a drone/camera: not the player's surroundings
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if ok:
                per.append(measures(model.disparity(frame)))
        row = {"fight": f.get("fight"), "frames": len(per)}
        for k in ("open_share", "near_share", "angles", "centre_angles", "centre_far"):
            row[k] = round(float(np.mean([p[k] for p in per])), 3) if per else None
        out.append(row)
    cap.release()
    return out
