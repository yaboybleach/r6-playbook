"""Automatic labels for more HUD elements (used by build_hud_dataset.py): the planted defuser and
kill feed entries. Pixel rules, checked by eye on the team's footage (2026-11-25):

- Planted defuser: the round clock box turns solid red, with the site letter in a diamond inside
  a circular timer. Label = the clock box when most of it is saturated red.
- Kill feed (top right, right-aligned, newest at the bottom):
      [killer icon] [killer name plate] [weapon] (headshot) [victim name plate] [victim icon / ?]
  Your team's name plates have a blue outline, the enemy's are filled red (semi-transparent).
  An entry is a row of plates whose right end reaches the feed's right edge; the victim's plate
  is the rightmost one, so its colour says who died: kf_enemy_died or kf_ally_died.
"""
from __future__ import annotations

import cv2
import numpy as np

KF_X = (0.55, 0.99)          # search area, fractions of the frame
KF_Y = (0.10, 0.34)          # below the round header (its red roster slots look like plates), above the pop-ups
KF_RIGHT = 0.90              # an entry's last plate ends right of this (the feed is right-aligned)


def _red(hsv):
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return ((h < 8) | (h > 172)) & (s > 70) & (v > 90)


def _blue(hsv):
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return (h > 88) & (h < 108) & (s > 60) & (v > 90)


def defuser_box(frame, layout):
    """The clock box when the planted-defuser icon is showing (box mostly saturated red), else None."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = layout.box("clock", w, h)
    hsv = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    if hsv.size and _red(hsv).mean() > 0.55:
        return x0, y0, x1, y1
    return None


def plates(frame):
    """Name plates in the kill feed area: [(x0, y0, x1, y1, 'red'|'blue')], frame pixels."""
    h, w = frame.shape[:2]
    X0, X1, Y0, Y1 = int(KF_X[0] * w), int(KF_X[1] * w), int(KF_Y[0] * h), int(KF_Y[1] * h)
    hsv = cv2.cvtColor(frame[Y0:Y1, X0:X1], cv2.COLOR_BGR2HSV)
    out = []
    for colour, mask in (("red", _red(hsv)), ("blue", _blue(hsv))):
        m = mask.astype(np.uint8)
        # join a plate's pixels (text gaps, a thin outline) into one blob
        # the blue plate is only a thin outline: close it vertically too, so it becomes one box
        k = (max(3, w // 160), 3) if colour == "red" else (max(3, w // 160), max(5, h // 70))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, k))
        n, _, stats, _ = cv2.connectedComponentsWithStats(m)
        for i in range(1, n):
            x, y, bw, bh, area = stats[i]
            if not (0.02 * w <= bw <= 0.13 * w and 0.015 * h <= bh <= 0.045 * h):   # wider: a banner, not a name
                continue
            if area < 0.12 * bw * bh:           # a few stray pixels, not a plate (an outline still passes)
                continue
            out.append((X0 + x, Y0 + y, X0 + x + bw, Y0 + y + bh, colour))
    return out


def _extent(active, start, step, max_gap):
    """From column `start`, walk `step` (+1/-1) while active columns are at most max_gap apart;
    return the last active column reached."""
    last, gap, x = start, 0, start
    while 0 <= x < len(active):
        if active[x]:
            last, gap = x, 0
        else:
            gap += 1
            if gap > max_gap:
                break
        x += step
    return last


def killfeed_entries(frame):
    """[(class, x0, y0, x1, y1)] for kill feed entries (see top), or None when a row of plates
    can't be read cleanly (a frame to leave out of the training set)."""
    h, w = frame.shape[:2]
    rows: list[list[tuple]] = []
    for p in sorted(plates(frame), key=lambda p: (p[1] + p[3]) / 2):
        cy = (p[1] + p[3]) / 2
        if rows and abs(cy - (rows[-1][0][1] + rows[-1][0][3]) / 2) < 0.012 * h:
            rows[-1].append(p)
        else:
            rows.append([p])
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    out = []
    for row in rows:
        row.sort(key=lambda p: p[0])
        victim = row[-1]
        bh = max(p[3] - p[1] for p in row)
        y0, y1 = min(p[1] for p in row), max(p[3] for p in row)
        band = slice(y0, y1)
        # text, icons and plates of the entry, column by column
        # text (bright with a dark edge; older entries fade, so it can be dim) and the plates
        # found; not colour alone: a red wall behind the feed would stretch the entry
        g = gray[band]
        edge = g.astype(int) - cv2.erode(g, np.ones((3, 3), np.uint8)).astype(int) > 40
        active = ((g > 150) & edge).sum(0) >= 2
        for p in row:
            active[p[0]:p[2]] = True
        right = _extent(active, victim[2] - 1, 1, int(1.2 * bh))
        left = _extent(active, row[0][0], -1, int(1.6 * bh))
        if right - left > 0.3 * w:
            return None                         # wider than any entry: the background got in
        if right < KF_RIGHT * w:
            continue                            # not reaching the feed's right edge: not an entry
        if right - victim[2] > 1.8 * bh:
            return None                         # more after the last plate (weapon, '?'): its victim has no plate
        if right - victim[2] < 0.3 * bh:
            continue                            # nothing after it: a banner or counter box, not a victim's plate
                                                # (every victim plate is followed by their icon or '?')
        out.append(("kf_enemy_died" if victim[4] == "red" else "kf_ally_died",
                    left - 2, y0 - 2, min(w, right + 3), y1 + 2))
    if _unexplained_rows(gray, out + _outplayed_boxes(hsv, w, h), w, h):
        return None                             # an entry we couldn't read (faded, unusual colours)
    return out


def _outplayed_boxes(hsv, w, h):
    """Outplayed's own "Kill saved" / "Death saved" notifications, drawn into recordings at the
    top right (not part of the game): a dark box with a saturated pink square icon. Their rows
    aren't kill feed entries."""
    X0, Y0, Y1 = int(0.80 * w), int(0.05 * h), int(0.40 * h)
    reg = hsv[Y0:Y1, X0:]
    pink = (((reg[..., 0] > 160) | (reg[..., 0] < 5)) & (reg[..., 1] > 150) & (reg[..., 2] > 180)).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(pink)
    out = []
    side = 0.012 * h
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if bw >= side and bh >= side and area >= 0.4 * bw * bh and bw < 3 * bh:
            out.append(("outplayed", X0 + x, Y0 + y, w, Y0 + y + bh))
    return out


def _unexplained_rows(gray, entries, w, h) -> bool:
    """A row of text in the feed area that reaches the feed's right edge but isn't inside an
    entry found: labelling the frame would teach the model that an entry isn't one."""
    Y0, Y1 = int(KF_Y[0] * h), int(KF_Y[1] * h)
    xs = slice(int(0.80 * w), int(0.97 * w))
    g = gray[Y0:Y1, xs]
    # text: bright pixels with a dark edge next to them (flat bright sky isn't text)
    edge = g.astype(int) - cv2.erode(g, np.ones((3, 3), np.uint8)).astype(int) > 60
    rows = ((g > 170) & edge).sum(1) >= max(4, w // 160)
    covered = np.zeros(Y1 - Y0, bool)
    for _, x0, y0, x1, y1 in entries:
        covered[max(0, y0 - Y0 - 3):max(0, y1 - Y0 + 3)] = True
    run = 0
    for r, c in zip(rows, covered):
        run = run + 1 if (r and not c) else 0
        if run >= max(3, h // 120):             # a few rows of text: a line, not specks
            return True
    return False
