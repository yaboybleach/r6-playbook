"""Per-frame HUD readers. Each takes a BGR frame and a Layout and returns a plain value."""
from __future__ import annotations

import re
from pathlib import Path
from functools import lru_cache

import cv2
import numpy as np

from .digits import load_templates, read_clock_digits, read_counter_digits, read_number
from .layout import Layout, crop
from .ocr import ocr, prep

POPUP_TOKENS = [
    ("Drone Destroyed", ("drone",)), ("Camera Destroyed", ("camera",)),
    ("Gadget Destroyed", ("gadget",)), ("Razorbloom", ("razor", "bloom")),
    ("Head Shot", ("headshot", "head sh")), ("Center Denied", ("denied", "center")),
    ("Enemy Identified", ("identif", "enemy id")), ("Reinforced", ("reinforc",)),
    ("Kill", ("kill",)), ("Assist", ("assist",)),
]


def _roi(frame, layout: Layout, name: str):
    h, w = frame.shape[:2]
    return crop(frame, layout.box(name, w, h))


# ---- OCR readers ---------------------------------------------------------------------
def read_clock(frame, layout: Layout) -> int | None:
    """Round clock in seconds, or None if it can't be read. Uses digit templates when they
    exist (fast, exact); tesseract only as a fallback for a setup without templates."""
    if load_templates("clock"):
        return read_clock_digits(_roi(frame, layout, "clock"), layout.stretch)[0]
    return read_clock_ocr(frame, layout)


def read_clock_ocr(frame, layout: Layout) -> int | None:
    t = ocr(prep(_roi(frame, layout, "clock")), 7, "0123456789:").replace(" ", "")
    m = re.fullmatch(r"(\d):?(\d{2})", t)
    if not m or int(m.group(2)) > 59:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


VERSUS_BOX = (0.40, 0.20, 0.60, 0.33)     # x0, y0, x1, y1: the "4 VS 3" banner after a death


def versus_present(frame) -> bool:
    """The big white "N VS M" banner is on screen (cheap: a share of bright pixels)."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = VERSUS_BOX
    g = cv2.cvtColor(frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)], cv2.COLOR_BGR2GRAY)
    if not g.size:
        return False
    # bright strokes with a dark edge (text, not sky or a lamp), centred like the banner
    edge = g.astype(int) - cv2.erode(g, np.ones((3, 3), np.uint8)).astype(int) > 60
    txt = (g > 225) & edge
    share = txt.mean()
    if not 0.004 < share < 0.08:
        return False
    ys, xs = np.nonzero(txt)
    return bool(0.35 < xs.mean() / g.shape[1] < 0.65 and (ys.max() - ys.min()) < 0.8 * g.shape[0])


def read_versus(frame) -> str:
    """'4v3' from the banner shown after each death (your team first), or ''. Exact counts,
    unlike the rosters, whose dead marks can lag."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = VERSUS_BOX
    t = ocr(prep(frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)], 2, 200), 7).upper()
    m = re.search(r"(?<!\d)([0-5])\s*V\s*[S5]\s*([0-5])(?!\d)", t)
    return f"{m.group(1)}v{m.group(2)}" if m else ""


def read_round_label(frame, layout: Layout) -> str:
    """'ROUND 7', 'MATCH POINT', ... (upper-cased), or ''."""
    t = ocr(prep(_roi(frame, layout, "round_label"), 3), 7)
    t = re.sub(r"[^A-Za-z0-9 ]", "", t).strip().upper()
    return t if len(t) >= 5 else ""


def read_counter(frame, layout: Layout, name: str) -> int | None:
    """Gadget counter value. Uses digit templates when they exist, tesseract otherwise."""
    if load_templates("clock"):
        return read_counter_digits(_roi(frame, layout, name), layout.stretch)[0]
    return read_counter_ocr(frame, layout, name)


def read_health(frame, layout: Layout) -> int | None:
    """Player health (the large number bottom left; the '/max' after it is ignored). White
    normally; red for a moment after taking damage, so red digits are read too (missing those
    hid most damage that mattered: 2026-11-25, clip review)."""
    roi = _roi(frame, layout, "health")
    v = read_number(roi, layout.stretch, 3, "light")[0]
    if v is None and roi.size:
        b, g, r = (roi[..., i].astype(int) for i in range(3))
        red = (r > 150) & (r - np.maximum(g, b) > 70)
        if red.mean() > 0.01:
            white = np.zeros_like(roi)
            white[red] = 255            # the red digits as white strokes, for the same templates
            v = read_number(white, layout.stretch, 3, "light")[0]
    return v


