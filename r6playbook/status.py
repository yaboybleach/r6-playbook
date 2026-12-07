"""Status effects on the player's own HUD (docs/plan_detection_scoring.md).

Three things the game shows the player when an ability touches them:

- **Status slots**, right of the health bar: a round icon with a countdown ring. Allies' buffs
  have a blue ring and come first (Rook's armour, Finka, Doc, Thunderbird's Kona, Mute's jammer);
  enemies' debuffs have a red ring and take the next slot (Lion, Snake, Dokkaebi, Deimos).
  Lion's icon has a countdown number beside it, and its disc flashes light grey when the player
  is pinged. The ring's colour says buff or debuff; the glyph inside, matched against templates
  (templates/status_icons.npz), says whose. `status` column: "rook:b|lion:r", "lion:rg" for a
  light grey disc, "?:r" for a glyph without a template.
- **The alert line**, red text above the crosshair: "PINGED BY LION'S EE-ONE-D", "SPOTTED BY
  SCAN", "POSITION REVEALED TO DEIMOS". OCR'd only when red text is there. `alert` column: the
  key of the message (ALERTS), or "other".
- **The killer's operator** on the death card, above "KILLED BY". `death_op` column.

Everything here is read after the match from the player's own recording, never live.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .layout import Layout, crop

GLYPH_SIZE = (20, 20)   # (w, h) every glyph mask is resized to
STATUS_MIN = 0.75       # glyph match needed to name it (below: "?"); different icons score up to 0.63
RING_MIN = 0.03         # share of the ring area in the ring's colour for a slot to count
GLYPH_PX = 8            # coloured pixels needed in the inner box for a glyph
DARK_DISC = 80          # an unrecognised glyph must sit on the dark disc (inner box median below this;
                        # icons 21-69, a red screen tint 91, an empty slot 106, video noise 174)
GREY_DISC = 110         # median brightness of the inner box above this: a light grey disc (Lion's ping flash)
ALERT_MIN = 0.004       # share of the alert box in red text for the line to be read
ALERT_PX = 40

# which ring an icon comes with: a match in the other colour is a misread
BUFFS = frozenset({"finka", "rook", "kona", "mute", "doc"})
DEBUFFS = frozenset({"lion", "snake", "dokkaebi", "deimos", "grim", "jackal"})
WHITE = frozenset({"doc"})    # a white ring: Doc's heal has the player targeted (blue once it heals)

# alert line text -> key (the first that matches, on the letters only)
ALERTS = [
    ("lion_pinged", re.compile(r"LION|EEONE|ONED")),
    ("revealed_to_deimos", re.compile(r"DEIMOS|REVEALED")),
    ("spotted_by_scan", re.compile(r"SPOTTED|BYSCAN")),
]


def white_mask(bgr) -> np.ndarray:
    """Near-white pixels (a white status ring)."""
    b, g, r = (bgr[..., i].astype(np.int16) for i in range(3))
    hi, lo = np.maximum(np.maximum(b, g), r), np.minimum(np.minimum(b, g), r)
    return (lo >= 190) & (hi - lo <= 40)


def colour_masks(bgr) -> tuple[np.ndarray, np.ndarray]:
    """(red, blue) masks of the HUD's saturated status colours (integer rules, same in TS)."""
    b, g, r = (bgr[..., i].astype(np.int16) for i in range(3))
    red = (r >= 150) & (r - np.maximum(g, b) >= 70)
    blue = (b >= 150) & (b - r >= 90)
    return red, blue


