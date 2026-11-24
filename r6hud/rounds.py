"""Split a scan into rounds and phases (prep / action) from the round clock.

Within a phase the clock falls one second per second of video. A break in that is a phase
change: up to 3:00 means prep ended and the action phase began; down to 0:45 or less after a
gap with no clock on screen (scoreboard, operator select) means a new round's prep. The gap
matters because planting the defuser also swaps the clock for a 0:45 countdown, but without
a break. A break only counts when the next readable clock agrees with it, so one misread
can't start a phase. Rows without a readable clock belong to the round and phase before them.
"""
from __future__ import annotations

PREP_MAX = 45
ACTION_MIN = 120     # a break up to at least this starts the action phase
SLACK = 4            # seconds of disagreement allowed before calling it a break
NEW_ROUND_GAP = 8    # seconds without a clock needed before a new round's prep


def _agrees(a: tuple[float, int], b: tuple[float, int]) -> bool:
    """Clock b is where clock a would be after the time between them."""
    (ta, ca), (tb, cb) = a, b
    return abs((ca - (tb - ta)) - cb) <= SLACK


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
        if _agrees(prev, (t, c)):
            prev = (t, c)
            continue
        if not backed:
            continue                    # a misread: ignore it
        gap = t - rows[clocks[k - 1][0]]["video_s"]
        if c >= ACTION_MIN and phase == "prep":
            phase = "action"
        elif c <= PREP_MAX and gap >= NEW_ROUND_GAP:
            rnd, phase = rnd + 1, "prep"
        elif c >= ACTION_MIN and gap >= NEW_ROUND_GAP:   # recording skipped this round's prep
            rnd, phase = rnd + 1, "action"
        # otherwise (e.g. defuser countdown): same round and phase, just follow the new clock
        starts[i], prev = (rnd, phase), (t, c)
    cur = (None, None)
    for i, r in enumerate(rows):
        cur = starts.get(i, cur)
        r["round"], r["phase"] = cur
