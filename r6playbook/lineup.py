"""The team lineup screen before each round, and the player's operator and gadget from it.

After operator select the game shows five cards, one per teammate, with the operator's name
in capitals at the bottom of each card ("THUNDERBIRD", "SOLID SNAKE") and the player's name
in a light strip under it. Cards stay blank until that teammate locks in. The order matches
the own-team roster in the round header, and the player's own card is always the last one
(the slot next to the score). A full-screen menu, so positions are fractions of the frame;
measured on 3:2-stretched recordings (native 16:9 not checked yet).

Reading a card is one tesseract call, so the reader only re-reads a card whose name pixels
changed. A card shows the operator its player has selected so far, and that can change until
the timer ends, so each card's final pick is the one that counts (final_pick).
"""
from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache

import cv2
import numpy as np

from .ocr import ocr, prep
from .operators import load

# Card left edges and width, and the name / player strips, at 1280x720.
CARDS_X = (42, 284, 526, 768, 1010)
CARD_W = 228
NAME_Y = (468, 498)
NAME_X = (44, -4)          # from the card's left edge / right edge (the icon sits left of the name)
STRIP_Y = (512, 552)       # the light strip with the player's name
OWN_SLOT = 4
MIN_MATCH = 0.7
LIGHT_STRIP = 190          # every card's strip is this bright (mean grey) on the lineup screen


def _x(px: float, w: int) -> int:
    return int(round(px / 1280 * w))


def _y(px: float, h: int) -> int:
    return int(round(px / 720 * h))


def is_lineup(frame) -> bool:
    """The five light player strips are on screen."""
    h, w = frame.shape[:2]
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    y0, y1 = _y(STRIP_Y[0], h), _y(STRIP_Y[1], h)
    return all(g[y0:y1, _x(x + 20, w):_x(x + CARD_W - 20, w)].mean() > LIGHT_STRIP for x in CARDS_X)


def name_roi(frame, slot: int):
    h, w = frame.shape[:2]
    x = CARDS_X[slot]
    return frame[_y(NAME_Y[0], h):_y(NAME_Y[1], h), _x(x + NAME_X[0], w):_x(x + CARD_W + NAME_X[1], w)]


@lru_cache(maxsize=1)
def _names() -> dict[str, str]:
    d = load()
    return {v["name"].upper(): k for k, v in {**d["attackers"], **d["defenders"]}.items()}


def match_operator(raw: str) -> str | None:
    """Operator slug for an OCR read of a card name, or None (blank card, junk)."""
    r = (raw or "").upper().strip(" -_~|.")
    if len(r) < 3:
        return None
    score, name = max((SequenceMatcher(None, r, n).ratio(), n) for n in _names())
    return _names()[name] if score >= MIN_MATCH else None


def read_card(frame, slot: int) -> str | None:
    return match_operator(ocr(prep(name_roi(frame, slot), 3, 200), 7))


# The "OBJECTIVE LOCATION" bar under the cards on defense: the bomb site's two rooms, one per
# line ("2F Trophy Room" / "2F Statuary Room"). On attack the bar shows each player's spawn.
OBJ_X = (600, 900)
OBJ_LINES = ((571, 586), (586, 601))


def objective_roi(frame, line: int):
    h, w = frame.shape[:2]
    y0, y1 = OBJ_LINES[line]
    return frame[_y(y0, h):_y(y1, h), _x(OBJ_X[0], w):_x(OBJ_X[1], w)]


class ObjectiveReader:
    """read(frame) -> 'line 1|line 2' of the objective bar on the lineup screen (raw OCR), else ''.
    Re-OCRs only when the bar's text pixels change."""

    def __init__(self):
        self._mask = None
        self._read = ""
        self.ocr_calls = 0

    def read(self, frame) -> str:
        if not is_lineup(frame):
            return ""
        m = np.concatenate([cv2.cvtColor(objective_roi(frame, i), cv2.COLOR_BGR2GRAY) > 170 for i in (0, 1)])
        p = self._mask
        if p is None or p.shape != m.shape or (m ^ p).mean() > 0.01:
            self._mask = m
            self._read = "|".join(ocr(prep(objective_roi(frame, i), 4, 170), 7) for i in (0, 1))                 if m.mean() > 0.01 else ""
            self.ocr_calls += 2
        return self._read


