"""Strategy tips from your own match history (r6hud.history): evidence, not generated text.

Each tip kind is a comparison between fights in one situation (pushing with no fresh info,
taking a fight on low health...) and your other fights of the same kind. A tip is only shown
when your own numbers back it:
- at least MIN_N fights on each side of the comparison;
- a clear difference: MIN_GAP in the raw rates, MIN_SHRUNK after shrinking both toward your
  overall rate, so a handful of fights can't make a tip on their own;
- SURE: how likely it is that the situation really goes worse for you (the two rates as
  beta distributions, normal approximation).
Patterns that point the right way but haven't got the evidence yet are "watching".

Tips are ranked by how many fights they would have saved: fights in the situation x the gap x
how sure. Every tip names your numbers and the fights behind it (match, round, time in the
recording), including ones where you did it right.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

MIN_N = 5            # fights on each side of a comparison
WATCH_N = 3          # fewer than this: not even "watching"
MIN_GAP = 0.15       # difference in the raw rates
MIN_SHRUNK = 0.10    # and after shrinking
SURE = 0.8           # probability the situation is really worse
PRIOR = 4            # shrinking: worth this many fights at your overall rate
INFO_WINDOW = 20     # s: a drone, spot or callout this recent counts as fresh info
LOW_HP = 50
LOW_AMMO = 0.25      # share of the magazine

CONTACT = {"won", "died", "traded", "survived"}


def _f(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def contact(r) -> bool:
    return r.get("outcome") in CONTACT


def died(r) -> bool:
    return r.get("outcome") in ("died", "traded")


def started(r) -> bool:
    return r.get("initiated") == "player"


def pushing(r) -> bool:
    return str(r.get("advancing")) == "True"


def fresh_info(r) -> bool:
    ago = _f(r.get("last_drone_ago_s"))
    return bool((_f(r.get("spots_before"), 0) or 0) > 0
                or (ago is not None and ago <= INFO_WINDOW)
                or (_f(r.get("drone_s_before"), 0) or 0) > 0
                or (_f(r.get("team_callouts_before"), 0) or 0) > 0
                or (_f(r.get("lion_scans"), 0) or 0) > 0)


def low_hp(r) -> bool:
    hp = _f(r.get("health_before"))
    return hp is not None and hp < LOW_HP


def low_ammo(r) -> bool:
    ammo, mag = _f(r.get("ammo_before")), _f(r.get("mag_size"))
    return ammo is not None and bool(mag) and ammo / mag <= LOW_AMMO


def numbers_up(r) -> bool:
    team, enemies = _f(r.get("team_alive")), _f(r.get("enemies_alive"))
    return team is not None and enemies is not None and team > enemies


def used_utility(r) -> bool:
    return bool(r.get("utility_before"))


@dataclass
class Kind:
    """One kind of tip: in `subset`, fights where `situation` holds vs the rest, measured by `bad`."""
    id: str
    title: str
    subset: callable
    situation: callable
    bad: callable
    evidence: str           # {a_bad}/{a_n} ({ra}) in the situation, {b_bad}/{b_n} ({rb}) otherwise
    advice: str
    good_label: str         # what the good examples show


KINDS = [
    Kind("push_without_info", "Pushing without fresh info",
         lambda r: contact(r) and r.get("side") == "attack" and pushing(r),
         lambda r: not fresh_info(r), died,
         "On attack you died in {a_bad} of {a_n} fights you pushed into with no drone, spot or callout in the "
         f"{INFO_WINDOW} s before ({{ra}}). With fresh info: {{b_bad}} of {{b_n}} ({{rb}}).",
         "Drone the room or wait for a callout before you commit to the push.",
         "pushes after fresh info that you won"),
    Kind("push_without_utility", "Pushing without utility",
         lambda r: contact(r) and r.get("side") == "attack" and pushing(r),
         lambda r: not used_utility(r), died,
         "You died in {a_bad} of {a_n} attacking pushes with no gadget or grenade in the 5 s before ({ra}). "
         "With utility first: {b_bad} of {b_n} ({rb}).",
         "Clear or blind the angle with your gadget or a grenade before you swing.",
         "pushes with utility first that you won"),
    Kind("fight_on_low_health", "Taking fights on low health",
         lambda r: contact(r) and started(r),
         low_hp, died,
         f"In fights you started under {LOW_HP} HP you died {{a_bad}} of {{a_n}} times ({{ra}}). "
         "With more health: {b_bad} of {b_n} ({rb}).",
         "Under 50 HP, hold an angle and let the enemy come to you, or let a teammate entry.",
         "fights you started with healthy HP and won"),
    Kind("fight_on_low_ammo", "Starting fights on an almost empty magazine",
         lambda r: contact(r) and started(r),
         low_ammo, died,
         f"Starting a fight on a quarter of the magazine or less, you died {{a_bad}} of {{a_n}} times ({{ra}}). "
         "With more ammo: {b_bad} of {b_n} ({rb}).",
         "Reload in the quiet moment before you peek.",
         "fights you started after a reload and won"),
    Kind("peek_with_numbers", "Peeking when your team has the numbers",
         lambda r: contact(r) and started(r) and pushing(r),
         numbers_up, died,
         "When your team had more players alive, you still pushed into fights and died {a_bad} of {a_n} times "
         "({ra}). In even or losing numbers: {b_bad} of {b_n} ({rb}).",
         "With the numbers, play for the trade: hold, crossfire with a teammate, and let the enemy peek you.",
         "pushes you won when the numbers were even or against you"),
    Kind("roaming_on_defense", "Moving into fights on defense",
         lambda r: contact(r) and r.get("side") == "defense",
         pushing, died,
         "On defense you died {a_bad} of {a_n} times when you moved into the fight ({ra}). Holding a spot: "
         "{b_bad} of {b_n} ({rb}).",
         "On defense, let them come to you: pick a spot with an escape and hold it.",
         "defensive fights you held and won"),
]


@dataclass
class Tip:
    id: str
    title: str
    status: str             # "tip" or "watching"
    evidence: str
    advice: str
    n: int
    rate: float
    base: float
    sure: float
    saved: float            # fights it would have saved, roughly
    bad_examples: list = field(default_factory=list)
    good_examples: list = field(default_factory=list)
    good_label: str = ""
    bad_refs: list = field(default_factory=list)       # (match prefix, start s) of each bad example
    good_refs: list = field(default_factory=list)


def shrink(bad: int, n: int, p0: float) -> tuple[float, float]:
    """Posterior mean and variance of a rate, starting from PRIOR fights at rate p0."""
    a, b = bad + PRIOR * p0 + 0.5, n - bad + PRIOR * (1 - p0) + 0.5
    m = a / (a + b)
    return m, m * (1 - m) / (a + b + 1)


def compare(a_bad: int, a_n: int, b_bad: int, b_n: int) -> tuple[float, float, float]:
    """(shrunk rate in the situation, shrunk rate otherwise, P(situation is worse))."""
    p0 = (a_bad + b_bad) / max(1, a_n + b_n)
    ma, va = shrink(a_bad, a_n, p0)
    mb, vb = shrink(b_bad, b_n, p0)
    z = (ma - mb) / math.sqrt(va + vb) if va + vb > 0 else 0.0
    return ma, mb, 0.5 * (1 + math.erf(z / math.sqrt(2)))


def where(r) -> str:
    """'Bank 2026-11-25 R3 12:41': match, round and time in the recording."""
    t = _f(r.get("start_s"), 0) or 0
    day = f" {r['_played']}" if r.get("_played") else ""
    from .callouts import MAP_NAMES, map_slug
    m = r.get("_map") or "?"
    m = next((n for n in MAP_NAMES if map_slug(n) == map_slug(m)), m)        # "nighthavenlabs" -> "Nighthaven Labs"
    return f"{m}{day} R{r.get('round', '?')} {int(t // 60)}:{int(t % 60):02d}"


def ref(r) -> tuple:
    """Where a fight is, for a link: its match's prefix and its start in the recording."""
    return r.get("_match"), _f(r.get("start_s"), None)


