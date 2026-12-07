"""Strategy tips from your own match history (r6playbook.history): evidence, not generated text.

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

With a profile (r6playbook.profile), tips that matter for your role on that side rank higher
(ROLE_FOCUS) and some carry advice worded for it (ROLE_ADVICE). Fights know the operator you
played that round when the match has its replay (`_roles`), which adds the role kinds (using
your breach or intel gadget before fighting, opening fights when you're not the entry) and a
comparison of your role's operators with the rest.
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


def plays(r, *roles) -> bool:
    """The operator you played that fight has one of these roles (any, not just its main)."""
    return bool(set(r.get("_roles") or ()) & set(roles))


def main_role(r) -> str | None:
    return (r.get("_roles") or [None])[0]


def unique_unused(r) -> bool:
    return (_f(r.get("unique_left"), 0) or 0) > 0


def unique_not_just_used(r) -> bool:
    return not (_f(r.get("unique_used_info_window"), 0) or 0)


def opening_fight(r) -> bool:
    return _f(r.get("team_alive")) == 5 and _f(r.get("enemies_alive")) == 5


# Stages of the action phase (the user's, 2026-12-07; docs/plan_stages.md): by the round clock at
# the fight's start. After the plant the clock is the defuser's, so a fight then is in the Plant stage.
STAGES = [("opening", "Opening", "the first 30 s", 150), ("early", "Early", "2:30–2:00", 120),
          ("mid", "Mid", "2:00–1:00", 60), ("late", "Late", "1:00–0:30", 30), ("plant", "Plant", "the last 30 s", None)]
STAGE_ADVICE = {
    ("opening", "attack"):
        "The Opening is for quick picks that give your team the numbers. Take those duels with a teammate ready to trade, and drone first so the pick is on your terms.",
    ("opening", "defense"):
        "The Opening is for quick picks that give your team the numbers. Take early duels only from a spot you've prepared, with an escape, so a lost one doesn't hand them the advantage.",
    ("early", "attack"):
        "Early is for finding out how they plan to win: where the anchors and roamers are. Learn that before you commit, and if you lost someone in the Opening, win the numbers back with picks you're sure of.",
    ("early", "defense"):
        "Early is for reading their win condition: where they're droning and breaching. If you lost a player in the Opening, pick fights that win the numbers back instead of trading evenly.",
    ("mid", "attack"):
        "Mid is for building pressure and angles for the late push, not for forcing the round: take space with utility and keep the team alive.",
    ("mid", "defense"):
        "Mid is for building pressure and angles to set up your hold: deny their space with utility instead of taking risky duels.",
    ("late", "attack"):
        "Late is when the pressure turns into an opening for the plant: fight for the plant spot, not for kills away from it.",
    ("late", "defense"):
        "Late is when the pressure turns into plays: kill the defuser carrier and deny the pickup.",
    ("plant", "attack"):
        "In the Plant stage, if your team opened angles for the plant, take it: play the plant, not the duel.",
    ("plant", "defense"):
        "In the Plant stage, if you denied the carrier, hold the case and play for time: they have to come to you. If they still have the defuser, keep them out of site until the timer forces a rushed plant, then take the initiative and kill them.",
}


def stage(r) -> str | None:
    """The fight's stage ('opening' ... 'plant'), or None without a clock."""
    if r.get("after_plant_s") not in (None, ""):
        return "plant"
    c = _f(r.get("clock"))
    if c is None:
        return None
    return next(sid for sid, _, _, lo in STAGES if lo is None or c >= lo)


def margin(r) -> float | None:
    """Your team's players alive minus theirs when the fight started."""
    team, enemies = _f(r.get("team_alive")), _f(r.get("enemies_alive"))
    return None if team is None or enemies is None else team - enemies


def stage_tag(r) -> str:
    """The fight's stage and the numbers for the match timeline: 'Late, 4v2' ('' when unknown)."""
    sid = stage(r)
    name = next((n for s, n, _, _ in STAGES if s == sid), None)
    team, enemies = _f(r.get("team_alive")), _f(r.get("enemies_alive"))
    nums = f"{int(team)}v{int(enemies)}" if team is not None and enemies is not None else None
    return ", ".join(x for x in (name, nums) if x)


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
    # role kinds: need the operator of the round (the match's replay)
    Kind("breach_unused", "Fighting before you've breached",
         lambda r: contact(r) and r.get("side") == "attack" and plays(r, "hard_breach", "soft_breach"),
         unique_unused, died,
         "On a breaching operator you died in {a_bad} of {a_n} fights you took with breach charges still "
         "unused ({ra}). Once they were used: {b_bad} of {b_n} ({rb}).",
         "Your breach is the team's way in: get it on the wall before you take fights, and let a teammate "
         "entry first.",
         "fights after your breach that you won"),
    Kind("intel_unused", "Fighting before using your intel gadget",
         lambda r: contact(r) and plays(r, "intel"),
         unique_not_just_used, died,
         "On an intel operator you died in {a_bad} of {a_n} fights with no use of your gadget in the "
         f"{INFO_WINDOW} s before ({{ra}}). Right after using it: {{b_bad}} of {{b_n}} ({{rb}}).",
         "Use the gadget first and call what it shows; the fight goes better once someone knows where they are.",
         "fights right after your gadget that you won"),
    Kind("opening_off_entry", "Taking the opening fight when you're not the entry",
         lambda r: contact(r) and started(r) and r.get("side") == "attack" and main_role(r) is not None
         and main_role(r) not in ("fragger", "flex"),
         opening_fight, died,
         "On a support, breach or intel operator you started the round's first fight {a_n} times and died "
         "in {a_bad} ({ra}). Later fights you started: {b_bad} of {b_n} ({rb}).",
         "Let the entry take the first fight and be ready to trade it; your utility matters more alive.",
         "later fights you started and won"),
]

