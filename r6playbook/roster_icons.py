"""Which operator is in each roster slot of the round header, from its icon.

The icons in the round header are the same artwork as the ones on the lineup cards (next to
each operator's name), so templates are learned from lineup screens, labelled by the OCR'd
name (tools/learn_operator_icons.py), and stored in r6playbook/templates/operator_icons.npz at
720p scale. Operators not seen in footage yet use starter templates cut from Ubisoft's badge
images (r6playbook import-operators --icons). Note the footage templates carry the stretch of the
footage they came from (3:2 stretched so far); starters are cut for the layout being read.

The in-game roster is the ground truth for who played what: players can still switch
operator after the lineup cards stop showing (the screen moves on to loadouts).

Own-team slots only for now. The player's own slot is the last one (next to the score).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .layout import Layout, crop
from .lineup import CARD_W, CARDS_X, _x, _y

TEMPLATES = Path(__file__).parent / "templates" / "operator_icons.npz"
# The icon tile on a lineup card, at 1280x720 (inner part, clear of the photo behind it).
CARD_ICON_X = (14, 40)
CARD_ICON_Y = (472, 492)
SCALES = (0.9, 1.0, 1.1)
MIN_SCORE = 0.7          # a match below this is no match (dead/greyed icons, '?', junk)
MIN_MARGIN = 0.05        # and it must beat the next operator by this much


def card_icon(frame, slot: int):
    """The icon tile of lineup card `slot`, resized to 720p scale (width as in the frame)."""
    h, w = frame.shape[:2]
    x = CARDS_X[slot]
    roi = frame[_y(CARD_ICON_Y[0], h):_y(CARD_ICON_Y[1], h), _x(x + CARD_ICON_X[0], w):_x(x + CARD_ICON_X[1], w)]
    return _to_720(roi, h)


def _to_720(img, h: int):
    if h == 720 or img.size == 0:
        return img
    f = 720 / h
    return cv2.resize(img, (max(1, round(img.shape[1] * f)), max(1, round(img.shape[0] * f))),
                      interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def templates() -> dict[str, np.ndarray]:
    if not TEMPLATES.exists():
        return {}
    with np.load(TEMPLATES) as z:
        return {k: z[k] for k in z.files}


STARTERS = Path(__file__).parent / "templates" / "operator_icons_starter.npz"
# Where the footage crop sits on a square badge (fit on 20 operators, 2026-11-24): the badge is
# BADGE_H px tall at 720p and the crop starts 6 px in, 26 x 20 px on 3:2-stretched footage.
BADGE_H = 34
CROP_X = (6 / (34 * 1.185185), 32 / (34 * 1.185185))   # fractions of the badge width
CROP_Y = (6 / 34, 26 / 34)


@lru_cache(maxsize=4)
def starter_templates(stretch: float = 1.0) -> dict[str, np.ndarray]:
    """Templates made from the imported badges (r6playbook import-operators --icons), cut and
    scaled like the footage ones for a layout with this horizontal stretch."""
    if not STARTERS.exists():
        return {}
    out = {}
    with np.load(STARTERS) as z:
        for k in z.files:
            b = z[k]
            w = round(BADGE_H * stretch)
            big = cv2.resize(b, (w, BADGE_H), interpolation=cv2.INTER_AREA)
            out[k] = big[round(CROP_Y[0] * BADGE_H):round(CROP_Y[1] * BADGE_H),
                         round(CROP_X[0] * w):round(CROP_X[1] * w)]
    return out


def all_templates(stretch: float = 1.0) -> dict[str, np.ndarray]:
    """Footage-learned templates, plus starters for operators not seen in footage yet."""
    return {**starter_templates(stretch), **templates()}


def clear_cache():
    templates.cache_clear()
    starter_templates.cache_clear()
    _scaled.clear()
    _last_slots.clear()


_scaled: dict = {}       # (template id, scale) -> the template resized (made once, not per frame)
_last_slots: dict = {}   # (side, slot) -> (crop, result): a slot that hasn't changed isn't matched again
SAME_SLOT = 2.0          # mean absolute pixel difference under which a slot crop counts as unchanged


def _resized(t, s):
    k = (id(t), t.shape, s)
    tt = _scaled.get(k)
    if tt is None:
        tt = _scaled[k] = cv2.resize(t, (max(4, round(t.shape[1] * s)), max(4, round(t.shape[0] * s))),
                                     interpolation=cv2.INTER_AREA)
    return tt


def match_slot(slot_img, tpl: dict[str, np.ndarray] | None = None) -> tuple[str | None, float]:
    """(operator slug, score) for one roster slot crop (720p scale), or (None, best score)."""
    tpl = templates() if tpl is None else tpl
    if slot_img.size == 0 or not tpl:
        return None, 0.0
    scores = []
    for slug, t in tpl.items():
        best = -1.0
        for s in SCALES:
            tt = _resized(t, s)
            if tt.shape[0] > slot_img.shape[0] or tt.shape[1] > slot_img.shape[1]:
                continue
            best = max(best, float(cv2.matchTemplate(slot_img, tt, cv2.TM_CCOEFF_NORMED).max()))
        scores.append((best, slug))
    scores.sort(reverse=True)
    top, slug = scores[0]
    second = scores[1][0] if len(scores) > 1 else -1.0
    return (slug if top >= MIN_SCORE and top - second >= MIN_MARGIN else None), top


def read_team(frame, layout: Layout, side: str = "own") -> str:
    """'slug,slug,,slug,slug' for the roster slots ('' where no icon matched)."""
    tpl = all_templates(layout.stretch)
    if not tpl:
        return ""
    h, w = frame.shape[:2]
    out = []
    for i, b in enumerate(layout.slots(side, w, h)):
        slot = _to_720(crop(frame, b), h)
        slot = slot[:int(slot.shape[0] * 0.8)]
        key = (side, i, id(tpl))
        prev = _last_slots.get(key)
        if prev is not None and prev[0].shape == slot.shape and slot.size and                 float(cv2.absdiff(prev[0], slot).mean()) < SAME_SLOT:
            out.append(prev[1])
            continue
        r = match_slot(slot, tpl)[0] or ""
        _last_slots[key] = (slot.copy(), r)
        out.append(r)
    return ",".join(out)