def pct(x: float) -> str:
    return f"{round(100 * x)}%"


def _tip(kind_id, title, evidence, advice, good_label, a, b, bad) -> Tip | None:
    a_bad, b_bad = sum(map(bad, a)), sum(map(bad, b))
    if len(a) < WATCH_N or not b:
        return None
    ra, rb = a_bad / len(a), b_bad / len(b)
    ma, mb, sure = compare(a_bad, len(a), b_bad, len(b))
    gap = ma - mb
    if gap <= 0 or ra - rb < MIN_GAP:
        return None
    is_tip = len(a) >= MIN_N and len(b) >= MIN_N and gap >= MIN_SHRUNK and sure >= SURE
    text = evidence.format(a_bad=a_bad, a_n=len(a), ra=pct(ra), b_bad=b_bad, b_n=len(b), rb=pct(rb))
    return Tip(kind_id, title, "tip" if is_tip else "watching", text, advice, len(a), ra, rb, round(sure, 2),
               round(len(a) * gap * sure, 1),
               [where(r) for r in a if bad(r)][:3],
               [where(r) for r in b if r.get("outcome") == "won"][:2], good_label,
               [ref(r) for r in a if bad(r)][:3],
               [ref(r) for r in b if r.get("outcome") == "won"][:2])


def place_tips(rows: list[dict]) -> list[Tip]:
    """Rooms where you die much more often than on the rest of that side."""
    out = []
    fights = [r for r in rows if contact(r) and r.get("room")]
    for key in sorted({(r["_map"], r.get("side"), r["room"]) for r in fights}):
        map_name, side, room = key
        a = [r for r in fights if (r["_map"], r.get("side"), r["room"]) == key]
        b = [r for r in fights if r.get("side") == side and (r["_map"], r["room"]) != (map_name, room)]
        t = _tip(f"room:{map_name}:{side}:{room}", f"{room} on {map_name.title()} ({side})",
                 "In " + room + " you died in {a_bad} of {a_n} fights ({ra}). In your other " + side
                 + " fights: {b_bad} of {b_n} ({rb}).",
                 f"Review those fights: check how you enter {room}, and which angle keeps getting you.",
                 f"{side} fights elsewhere that you won", a, b, died)
        if t:
            out.append(t)
    return out