def weapon_rows(frame, layout: Layout) -> dict[int, tuple[int, int]]:
    """Vertical extent (y0, y1) of the weapon 1 and 2 rows, found from their white key badges.

    The rows move: selecting the operator gadget enlarges its row and pushes both weapon rows
    down. The badges ('1', '2') always sit in the same column, so the two lowest square white
    blobs in that column mark the rows. Falls back to the fixed ammo boxes if they aren't found."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = layout.box("key_badges", w, h)
    strip = frame[max(0, y0):y1, max(0, x0):x1]
    out = {}
    if strip.size:
        mask = (cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY) > 200).astype(np.uint8)
        n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        size = 0.028 * h * layout.scale  # badge height, ~20 px at 720p
        badges = [(y, hh) for x, y, ww, hh, _ in stats[1:n]
                  if 0.6 * size <= hh <= 1.6 * size and 0.6 * hh <= ww <= 1.6 * hh * layout.stretch]
        badges.sort()
        if len(badges) >= 2:
            for slot, (by, bh) in zip((1, 2), badges[-2:]):
                cy = y0 + by + bh / 2
                # sanity check: near where that row normally is (a hidden badge would otherwise
                # make us take the gadget's badge for weapon 1)
                fy0, fy1 = layout.box(f"ammo_{slot}", w, h)[1::2]
                if abs(cy - (fy0 + fy1) / 2) <= 0.03 * h:
                    out[slot] = (int(cy - 0.85 * bh), int(cy + 0.85 * bh))
    return out


def read_ammo(frame, layout: Layout, slot: int, rows: dict | None = None) -> int | None:
    """Magazine count of weapon slot 1 or 2. The selected weapon's row is a light bar with
    larger dark digits, the other a dark bar with light digits; both are handled."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = layout.box(f"ammo_{slot}", w, h)
    rows = weapon_rows(frame, layout) if rows is None else rows
    if slot in rows:
        y0, y1 = rows[slot]
    return read_number(crop(frame, (x0, y0, x1, y1)), layout.stretch, 3, "auto")[0]