class LineupReader:
    """read(frame) -> 'slug,slug,,slug,slug' on the lineup screen ('' for an unread slot), else ''.
    Re-OCRs a card only when its white name pixels change (IoU < 0.9)."""

    def __init__(self):
        self._masks: list = [None] * 5
        self._reads: list = [None] * 5
        self.ocr_calls = 0

    def read(self, frame) -> str:
        if not is_lineup(frame):
            return ""
        out = []
        for i in range(5):
            g = cv2.cvtColor(name_roi(frame, i), cv2.COLOR_BGR2GRAY)
            m = g > 200
            prev = self._masks[i]
            same = prev is not None and prev.shape == m.shape and (
                (m | prev).sum() == 0 or (m & prev).sum() / (m | prev).sum() >= 0.9)
            if not same:
                self._masks[i] = m
                self._reads[i] = read_card(frame, i) if m.mean() > 0.02 else None
                self.ocr_calls += 1
            out.append(self._reads[i] or "")
        return ",".join(out)


EPISODE_GAP = 30   # lineup reads closer than this belong to the same lineup screen


def final_pick(reads: list[str]) -> str | None:
    """A card shows whatever its player has selected, and players change their minds before
    the timer ends, so the last pick counts. To keep one bad read from winning, the last pick
    must have been read at least twice; otherwise fall back to the most common read."""
    if not reads:
        return None
    if reads.count(reads[-1]) >= 2:
        return reads[-1]
    return Counter(reads).most_common(1)[0][0]


def round_lineups(rows: list[dict]) -> dict[int, list[str | None]]:
    """Round -> five operator slugs (None where unread). The lineup screen shows between
    rounds, while the rows still carry the round that just ended (no clock on screen), so a
    lineup belongs to the first round that starts after it. Each card's final pick counts."""
    episodes: list[tuple[float, list[list[str]]]] = []
    last_t = None
    for r in rows:
        lu = r.get("lineup") or ""
        if not lu.strip(","):
            continue
        if last_t is None or r["video_s"] - last_t > EPISODE_GAP:
            episodes.append((r["video_s"], [[] for _ in range(5)]))
        last_t = r["video_s"]
        for reads, s in zip(episodes[-1][1], lu.split(",")):
            if s:
                reads.append(s)
    starts: dict[int, float] = {}
    for r in rows:
        if r.get("round"):
            starts.setdefault(r["round"], r["video_s"])
    out: dict[int, list[str | None]] = {}
    for t0, slots in episodes:
        later = [rnd for rnd, s in starts.items() if s >= t0 - 1]
        if later:
            out[min(later, key=lambda k: starts[k])] = [final_pick(reads) for reads in slots]
    return out


def own_operators(lineups: dict[int, list[str | None]]) -> dict[int, str]:
    """Round -> the player's own operator (the last card)."""
    return {rnd: lu[OWN_SLOT] for rnd, lu in lineups.items() if lu[OWN_SLOT]}


# ---- secondary gadget, from its icon in the HUD gadget rows ---------------------------------

@lru_cache(maxsize=1)
def gadget_templates() -> dict[str, np.ndarray]:
    """Gadget name -> binary icon mask: gadgets.npz (learned from footage) plus imported
    starters (gadgets_starter.npz) for gadgets not seen yet. A name can have variants, keyed
    'Name|1', 'Name|2'."""
    from pathlib import Path
    out: dict[str, np.ndarray] = {}
    # imported glyphs first (r6playbook import-operators --icons), then footage-learned ones, which
    # win: a gadget with a footage template drops its starter
    for name in ("gadgets_starter.npz", "gadgets.npz"):
        p = Path(__file__).parent / "templates" / name
        if p.exists():
            with np.load(p) as z:
                got = {k: z[k].astype(np.float32) for k in z.files}
            seen = {k.split("|")[0] for k in got}
            out = {k: v for k, v in out.items() if k.split("|")[0] not in seen}
            out.update(got)
    return out


