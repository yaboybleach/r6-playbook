"""Split a scan into rounds and phases (prep / action) from the round clock.

Within a phase the clock falls one second per second of video. A break in that is a phase
change: up to 3:00 means prep ended and the action phase began; down to 0:45 or less after a
gap with no clock on screen (scoreboard, operator select) means a new round's prep. The gap
matters because planting the defuser also swaps the clock for a 0:45 countdown, but without
a break. After a long gap a prep clock is a new round even when the old clock, counted on,
would happen to read about the same. A break only counts when the next readable clock agrees with it, so one misread
can't start a phase. Rows without a readable clock belong to the round and phase before them.
"""
from __future__ import annotations

PREP_MAX = 45
ACTION_MIN = 120     # a break up to at least this starts the action phase
SLACK = 4            # seconds of disagreement allowed before calling it a break
NEW_ROUND_GAP = 8    # seconds without a clock needed before a new round's prep
ROUND_BREAK_GAP = 40 # this long without a clock, then a prep clock: a new round even if the old
                     # clock, counted on, would be about there (between rounds: 70-165 s)


def _agrees(a: tuple[float, int], b: tuple[float, int]) -> bool:
    """Clock b is where clock a would be after the time between them."""
    (ta, ca), (tb, cb) = a, b
    return abs((ca - (tb - ta)) - cb) <= SLACK


def game_round_numbers(rows: list[dict]) -> dict[int, int]:
    """Our round numbers -> the game's, from the "ROUND N" label under the clock. A recording
    or live session started mid-match counts its first round as 1; the label says which it
    really is. Used only when every labelled round agrees on the same offset (rounds showing
    "MATCH POINT" have no number and follow their neighbours). {} when there's nothing to go
    on or the labels disagree."""
    import re
    from collections import Counter
    seen: dict[int, Counter] = {}
    for r in rows:
        m = re.fullmatch(r"ROUND (\d{1,2})", r.get("round_label") or "")
        if m and r.get("round"):
            seen.setdefault(r["round"], Counter())[int(m.group(1))] += 1
    offsets = {n - rnd for rnd, c in seen.items() for n, k in c.items() if k == max(c.values())}
    if len(offsets) != 1:
        return {}
    off = offsets.pop()
    if off == 0:
        return {}
    return {rnd: rnd + off for rnd in {r["round"] for r in rows if r.get("round")}}


def segment(rows: list[dict]) -> None:
    """Adds 'round' (1, 2, ...) and 'phase' ('prep'/'action', or None before the first clock)."""
    clocks = [(i, r["video_s"], r["clock_s"]) for i, r in enumerate(rows) if r.get("clock_s") is not None]
    starts: dict[int, tuple[int, str]] = {}
    rnd, phase, prev = 0, None, None   # prev: (video_s, clock) of the last trusted reading
    for k, (i, t, c) in enumerate(clocks):
        nxt = (clocks[k + 1][1], clocks[k + 1][2]) if k + 1 < len(clocks) else None
        backed = nxt is None or _agrees((t, c), nxt)
        if prev is None:
            if backed:
                rnd, phase = 1, ("prep" if c <= PREP_MAX else "action")
                starts[i], prev = (rnd, phase), (t, c)
            continue
        gap = t - rows[clocks[k - 1][0]]["video_s"]
        new_round = c <= PREP_MAX and gap >= ROUND_BREAK_GAP and backed
        if _agrees(prev, (t, c)) and not new_round:
            prev = (t, c)
            continue
        if not backed:
            continue                    # a misread: ignore it
        if c >= ACTION_MIN and phase == "prep":
            phase = "action"
        elif c <= PREP_MAX and (gap >= NEW_ROUND_GAP or new_round):
            rnd, phase = rnd + 1, "prep"
        elif c >= ACTION_MIN and gap >= NEW_ROUND_GAP:   # recording skipped this round's prep
            rnd, phase = rnd + 1, "action"
        # otherwise (e.g. defuser countdown): same round and phase, just follow the new clock
        starts[i], prev = (rnd, phase), (t, c)
    cur = (None, None)
    for i, r in enumerate(rows):
        cur = starts.get(i, cur)
        r["round"], r["phase"] = cur
    # A recording that starts with the clock under 0:45 can't tell prep from the last 45 s of
    # the action phase by the clock. Players already dead (an X on either roster) settle it:
    # nobody dies in prep.
    first = [r for r in rows if r["round"] == 1 and r["phase"] == "prep"]
    if first and not any(r.get("phase") == "action" and r.get("round") == 1 for r in rows):
        if any("D" in (r.get("enemies") or "") or "D" in (r.get("team_roster") or "") for r in first[:20]):
            for r in first:
                r["phase"] = "action"
    renumber = game_round_numbers(rows)     # started mid-match: use the game's own numbers
    for r in rows:
        if r["round"] in renumber:
            r["round"] = renumber[r["round"]]