# side of each kind (missing: both); how much a kind matters for a role (1: no more than others)
KIND_SIDE = {"push_without_info": "attack", "push_without_utility": "attack", "roaming_on_defense": "defense",
             "breach_unused": "attack", "opening_off_entry": "attack"}
ROLE_FOCUS = {
    "push_without_info": {"fragger": 1.5, "flank": 1.3, "intel": 1.3},
    "push_without_utility": {"fragger": 1.5, "soft_breach": 1.3, "support": 1.3},
    "fight_on_low_health": {"roamer": 1.3, "fragger": 1.2},
    "fight_on_low_ammo": {"fragger": 1.3},
    "peek_with_numbers": {"support": 1.3, "anchor": 1.3, "fragger": 1.2},
    "roaming_on_defense": {"anchor": 1.6, "support": 1.4, "trapper": 1.4, "anti_gadget": 1.4, "roamer": 0.5},
    "breach_unused": {"hard_breach": 1.6, "soft_breach": 1.4},
    "intel_unused": {"intel": 1.6},
    "opening_off_entry": {"support": 1.5, "hard_breach": 1.5, "intel": 1.3},
}
# one kind per stage and side: your fights in that stage vs your other fights on that side
for _sid, _name, _when, _ in STAGES:
    for _side in ("attack", "defense"):
        KINDS.append(Kind(f"stage_{_sid}_{_side}", f"{_name} stage on {_side}",
                          (lambda side: lambda r: contact(r) and r.get("side") == side and stage(r) is not None)(_side),
                          (lambda sid: lambda r: stage(r) == sid)(_sid), died,
                          f"On {_side} in the {_name} stage ({_when}) you died in {{a_bad}} of {{a_n}} fights ({{ra}}). "
                          f"In your other {_side} fights: {{b_bad}} of {{b_n}} ({{rb}}).",
                          STAGE_ADVICE[(_sid, _side)], f"{_side} fights in other stages that you won"))
        KIND_SIDE[f"stage_{_sid}_{_side}"] = _side

# man advantage (the user's rules): two or more players up or down
ADVANTAGE = [   # id, title, side, up/down, the situation, evidence, advice, what the good examples show
    ("defense_up_two", "Starting fights when up two on defense", "defense", "up", "started",
     "Up two or more on defense, you died in {a_bad} of {a_n} fights you started ({ra}). Fights they started: {b_bad} of {b_n} ({rb}).",
     "Up two on defense, play safer and make the attackers move: hold your angles and let them come to you.",
     "fights they started that you won"),
    ("defense_down_two", "Waiting when down two on defense", "defense", "down", "waited",
     "Down two or more on defense, you died in {a_bad} of {a_n} fights you let them start ({ra}). Fights you started: {b_bad} of {b_n} ({rb}).",
     "Down two on defense, waiting lets them take the site on their terms: take the initiative, isolate one attacker at a time and close the gap.",
     "fights you started that you won"),
    ("attack_up_two", "Fighting without utility when up two on attack", "attack", "up", "no_utility",
     "Up two or more on attack, you died in {a_bad} of {a_n} fights with no utility first ({ra}). With utility: {b_bad} of {b_n} ({rb}).",
     "Up two on attack, flood the site with utility and go for a fast plant with as much control as you can.",
     "fights with utility first that you won"),
    ("attack_down_two", "Starting fights when down two on attack", "attack", "down", "started",
     "Down two or more on attack, you died in {a_bad} of {a_n} fights you started ({ra}). Fights they started: {b_bad} of {b_n} ({rb}).",
     "Down two on attack, use the time: set traps, let the defenders come to you, and pick off the ones who leave site to hunt you.",
     "fights they started that you won"),
]
_ACTS = {"started": started, "waited": lambda r: not started(r), "no_utility": lambda r: not used_utility(r)}
for _id, _title, _side, _way, _act, _ev, _adv, _good in ADVANTAGE:
    KINDS.append(Kind(_id, _title,
                      (lambda side, way: lambda r: contact(r) and r.get("side") == side and margin(r) is not None
                       and (margin(r) >= 2 if way == "up" else margin(r) <= -2))(_side, _way),
                      _ACTS[_act], died, _ev, _adv, _good))
    KIND_SIDE[_id] = _side