ICON_SIZE = (24, 18)   # (w, h) every icon mask is resized to


def icon_mask(roi) -> np.ndarray | None:
    """The white icon strokes in a gadget-row icon crop, cut to their bounding box and resized
    to ICON_SIZE. None when there's no icon (an empty or too-faint crop)."""
    if roi.size == 0:
        return None
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY).astype(int)
    bg = int(np.median(g))
    m = ((g > bg + 50) & (g > 140)).astype(np.uint8)
    if m.sum() < 8:
        return None
    ys, xs = np.nonzero(m)
    m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
    return cv2.resize(m, ICON_SIZE, interpolation=cv2.INTER_AREA)


def classify_icon(roi, options: list[str] | None = None) -> tuple[str | None, float]:
    """(gadget name, score 0..1) for a gadget-row icon, choosing among `options` if given."""
    m = icon_mask(roi)
    tpl = gadget_templates()
    if m is None or not tpl:
        return None, 0.0
    best = (None, 0.0)
    for key, t in tpl.items():
        name = key.split("|")[0]          # 'Barbed Wire|1': a second look of the same icon
        if options and name not in options:
            continue
        a, b = m - m.mean(), t - t.mean()
        den = float(np.sqrt((a * a).sum() * (b * b).sum()))
        s = float((a * b).sum() / den) if den else 0.0
        if s > best[1]:
            best = (name, s)
    return best


def read_icons(frame, layout) -> dict[str, str]:
    """Best-matching gadget for the icon left of each counter row ('' when none), for the
    frame CSV. Analysis then votes per round among the player's own options (auto_loadouts)."""
    from .layout import crop
    h, w = frame.shape[:2]
    out = {}
    for k in ("icon_upper", "icon_lower"):
        name, score = classify_icon(crop(frame, layout.box(k, w, h)))
        need = ICON_MIN if name in footage_gadgets() else STARTER_MIN
        out[k] = name if name and score >= need else ""
    return out


ICON_MIN = 0.6
# An imported glyph (no footage template yet) is drawn differently from the HUD's icon and
# scores lower against it (0.4-0.9 on the gadgets checked). The per-round vote only counts
# gadgets the operator can take, which keeps a loose match from naming the wrong one.
STARTER_MIN = 0.4


@lru_cache(maxsize=1)
def footage_gadgets() -> frozenset[str]:
    """Gadgets with a template learned from footage (the rest rely on imported glyphs)."""
    from pathlib import Path
    p = Path(__file__).parent / "templates" / "gadgets.npz"
    if not p.exists():
        return frozenset()
    with np.load(p) as z:
        return frozenset(k.split("|")[0] for k in z.files)


def round_gadgets(rows: list[dict], own: dict[int, str]) -> dict[int, str]:
    """Round -> secondary gadget: the most common icon read on the G row in on-foot frames,
    counting only gadgets that round's operator can take."""
    from .operators import load
    d = load()
    votes: dict[int, Counter] = {}
    for r in rows:
        rnd, row_k = r.get("round"), r.get("secondary_row")
        if not rnd or rnd not in own or not row_k or r.get("drone_view"):
            continue
        g = r.get(row_k.replace("row_", "icon_")) or ""
        op = d["attackers"].get(own[rnd]) or d["defenders"].get(own[rnd]) or {}
        if g in op.get("gadgets", ()):
            votes.setdefault(rnd, Counter())[g] += 1
    return {rnd: c.most_common(1)[0][0] for rnd, c in votes.items() if c}