# Between rounds (and before the first) the game shows the ban phase and operator select: the
# map's name is on screen, then the lineup cards. No round clock, so segment() leaves those
# rows with the round that just ended; breaks() splits them off. Ranked and Unranked play 6
# rounds, then overtime from round 7, where the ban phase changes; Quick Match has no bans.
REGULATION = 6
BAN_MODES = ("ranked", "unranked")


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _rnd(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _set(v) -> bool:
    return v not in (None, "") and str(v).strip(",") != ""


NO_BAN_MODES = ("quick match", "standard", "custom game", "arcade")


def break_kind(before: int, match_type: str | None = None) -> str:
    """'ban' (the ban phase), 'overtime' (the break before an overtime round) or 'select'
    (operator select only: a mode without bans). Every Ranked queue (Solo/Duo, Flex) and a new
    queue the app doesn't know yet count as having bans."""
    q = (match_type or "").strip().lower()
    if q and q not in BAN_MODES and not q.startswith("ranked") and (q in NO_BAN_MODES or not q.startswith("new queue")):
        return "select"
    return "overtime" if before > REGULATION else "ban"


BREAK_NAMES = {"ban": "Ban phase", "overtime": "Overtime", "select": "Operator select"}


def breaks(rows: list[dict], match_type: str | None = None) -> list[dict]:
    """The ban phase / operator select before each round, from a scan's rows (in memory or read
    back from _frames.csv): [{"before": round, "start": s, "end": s, "kind", "name", "map"}].
    It starts at the first frame after the last round clock that shows the map name or the
    lineup cards (the scoreboard and kill cam before that stay with the round) and ends where
    the next round's prep begins. A gap where neither screen was read isn't a break."""
    rs = [(t, _rnd(r.get("round")), r) for r in rows if (t := _f(r.get("video_s"))) is not None]
    first: dict[int, float] = {}
    order: list[int] = []
    for t, n, _ in rs:
        if n is not None and n not in first:
            first[n] = t
            order.append(n)
    out = []
    for k, n in enumerate(order):
        prev = order[k - 1] if k else None
        mine = [(t, r) for t, m, r in rs if t < first[n] and m == prev]
        clocks = [t for t, r in mine if _set(r.get("clock_s")) or _set(r.get("clock_est"))]
        after = clocks[-1] if clocks else None
        screen = [(t, r) for t, r in mine if (after is None or t > after)
                  and (_set(r.get("map_name")) or _set(r.get("lineup")))]
        if not screen:
            continue
        kind = break_kind(n, match_type)
        maps = [r.get("map_name") for _, r in screen if _set(r.get("map_name"))]
        out.append({"before": n, "start": screen[0][0], "end": first[n], "kind": kind,
                    "name": BREAK_NAMES[kind], "map": max(set(maps), key=maps.count) if maps else None})
    return out


def break_at(brs: list[dict], t) -> dict | None:
    """The break a moment falls in, or None."""
    t = _f(t)
    return next((b for b in brs if t is not None and b["start"] <= t < b["end"]), None)
