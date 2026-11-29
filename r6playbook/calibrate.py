"""Work out a player's HUD profile from the footage itself."""
from __future__ import annotations

import cv2
import numpy as np

from . import ocr
from .detectors import read_clock
from .layout import Layout, available_layouts, crop, load_layout


def icon_centre(slot) -> float | None:
    """Horizontal centre of the icon in a roster slot, as a fraction of the slot width.
    Measured on pixels that differ strongly from their row (works for any panel colour).
    None when the slot has no icon-like content (e.g. the box lands on plain scenery)."""
    top = slot[:int(slot.shape[0] * 0.75)]
    if top.size == 0:
        return None
    g = cv2.cvtColor(top, cv2.COLOR_BGR2GRAY).astype(float)
    sal = np.abs(g - np.median(g, axis=1, keepdims=True))
    sal[sal < 40] = 0
    if sal.sum() < 1:
        return None
    col = sal.sum(0)
    return float((col * np.arange(len(col))).sum() / col.sum() / len(col))


def frame_fits(frame, layout: Layout) -> bool:
    """True when at least 4 of the 5 enemy slots have an icon centred in their box. Every
    living, dead or unknown enemy shows a centred icon, so the right layout passes on any
    frame with the top bar visible, while a wrong one (other spacing/height) can't line up."""
    h, w = frame.shape[:2]
    centred = 0
    for b in layout.slots("enemy", w, h):
        c = icon_centre(crop(frame, b))
        if c is not None and 0.38 <= c <= 0.56:
            centred += 1
    return centred >= 4


def layout_evidence(frames, layout: Layout) -> float:
    """Frames that fit the layout, plus readable clocks when tesseract is installed."""
    score = 0.0
    for _, f in frames:
        if frame_fits(f, layout):
            score += 1
            if ocr.AVAILABLE and read_clock(f, layout) is not None:
                score += 1
    return score


def detect_layout(frames, candidates: list[str] | None = None) -> tuple[Layout, dict[str, float]]:
    """Pick the profile with the most evidence. Raises if nothing fits."""
    scores = {name: layout_evidence(frames, load_layout(name)) for name in (candidates or available_layouts())}
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        raise RuntimeError("could not recognise the HUD layout in these frames; pass --layout "
                           f"(available: {', '.join(scores)})")
    return load_layout(best), scores