def round_teams(rows: list[dict]) -> dict[int, list[str | None]]:
    """Round -> five own-team operators from the in-game roster icons ('team' column), each
    slot's most common match over the round. None where no icon matched."""
    votes: dict[int, list[Counter]] = {}
    for r in rows:
        team = r.get("team") or ""
        if not r.get("round") or not team.strip(","):
            continue
        slots = votes.setdefault(r["round"], [Counter() for _ in range(5)])
        for c, s in zip(slots, team.split(",")):
            if s:
                c[s] += 1
    out = {}
    for rnd, slots in votes.items():
        team = [c.most_common(1)[0] if c else None for c in slots]
        # an operator is on the team once: where two slots read the same one, the slot that
        # read it less often (a greyed or dead icon matching by accident) is dropped
        for i, a in enumerate(team):
            for j, b in enumerate(team):
                if a and b and i != j and a[0] == b[0] and (b[1], j) > (a[1], i):
                    team[i] = None
                    break
        out[rnd] = [x[0] if x else None for x in team]
    return out


def round_operators(rows: list[dict]) -> dict[int, list[str | None]]:
    """Round -> five own-team operators: the in-game roster where its icons matched (ground
    truth: players can switch after the lineup cards stop showing), else the lineup's pick."""
    lineups, teams = round_lineups(rows), round_teams(rows)
    out = {}
    for rnd in set(lineups) | set(teams):
        lu, tm = lineups.get(rnd, [None] * 5), teams.get(rnd, [None] * 5)
        # an operator can only be on the team once: a lineup pick that the roster shows in
        # another slot is stale (that player switched), so it's dropped
        out[rnd] = [t or (l if l not in tm else None) for t, l in zip(tm, lu)]
    return out


def auto_loadouts(rows: list[dict]) -> tuple[dict, dict[int, list[str | None]]]:
    """(round -> Loadout, round -> own team's operators) read from the footage. Rows need
    'round' and 'secondary_row' (events.build)."""
    from .operators import loadout
    team = round_operators(rows)
    own = own_operators(team)
    gadgets = round_gadgets(rows, own)
    return {rnd: loadout(op, gadgets.get(rnd)) for rnd, op in own.items()}, team


def round_enemies(rows: list[dict]) -> dict[int, list[str | None]]:
    """Round -> the enemy team's operators by roster slot, from their icons (most common read
    per slot over the round; None where never matched). Single reads can confuse similar icons
    (Smoke read as Mute once), so it's a vote. Reads of an operator from your own side that
    round are dropped."""
    d = load()
    own = {"attack": set(d["attackers"]) - set(d["defenders"]),
           "defense": set(d["defenders"]) - set(d["attackers"])}
    votes: dict = {}
    for r in rows:
        ops = r.get("enemy_ops")
        if not ops or not r.get("round") or r.get("phase") != "action":
            continue
        for i, s in enumerate(ops.split(",")[:5]):
            if s and s not in own.get(r.get("side"), ()):     # an enemy can't be on your side
                votes.setdefault(r["round"], [Counter() for _ in range(5)])[i][s] += 1
    out = {}
    for rnd, slots in votes.items():
        # a team can't have an operator twice: where two slots vote for the same one, the slot
        # with more votes keeps it and the other falls back to its next choice
        picks: list = [None] * 5
        taken: dict = {}
        order = sorted(((n, i, s) for i, c in enumerate(slots) for s, n in c.items()), reverse=True)
        for n, i, s in order:
            if picks[i] is None and s not in taken:
                picks[i], taken[s] = s, i
        out[rnd] = picks
    return out


def footage_sides(rows: list[dict]) -> dict[int, str]:
    """Round -> 'attack'/'defense' from the player's own operator, where one was read."""
    from .operators import load
    d = load()
    own = own_operators(round_operators(rows))
    return {rnd: "attack" if op in d["attackers"] else "defense" for rnd, op in own.items()}