def read_counter_ocr(frame, layout: Layout, name: str) -> int | None:
    """Polarity comes from the crop border (background), so bright scenes behind the bar
    don't invert the result. Votes over three tesseract page modes."""
    g = cv2.cvtColor(_roi(frame, layout, name), cv2.COLOR_BGR2GRAY)
    if g.size == 0:
        return None
    g = cv2.resize(g, None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC)
    g = cv2.GaussianBlur(g, (5, 5), 0)
    _, b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    edge = np.concatenate([b[0], b[-1], b[:, 0], b[:, -1]])
    if edge.mean() < 127:
        b = 255 - b
    b = cv2.copyMakeBorder(b, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
    votes: dict[int, int] = {}
    for psm in (10, 7, 8):
        t = ocr(b, psm, "0123456789")
        if t.isdigit() and len(t) <= 2:
            votes[int(t)] = votes.get(int(t), 0) + 1
    return max(votes, key=votes.get) if votes else None


def read_callout(frame, layout: Layout) -> list[str]:
    """Raw OCR reads of the room callout, one per preprocessing. The callout is white text
    drawn straight over the scene: a fixed white cut-off works best outdoors, Otsu on some
    indoor frames. r6playbook.callouts picks whichever read matches a real room name."""
    roi = _roi(frame, layout, "callout")
    if roi.size == 0:
        return []
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    white = cv2.copyMakeBorder(np.where(g > 190, 0, 255).astype(np.uint8), 10, 10, 10, 10,
                               cv2.BORDER_CONSTANT, value=255)
    reads = []
    for img in (white, prep(roi, 4)):
        t = re.sub(r"[^A-Za-z0-9' ]", "", ocr(img, 7)).strip()
        if len(t) >= 4:
            reads.append(t)
    return reads


def read_map_name(frame, layout: Layout) -> str | None:
    """Map slug ('clubhouse', 'kafedostoyevsky') from the operator-select screen, else None.
    Cheap check first: the name is large white text on a dark bar. A short name covers
    little of the box ('VILLA' is 4.6% bright pixels), so the floor is low."""
    from .callouts import match_map_name
    roi = _roi(frame, layout, "map_name")
    if roi.size == 0:
        return None
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    if not (0.02 < (g > 200).mean() < 0.5 and np.median(g) < 90):
        return None
    return match_map_name(ocr(prep(roi, 3), 7))


def read_death(frame, layout: Layout) -> str:
    """Killer's name when the 'KILLED BY' card is on screen, else ''."""
    t = ocr(prep(_roi(frame, layout, "death"), 3), 6)
    m = re.search(r"killed\s*by\s*(.+)", t.replace("\n", " "), re.I)
    return clean_name(m.group(1)) if m else ""


def clean_name(text: str) -> str:
    """First username-like token (letters, digits, . _ -), dropping OCR junk around it."""
    m = re.search(r"[A-Za-z0-9][A-Za-z0-9._-]{2,}", text)
    return m.group(0) if m else ""


KILL_LINE = re.compile(r"[^a-z]*k[a-z]?[il1|]{1,2}[^a-z]*")   # "Kill", and misreads like "Kall"


def read_popups(frame, layout: Layout) -> list[str]:
    """Score pop-up labels, one per line, top to bottom. Pop-ups are white text: keep only
    bright pixels, OCR the block, then match each line.

    Every kill gets its own "+100 / Kill" entry and a quick second kill stacks a new one above
    the first, so "Kill" can appear more than once: it's kept once per line, while other labels
    are kept once. Bonus lines ("Head Shot +20") are separate from the kill line. "Kill Assist"
    is an assist, not a kill."""
    g = cv2.cvtColor(_roi(frame, layout, "popups"), cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    _, g = cv2.threshold(g, 200, 255, cv2.THRESH_BINARY)
    found: list[str] = []
    for line in ocr(255 - g, 6).lower().splitlines():
        if not line.strip():
            continue
        if "assist" in line:
            label = "Assist"
        elif KILL_LINE.fullmatch(line) or re.search(r"kill", line):
            label = "Kill"
        else:
            label = next((lab for lab, toks in POPUP_TOKENS if lab not in ("Kill", "Assist")
                          and any(t in line for t in toks)), None)
        if label and (label == "Kill" or label not in found):
            found.append(label)
    return found


# ---- image-only readers (no OCR) -------------------------------------------------------
PLANT_RED = 0.55     # share of the clock box that's saturated red once the defuser is down


def is_planted(frame, layout: Layout) -> bool:
    """The defuser is planted: the round clock box turns solid red with the site letter in a
    diamond (checked on the team's footage, 2026-11-25)."""
    hsv = cv2.cvtColor(_roi(frame, layout, "clock"), cv2.COLOR_BGR2HSV)
    if hsv.size == 0:
        return False
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    red = ((h < 8) | (h > 172)) & (s > 70) & (v > 90)
    return bool(red.mean() > PLANT_RED)
def is_drone_view(frame, layout: Layout) -> bool:
    """Drone/camera view: the selector bar with a Q keycap (white outline) at 7-15% of its
    width and an E keycap at 87-95%, separated by dark bar on both sides of the centre dots.
    Requiring the dark gaps stops a bright scene (snow, sky) behind the region from counting.
    (The thin vertical frame line of the drone view is too faint at 720p to rely on.)"""
    g = cv2.cvtColor(_roi(frame, layout, "drone_keys"), cv2.COLOR_BGR2GRAY)
    if g.size == 0 or g.shape[1] < 20:
        return False
    col = (g > 200).mean(0)
    n = len(col)

    def part(a, b):
        return col[int(a * n):max(int(a * n) + 1, int(b * n))]

    keys = min(part(0.05, 0.16).max(), part(0.85, 0.96).max())
    gaps = max(part(0.20, 0.33).mean(), part(0.70, 0.82).mean())
    return bool(keys > 0.4 and gaps < 0.1)


_LION_TPL = Path(__file__).parent / "templates" / "lion_scan.png"
LION_TPL_STRETCH, LION_TPL_HEIGHT = 1.185185, 720   # template cut from 3:2 stretched 720p
LION_SCAN_THRESHOLD = 0.85   # icon 0.92-1.0 on Kanal; nothing else above 0.80 (the scan
                             # pulse ring dims the icon to ~0.65 on some frames: those miss)


@lru_cache(maxsize=1)
def _lion_template():
    return cv2.imread(str(_LION_TPL), cv2.IMREAD_GRAYSCALE)


def lion_scan_score(frame, layout: Layout) -> float:
    """How well the Lion scan icon matches under the round header (dark disc, white cross,
    countdown ring). It shows for the ~4 s a scan runs, to both teams: on attack it's a
    teammate's scan, on defense the enemy Lion's."""
    tpl = _lion_template()
    r = _roi(frame, layout, "lion_scan")
    if tpl is None or r.size == 0:
        return 0.0
    h = frame.shape[0]
    fy = h / LION_TPL_HEIGHT * layout.scale
    fx = fy * layout.stretch / LION_TPL_STRETCH
    t = cv2.resize(tpl, None, fx=fx, fy=fy, interpolation=cv2.INTER_AREA if fy < 1 else cv2.INTER_LINEAR)
    g = cv2.cvtColor(r, cv2.COLOR_BGR2GRAY)
    if g.shape[0] < t.shape[0] or g.shape[1] < t.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED).max())


