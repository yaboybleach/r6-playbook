"""Read HUD digits by matching them against templates of the game's own font (no OCR).

The HUD font never changes, so each digit is cut out of the frame, normalised to a small
fixed-size cell and compared with a stored template per digit. This is ~100x faster than
tesseract and doesn't confuse 1 with 7 the way tesseract does.

Templates live in r6hud/templates/<font>.npz and are built from labelled footage by
tools/build_digit_templates.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

TEMPLATE_DIR = Path(__file__).parent / "templates"
CELL_W, CELL_H = 12, 20
CELL_ASPECT = 0.62  # digit cell width / glyph height in a native (unstretched) frame
WHITE = 225         # HUD text is ~245-255; the brightest sky behind it stays below ~200


@dataclass
class Glyph:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2


def white_mask(img, thresh: int = WHITE):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return (g > thresh).astype(np.uint8)


def components(mask) -> list[Glyph]:
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area >= 2:
            out.append(Glyph(int(x), int(y), int(x + w), int(y + h)))
    return sorted(out, key=lambda g: g.x0)


def cell(mask, g: Glyph, stretch: float = 1.0):
    """Fixed-width cell around the glyph (so a narrow '1' stays narrow), resized to CELL_WxCELL_H."""
    cw = max(g.w, int(round(g.h * CELL_ASPECT * stretch)))
    x0 = int(round(g.cx - cw / 2))
    pad = np.zeros((g.h, cw), np.float32)
    src = mask[g.y0:g.y1, max(0, x0):min(mask.shape[1], x0 + cw)].astype(np.float32)
    off = max(0, -x0)
    pad[:, off:off + src.shape[1]] = src
    return cv2.resize(pad, (CELL_W, CELL_H), interpolation=cv2.INTER_AREA)


def _ncc(a, b) -> float:
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


@lru_cache(maxsize=None)
def load_templates(font: str) -> dict[int, np.ndarray]:
    p = TEMPLATE_DIR / f"{font}.npz"
    if not p.exists():
        return {}
    data = np.load(p)
    return {int(k): data[k].astype(np.float32) for k in data.files}


def _shifts(c, n: int = 1):
    """The cell shifted left/right by up to n pixels (zero-filled), to absorb rounding when
    the cell is cut: in a 12 px wide cell a 1 px offset is enough to confuse 0 with 9."""
    out = [c]
    for dx in range(1, n + 1):
        left = np.zeros_like(c)
        left[:, :-dx] = c[:, dx:]
        right = np.zeros_like(c)
        right[:, dx:] = c[:, :-dx]
        out += [left, right]
    return out


def classify(c, templates: dict[int, np.ndarray]) -> tuple[int | None, float, float]:
    """Best digit, its score, and the margin over the runner-up."""
    if not templates:
        return None, 0.0, 0.0
    variants = _shifts(c)
    scores = sorted(((max(_ncc(v, t) for v in variants), d) for d, t in templates.items()), reverse=True)
    best, second = scores[0], scores[1] if len(scores) > 1 else (0.0, None)
    return best[1], best[0], best[0] - second[0]


# ---- clock ------------------------------------------------------------------------------
MIN_SCORE, MIN_MARGIN = 0.6, 0.03  # 0 vs 8 can be as close as ~0.05


def split_clock(img, stretch: float = 1.0):
    """Find the M:SS glyphs in a clock crop. Returns (mask, [minute, tens, units]) or None.

    Digits are the tallest white blobs; the colon is two small blobs stacked between the
    first and second digit. Anything that doesn't fit that pattern (scenery, a hidden
    clock) returns None rather than a guess."""
    mask = white_mask(img)
    comps = components(mask)
    if not comps:
        return None
    hmax = max(g.h for g in comps)
    if hmax < 6:
        return None
    digits = [g for g in comps if g.h >= 0.7 * hmax and g.w <= 1.2 * g.h * stretch]
    dots = [g for g in comps if g.h < 0.4 * hmax and g.w < 0.5 * hmax * stretch]
    if len(digits) != 3:
        return None
    gap_lo, gap_hi = digits[0].x1 - 1, digits[1].x0 + 1
    colon = [d for d in dots if gap_lo <= d.cx <= gap_hi]
    if len(colon) < 2:
        return None
    return mask, digits


def read_clock_digits(img, stretch: float = 1.0) -> tuple[int | None, float]:
    """Clock in seconds from a clock crop, plus the weakest digit score (confidence)."""
    templates = load_templates("clock")
    found = split_clock(img, stretch)
    if not found or not templates:
        return None, 0.0
    mask, digits = found
    vals, conf = [], 1.0
    for g in digits:
        d, score, margin = classify(cell(mask, g, stretch), templates)
        if d is None or score < MIN_SCORE or margin < MIN_MARGIN:
            return None, score
        vals.append(d)
        conf = min(conf, score)
    m, s10, s1 = vals
    if s10 > 5:
        return None, conf
    return m * 60 + s10 * 10 + s1, conf


# ---- gadget counters ----------------------------------------------------------------------
def counter_mask(img):
    """Counter digits are brighter than their bar, but an unusable 0 is dim grey, so the
    cut-off sits halfway between the bar (median of the crop border) and the brightest pixel."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(int)
    border = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
    bg, top = np.median(border), g.max()
    if top - bg < 40:
        return None
    return (g > bg + 0.5 * (top - bg)).astype(np.uint8)


def read_counter_digits(img, stretch: float = 1.0) -> tuple[int | None, float]:
    """A gadget counter (0-99) from its crop, using the clock font templates.

    Takes the tallest blob(s) only, which skips small extras such as the round badge digit
    next to the operator-gadget count. Two adjacent tall blobs are read as a 2-digit number."""
    templates = load_templates("clock")
    if img.size == 0 or not templates:
        return None, 0.0
    mask = counter_mask(img)
    if mask is None:
        return None, 0.0
    comps = components(mask)
    if not comps:
        return None, 0.0
    hmax = max(g.h for g in comps)
    if hmax < 0.4 * img.shape[0]:
        return None, 0.0
    digits = [g for g in comps if g.h >= 0.8 * hmax and g.w <= 1.2 * g.h * stretch]
    # a run of at most two digits, starting at the leftmost tall blob
    run = digits[:1]
    for g in digits[1:]:
        if g.x0 - run[-1].x1 <= 0.4 * hmax and len(run) < 2:
            run.append(g)
    if not run:
        return None, 0.0
    val, conf = 0, 1.0
    for g in run:
        d, score, margin = classify(cell(mask, g, stretch), templates)
        if d is None or score < MIN_SCORE or margin < MIN_MARGIN:
            return None, score
        val, conf = val * 10 + d, min(conf, score)
    return val, conf