def find_tips(rows: list[dict]) -> list[Tip]:
    """Every tip and watched pattern in the history, best first."""
    out = []
    for k in KINDS:
        sub = [r for r in rows if k.subset(r)]
        a = [r for r in sub if k.situation(r)]
        b = [r for r in sub if not k.situation(r)]
        t = _tip(k.id, k.title, k.evidence, k.advice, k.good_label, a, b, k.bad)
        if t:
            out.append(t)
    out += place_tips(rows)
    return sorted(out, key=lambda t: (t.status != "tip", -t.saved))


def log(con, tips: list[Tip], matches: int) -> None:
    """Keep each run's numbers, so later runs can say whether a tip is getting better."""
    from datetime import datetime
    run = datetime.now().isoformat(timespec="seconds")
    with con:
        con.executemany("insert into tip_log values (?, ?, ?, ?, ?, ?)",
                        [(run, t.id, matches, t.n, t.rate, t.base) for t in tips])


def previous(con, tip_id: str):
    """The last logged (matches, n, rate) for a tip from an earlier history size, or None."""
    return con.execute("select matches, n, rate from tip_log where tip = ? and matches < "
                       "(select max(matches) from tip_log) order by run desc limit 1", (tip_id,)).fetchone()


def markdown(tips: list[Tip], matches: int, fights: int, top: int = 3, before: dict | None = None) -> str:
    """The tips page. before: {tip id: (matches, n, rate)} from an earlier run, to show the trend."""
    before = before or {}
    shown = [t for t in tips if t.status == "tip"][:top]
    watching = [t for t in tips if t.status == "watching"]
    lines = [f"# Tips from your last {matches} matches ({fights} fights)", ""]
    if not shown:
        lines += ["No tip has enough evidence yet. The patterns below are being watched.", ""]
    for i, t in enumerate(shown, 1):
        lines += [f"## {i}. {t.title}", "", t.evidence, "", f"**Try:** {t.advice}", ""]
        if t.bad_examples:
            lines.append("- Fights it cost you: " + "; ".join(t.bad_examples))
        if t.good_examples:
            lines.append(f"- Your own {t.good_label}: " + "; ".join(t.good_examples))
        if t.id in before:
            m, _, rate = before[t.id]
            trend = "better" if t.rate < rate - 0.03 else "worse" if t.rate > rate + 0.03 else "about the same"
            lines.append(f"- After {m} matches it was {pct(rate)}; now {pct(t.rate)} ({trend}).")
        lines += [f"- About {t.saved:g} fights over these matches; {pct(t.sure)} sure.", ""]
    if watching:
        lines += ["## Watching (not enough evidence yet)", ""]
        lines += [f"- **{t.title}:** {t.evidence} ({t.n} fights so far)" for t in watching]
    return "\n".join(lines) + "\n"