def is_lion_scan(frame, layout: Layout) -> bool:
    return lion_scan_score(frame, layout) > LION_SCAN_THRESHOLD


def drone_lost_score(frame, layout: Layout) -> float:
    """How clearly the drone being watched shows the 'destroyed' red X.

    When the watched drone is destroyed, the game draws a red X over its indicator in the
    switcher (the yellow ring) for about half a second, with a static effect, then drops back
    to first person. A teammate's drone being destroyed draws the same X over one of the
    other dots, so the X must sit on the ring. Returns the share of strong-red pixels in the
    dots strip (~0.03 with an X, 0.0 without) when the X is over yellow, else 0."""
    r = _roi(frame, layout, "drone_keys")
    if r.size == 0:
        return 0.0
    n = r.shape[1]
    mid = r[:, int(0.35 * n):int(0.75 * n)].astype(int)
    b, g, rr = mid[..., 0], mid[..., 1], mid[..., 2]
    red = (rr > 150) & (g < 90) & (b < 90) & (rr - g > 90)
    if red.mean() == 0:
        return 0.0
    # the watched drone's ring shows through the X (16-21 yellow px under it on the samples);
    # a teammate's X sits on a white dot, with no yellow under it at all
    ys, xs = np.nonzero(red)
    under = (rr > 150) & (g > 150) & (b < 100)
    under = under[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return float(red.mean()) if under.sum() >= 6 else 0.0


DRONE_LOST_THRESHOLD = 0.01


def is_drone_lost(frame, layout: Layout) -> bool:
    """The drone the player is watching was just destroyed (attack: drone switcher)."""
    return is_drone_view(frame, layout) and drone_lost_score(frame, layout) > DRONE_LOST_THRESHOLD


def slot_dead_score(slot) -> float:
    """How strongly a roster slot shows the dead-operator X, independent of team colour.

    The X sits in the strip under the icon and is a bright, saturated mark on a dark
    background (the slot darkens when the operator dies). Alive slots have a panel there
    that may itself be saturated (a red enemy panel) or have a vertical gradient (a
    translucent blue one), so each pixel is compared with the median of its own row: the
    X only covers the middle columns, so the row median is the background. We count
    coloured pixels in the middle columns that are clearly brighter than their row."""
    strip = slot[int(slot.shape[0] * 0.72):]
    if strip.size == 0:
        return 0.0
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    s, v = hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    bg = np.median(v, axis=1, keepdims=True)
    c0, c1 = int(strip.shape[1] * 0.25), int(strip.shape[1] * 0.75)
    s, v = s[:, c0:c1], v[:, c0:c1]
    mark = (s > 60) & (v > bg + 50) & (v > 120)
    # The X is tall (it fills >= 50% of the strip's height); the health bar under a live
    # player's icon can be coloured too (blue, like your team's X) but is a thin line (~15%).
    # It scored just over the threshold and marked live teammates dead (2026-11-21 5-20-48 R2).
    rows = np.nonzero(mark.any(axis=1))[0]
    if len(rows) == 0 or (rows[-1] - rows[0] + 1) / mark.shape[0] < DEAD_MIN_HEIGHT:
        return 0.0
    return float(mark.mean())


DEAD_MIN_HEIGHT = 0.4
DEAD_THRESHOLD = 0.06
UNKNOWN_THRESHOLD = 0.62   # '?' scores >= 0.72, other icons <= 0.50 on the samples


def classify_slot(slot) -> str:
    """'D' dead, 'L' left the match (the plug icon), 'U' unknown (the '?' icon), 'K' known
    and alive."""
    if slot.size == 0:
        return "U"
    if slot_dead_score(slot) > DEAD_THRESHOLD:
        return "D"
    if left_score(slot) > LEFT_THRESHOLD:
        return "L"
    return "U" if unknown_score(slot) > UNKNOWN_THRESHOLD else "K"


# A player who disconnected shows a grey plug on a dark tile, with no X. The game's "N VS M"
# banner counts them out, so the roster has to as well. Template cut from the 2026-11-21
# 8-4-41 recording (two enemies left). Plug tiles scored 0.93-1.00, every other slot <= 0.83
# (360 frames, 9 matches).
LEFT_TEMPLATE = Path(__file__).parent / "templates" / "roster_left.npy"
LEFT_SIZE = (30, 45)       # the slot's upper part is compared at this size (w, h)
LEFT_THRESHOLD = 0.9


@lru_cache(maxsize=1)
def _left_template():
    return np.load(LEFT_TEMPLATE) if LEFT_TEMPLATE.exists() else None


def left_score(slot) -> float:
    """How well the slot shows the disconnected-player plug (0..1)."""
    tpl = _left_template()
    if tpl is None or slot.size == 0:
        return 0.0
    g = cv2.cvtColor(slot[:int(slot.shape[0] * 0.75)], cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.resize(g, LEFT_SIZE, interpolation=cv2.INTER_AREA)
    return float(cv2.matchTemplate(g, tpl, cv2.TM_CCOEFF_NORMED).max())


# The "?" glyph of an unidentified operator, taken from native 16:9 footage (720p).
# Its size relative to the slot box: GLYPH_W of the slot width, GLYPH_H of the slot height.
_Q_GLYPH = [
    "#########",
    "#########",
    "###....##",
    "##.....##",
    "##.....##",
    ".......##",
    "......###",
    "....#####",
    "...####..",
    "...###...",
    "....##...",
    "....##...",
    "....##...",
    ".........",
    "....##...",
    "....##...",
]
GLYPH_W, GLYPH_H = 9 / 29, 16 / 44


@lru_cache(maxsize=1)
def _q_glyph():
    return np.array([[c == "#" for c in row] for row in _Q_GLYPH], np.float32)


def _white_mask(img):
    """Bright, unsaturated pixels that stand out from their row (icon/glyph strokes)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    s, v = hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    bg = np.median(v, axis=1, keepdims=True)
    return ((v > bg + 60) & (v > 150) & (s < 90)).astype(np.float32)


def unknown_score(slot) -> float:
    """How well the slot's white strokes match the '?' glyph (0..1), allowing small shifts.
    Uses only the glyph shape, so the panel colour and its gradient don't matter."""
    up = slot[:int(slot.shape[0] * 0.75)]
    m = _white_mask(up)
    tw = max(4, round(GLYPH_W * slot.shape[1]))
    th = max(6, round(GLYPH_H * slot.shape[0]))
    if m.sum() == 0 or th >= m.shape[0] or tw >= m.shape[1]:
        return 0.0
    tpl = cv2.resize(_q_glyph(), (tw, th), interpolation=cv2.INTER_AREA)
    res = cv2.matchTemplate(m, tpl, cv2.TM_CCOEFF_NORMED)
    # The glyph is centred in its slot (centre at ~45% of the width). Only accept matches
    # near there, so a misplaced layout can't score by catching the edge of a neighbour's "?".
    w = slot.shape[1]
    x_lo = max(0, int(0.30 * w - tw / 2))
    x_hi = min(res.shape[1], int(0.62 * w - tw / 2) + 1)
    if x_hi <= x_lo:
        return 0.0
    return float(res[:, x_lo:x_hi].max())


def read_roster(frame, layout: Layout, side: str = "enemy") -> str:
    """Five letters, left to right: U unknown, K known/alive, D dead, L left the match."""
    h, w = frame.shape[:2]
    return "".join(classify_slot(crop(frame, b)) for b in layout.slots(side, w, h))