OFF_ROLE_FOCUS = 1.2
ROLE_ADVICE = {
    ("push_without_info", "fragger"): "As the entry, ask for a drone or a callout on the room before you go: "
        "your trade can't save a push into a crossfire nobody saw.",
    ("push_without_utility", "fragger"): "Entry behind a flash, smoke or frag, or ask your support to clear "
        "the angle for you first.",
    ("peek_with_numbers", "support"): "Up in numbers your job is the trade: stay behind the entry and let them peek you.",
    ("peek_with_numbers", "anchor"): "Up in numbers the site is yours: hold your angle and make them come.",
    ("fight_on_low_health", "roamer"): "Hurt as a roamer, fall back towards site and heal or play for time; "
        "don't take another fight alone.",
    ("roaming_on_defense", "anchor"): "Your job is the site: hold an angle with an escape route and let the "
        "roamers take the fights outside.",
    ("roaming_on_defense", "roamer"): "Roaming is your job, so keep at it, but take one fight and move: "
        "re-peeking the same spot is what gets roamers caught.",
}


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
    role: str | None = None                            # the profile role it's ranked up for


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


def off_role_tips(rows: list[dict], profile: dict) -> list[Tip]:
    """Per side with a role: fights on operators outside your role vs on your role's operators."""
    from .profile import role_name
    out = []
    for side in ("attack", "defense"):
        role = profile.get(side)
        if not role or role == "flex":
            continue
        name = role_name(side, role) or role
        sub = [r for r in rows if contact(r) and r.get("side") == side and r.get("_roles")]
        a = [r for r in sub if role not in r["_roles"]]
        b = [r for r in sub if role in r["_roles"]]
        t = _tip(f"off_role:{side}", f"Off-role operators on {side}",
                 f"On {side} you died in {{a_bad}} of {{a_n}} fights on operators outside your role, {name} "
                 f"({{ra}}). On {name} operators: {{b_bad}} of {{b_n}} ({{rb}}).",
                 f"Pick a {name} operator when the lineup allows it, or agree the swap with the team before the round.",
                 f"{name} fights you won", a, b, died)
        if t:
            t.role = name
            out.append(t)
    return out


def focus(t: Tip, profile: dict) -> tuple[float, str | None, str | None]:
    """(rank weight, role id, role name) of a tip under a profile: the role on the tip's side it
    matters most for (weight > 1), or one it matters less for (< 1)."""
    from .profile import role_name
    kid = t.id.split(":")[0]
    if kid == "off_role":
        side = t.id.split(":")[1]
        return OFF_ROLE_FOCUS, profile.get(side), t.role
    if kid == "room":
        return 1.0, None, None
    table = ROLE_FOCUS.get(kid, {})
    sides = [KIND_SIDE[kid]] if kid in KIND_SIDE else ["attack", "defense"]
    got = [(table.get(profile.get(s), 1.0), profile.get(s), s) for s in sides if profile.get(s)]
    if not got:
        return 1.0, None, None
    w, role, side = max(got, key=lambda g: g[0]) if any(g[0] > 1 for g in got) else min(got, key=lambda g: g[0])
    if w == 1.0:
        return 1.0, None, None
    return w, role, role_name(side, role)


def find_tips(rows: list[dict], profile: dict | None = None) -> list[Tip]:
    """Every tip and watched pattern in the history, best first. profile: {"attack", "defense"}
    role ids (r6playbook.profile.effective) to rank and word the tips for."""
    out = []
    for k in KINDS:
        sub = [r for r in rows if k.subset(r)]
        a = [r for r in sub if k.situation(r)]
        b = [r for r in sub if not k.situation(r)]
        t = _tip(k.id, k.title, k.evidence, k.advice, k.good_label, a, b, k.bad)
        if t:
            out.append(t)
    out += place_tips(rows)
    if not profile:
        return sorted(out, key=lambda t: (t.status != "tip", -t.saved))
    out += off_role_tips(rows, profile)
    weight = {}
    for t in out:
        w, role, name = focus(t, profile)
        weight[t.id] = w
        t.role = name if w > 1 else None
        if role and (t.id, role) in ROLE_ADVICE:
            t.advice = ROLE_ADVICE[(t.id, role)]
    return sorted(out, key=lambda t: (t.status != "tip", -t.saved * weight[t.id]))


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