def glyph_mask(inner) -> np.ndarray | None:
    """The coloured glyph strokes in a slot's inner box (its inscribed ellipse), resized."""
    if inner.size == 0:
        return None
    red, blue = colour_masks(inner)
    h, w = red.shape
    yy, xx = np.mgrid[0:h, 0:w]
    disc = ((xx + 0.5 - w / 2) / (w / 2)) ** 2 + ((yy + 0.5 - h / 2) / (h / 2)) ** 2 <= 1.0   # not the ring's arcs in the corners
    m = ((red | blue) & disc).astype(np.uint8)
    if m.sum() < GLYPH_PX:
        return None
    # the whole disc, not the glyph's own box: the slot is centred on the icon, and a glyph with a
    # piece missing (a pulse, a flicker) keeps its scale
    return cv2.resize(m.astype(np.float32), GLYPH_SIZE, interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def status_templates() -> dict[str, np.ndarray]:
    p = Path(__file__).parent / "templates" / "status_icons.npz"
    if not p.exists():
        return {}
    with np.load(p) as z:
        return {k: z[k].astype(np.float32) for k in z.files}


def classify_glyph(m: np.ndarray) -> tuple[str | None, float]:
    best: tuple[str | None, float] = (None, 0.0)
    for key, t in status_templates().items():
        a, b = m - m.mean(), t - t.mean()
        den = float(np.sqrt((a * a).sum() * (b * b).sum()))
        s = float((a * b).sum() / den) if den else 0.0
        if s > best[1]:
            best = (key.split("|")[0], s)
    return best


def read_slot(frame, outer, inner) -> str:
    """'name:colour' for one slot ('' when empty). colour: r (debuff), b (buff) or w (a white ring:
    Doc's heal targeting the player), plus g for a
    light grey disc (Lion's ping flash)."""
    ox0, oy0, ox1, oy1 = outer
    win = crop(frame, outer)
    if win.size == 0:
        return ""
    red, blue = colour_masks(win)
    ring = np.ones(red.shape, bool)
    ix0, iy0, ix1, iy1 = (inner[0] - ox0, inner[1] - oy0, inner[2] - ox0, inner[3] - oy0)
    ring[max(0, iy0):max(0, iy1), max(0, ix0):max(0, ix1)] = False
    area = int(ring.sum())
    nr, nb = int((red & ring).sum()), int((blue & ring).sum())
    if area == 0:
        return ""
    if max(nr, nb) >= RING_MIN * area:
        colour = "r" if nr >= nb else "b"
    elif int((white_mask(win) & ring).sum()) >= RING_MIN * area:
        colour = "w"       # only for an icon that comes with a white ring (WHITE), checked below
    else:
        return ""
    ins = crop(frame, inner)
    m = glyph_mask(ins)
    if m is None:
        return ""
    name, score = classify_glyph(m)
    known = bool(name) and score >= STATUS_MIN and name in {"b": BUFFS, "r": DEBUFFS, "w": WHITE}[colour]
    if colour == "w" and not known:
        return ""          # white is everywhere in the background: only a recognised icon counts
    med = int(np.median(cv2.cvtColor(ins, cv2.COLOR_BGR2GRAY)))
    if not known and med >= DARK_DISC:
        return ""
    grey = "g" if med >= GREY_DISC else ""
    return f"{name if known else '?'}:{colour}{grey}"


def read_status(frame, layout: Layout) -> str:
    """The status slots left to right, '|'-joined ('' when none). Slots fill from the left, so
    the first empty one ends the list."""
    h, w = frame.shape[:2]
    out = []
    for outer, inner in layout.status_slots(w, h):
        s = read_slot(frame, outer, inner)
        if not s:
            break
        out.append(s)
    return "|".join(out)


def alert_mask(frame, layout: Layout) -> np.ndarray:
    h, w = frame.shape[:2]
    red, _ = colour_masks(crop(frame, layout.box("alert", w, h)))
    return red


def alert_present(mask: np.ndarray) -> bool:
    n = int(mask.sum())
    return n >= ALERT_PX and n >= ALERT_MIN * mask.size


def alert_key(text: str) -> str:
    letters = re.sub(r"[^A-Z]", "", text.upper())
    if len(letters) < 4:
        return ""
    for key, rx in ALERTS:
        if rx.search(letters):
            return key
    return "other"


def read_alert(mask: np.ndarray) -> str:
    """The alert line's key from its red-text mask (OCR)."""
    from .ocr import ocr
    if not alert_present(mask):
        return ""
    ys, xs = np.nonzero(mask)
    m = mask[max(0, ys.min() - 2):ys.max() + 3, max(0, xs.min() - 2):xs.max() + 3]
    g = np.where(m, 0, 255).astype(np.uint8)          # dark text on white
    g = cv2.resize(g, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    g = cv2.copyMakeBorder(g, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
    return alert_key(ocr(g, 7))


def read_death_op(frame, layout: Layout) -> str:
    """The killer's operator named on the death card ('' when it can't be read)."""
    from .lineup import match_operator
    from .ocr import ocr, prep
    h, w = frame.shape[:2]
    t = ocr(prep(crop(frame, layout.box("death_op", w, h)), 3), 7)
    return match_operator(t) or ""
