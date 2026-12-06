"""Plays: each fight with what led up to it and what came after, scored in stages.

A play is built around one fight (fights.find_fights) and runs from its lead-up to a short
while after it:

    lead-up                       fight                     after
    |-- intel before (15 s) --|                              |
               |- utility (5 s) -|== shots/damage/kills ==|-- intel after (10 s) --|

The play's span is cut where the neighbouring plays start or end in the same round, so every
event of the round belongs to at most one play.

Each stage is scored by rules. A rule is a function that looks at the play (its fight, the
loadout and the events around it) and returns checks: (check name, points, reason). Adding a
new value later is one function with the @rule decorator: it picks its stage, the sides it
applies to, and its weight from score.WEIGHTS. Nothing else needs to change; the CSVs and the
report pick up new checks and stages on their own.

Stages:
  intel_before  info gathered in the 15 s before the fight (attack): drone/camera on the room,
                spots, info gadgets, cameras shot, own drone destroyed
  utility       pre-fight utility (entry/clear) in the 5 s before (attack)
  fight         the outcome: engagement (clean kills, unanswered deaths), who shot first, result;
                and health: an offensive play (walked into another room, still moving, and shot
                first) costs more the lower the player's health was (score.HEALTH_TIERS). Not for
                defenders stepping out of the bomb site into the next room before 1:30
  intel_after   info gathered or shared in the AFTER_WINDOW s after the fight, before the next
                one: droning or using cameras, spots, info gadgets. A bonus only. (The player's
                voice callouts are scored on their own: score.score_callouts.)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable

from .fights import DESTROY_POPUPS, INFO_WINDOW, _duration
from .operators import Loadout
from .score import (EARLY_ROAM_CLOCK, GUNFIGHT, HEALTH_TIERS, LOW_CLOCK, WEIGHTS, _floor, _info_gadgets_used, _name_used,
                    _utility_available)

STAGES = ("intel_before", "utility", "fight", "intel_after")
STAGE_NAMES = {"intel_before": "Intel before", "utility": "Utility", "fight": "Fight",
               "intel_after": "Intel after"}
AFTER_WINDOW = 10.0     # s after a fight that still count as its follow-up
MIN_DRONE_S = 1.0       # less drone time than this after a fight is a glance, not intel
REVEAL_GAP = 2.0        # a roster reveal this close to an enemy death is the kill, not a spot
LION_PUSH_S = 8.0       # attack: a fight up to this long after a Lion scan was taken on it
LION_LIVE = (-4.0, 2.0)  # defense: the enemy scan is live for a fight starting this close to it (s from the scan)
WEIGHTS.setdefault("intel_after_gained", 1)
WEIGHTS.setdefault("intel_after_none", -1)    # stricter scoring (2026-12-06)
WEIGHTS.setdefault("warned_none", -1)

Check = tuple[str, int, str]          # (check name, points, reason)


@dataclass
class Play:
    """One fight in context. `fight` is the dict from fights.find_fights; `after` holds what
    happened in the follow-up window (see after_context)."""
    fight: dict
    loadout: Loadout | None = None
    start_s: float = 0.0              # lead-up start
    end_s: float = 0.0                # follow-up end
    after: dict = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)

    @property
    def side(self):
        return self.fight.get("side")

    @property
    def rushed(self) -> bool:
        c = self.fight.get("clock")
        return isinstance(c, (int, float)) and c < LOW_CLOCK


@dataclass
class Rule:
    stage: str
    name: str
    fn: Callable[[Play], Iterable[Check] | Check | None]
    sides: tuple[str, ...]


RULES: list[Rule] = []


def rule(stage: str, sides: tuple[str, ...] = ("attack", "defense")):
    """Register a scoring rule, e.g. `@rule("fight")` or `@rule("utility", sides=("attack",))`."""
    assert stage in STAGES, stage

    def deco(fn):
        RULES.append(Rule(stage, fn.__name__, fn, sides))
        return fn
    return deco


# ---- building plays ---------------------------------------------------------------------------

def build_plays(rows: list[dict], events: list[dict], fights: list[dict],
                loadouts: dict[int, Loadout] | None = None) -> list[dict]:
    """One scored play per fight (see top), in time order. Also writes the score onto each
    fight ('score', 'reasons') so the fights CSV and older callers keep working."""
    plays = []
    by_round: dict = {}
    for f in fights:
        by_round.setdefault(f["round"], []).append(f)
    for rnd, ff in by_round.items():
        ff = sorted(ff, key=lambda f: f["start_s"])
        rr = [r for r in rows if r.get("round") == rnd]
        ev = [e for e in events if e.get("round") == rnd]
        round_end = rr[-1]["video_s"] if rr else max(f["end_s"] for f in ff)
        for i, f in enumerate(ff):
            prev_end = ff[i - 1]["end_s"] if i else None
            nxt = ff[i + 1]["start_s"] if i + 1 < len(ff) else None
            start = f["start_s"] - INFO_WINDOW
            if prev_end is not None:
                start = max(start, prev_end)
            end = min(x for x in (f["end_s"] + AFTER_WINDOW, nxt, round_end) if x is not None)
            end = max(end, f["end_s"])
            p = Play(fight=f, loadout=(loadouts or {}).get(rnd), start_s=start, end_s=end,
                     events=[e for e in ev if start <= e["video_s"] <= end])
            p.after = after_context(f, end, rr, ev)
            plays.append(p)
    plays.sort(key=lambda p: p.fight["start_s"])
    out = []
    for n, p in enumerate(plays, 1):
        res = score_play(p)
        f = p.fight
        f["score"], f["reasons"] = res["score"], res["reasons"]
        out.append({"play": n, "round": f["round"], "side": f.get("side"), "fight": f.get("fight"),
                    "start_s": round(p.start_s, 2), "fight_start_s": f["start_s"], "fight_end_s": f["end_s"],
                    "end_s": round(p.end_s, 2), "clock": f.get("clock"), "after_plant_s": f.get("after_plant_s"),
                    "room": f.get("room"), "outcome": f.get("outcome"), "kills": f.get("kills"),
                    **{f"score_{s}": res["stages"].get(s) for s in STAGES},
                    "score": res["score"], "reasons": res["reasons"],
                    "intel_after": p.after.get("summary", ""),
                    "timeline": " | ".join(_timeline_item(e, f["start_s"]) for e in p.events)})
    return out


def after_context(f: dict, end: float, rows: list[dict], events: list[dict]) -> dict:
    """What the player learned between the end of the fight and `end`."""
    t0 = f["end_s"]
    win_rows = [r for r in rows if t0 < r["video_s"] <= end]
    win_ev = [e for e in events if t0 < e["video_s"] <= end]
    downs = [e["video_s"] for e in events if e["event"] == "enemy_down"]
    drone = [r for r in win_rows if r.get("drone_view")]
    rooms = sorted({r.get("callout") for r in drone if r.get("callout")})
    spots = [e for e in win_ev if (e["event"] == "popup" and e["detail"] == "Enemy Identified")
             or (e["event"] == "enemy_known" and not any(abs(e["video_s"] - d) <= REVEAL_GAP for d in downs))]
    gadgets = [e for e in win_ev if e["event"] in ("unique_gadget_used", "secondary_gadget_used")]
    lost = [e for e in win_ev if e["event"] == "drone_lost"]
    cleared = [e for e in win_ev if e["event"] == "popup" and e["detail"] in DESTROY_POPUPS]
    drone_s = _duration(drone, rows)
    parts = [f"droned {', '.join(rooms) or 'somewhere'} ({drone_s:.0f} s)" if drone_s >= MIN_DRONE_S else "",
             f"{len(spots)} spot(s)" if spots else "",
             f"drone destroyed ({', '.join(e.get('detail') or '?' for e in lost)})" if lost else "",
             f"cleared {len(cleared)} camera(s)/drone(s)" if cleared else ""]
    return {"window_s": round(end - t0, 1), "drone_s": round(drone_s, 1), "drone_rooms": rooms,
            "spots": len(spots), "gadgets": gadgets, "drone_lost": len(lost), "cleared": len(cleared),
            "summary": ", ".join(p for p in parts if p)}


def _timeline_item(e: dict, t0: float) -> str:
    d = f" {e['detail']}" if e.get("detail") else ""
    return f"{e['video_s'] - t0:+.1f}s {e['event']}{d}"


# ---- scoring ----------------------------------------------------------------------------------

def score_play(p: Play) -> dict:
    """{'score', 'stages': {stage: points}, 'checks': [(stage, check, points, reason)], 'reasons'}.
    Plays whose fight isn't a gunfight (shots at nothing, a drone shot) aren't scored."""
    f = p.fight
    if p.side not in ("attack", "defense") or f.get("outcome") not in GUNFIGHT:
        return {"score": None, "stages": {}, "checks": [], "reasons": f"not scored ({f.get('outcome', '?')})"}
    checks = []
    for r in RULES:
        if p.side not in r.sides:
            continue
        got = r.fn(p)
        if got is None:
            continue
        for c in ([got] if isinstance(got, tuple) else got):
            checks.append((r.stage, *c))
    checks.sort(key=lambda c: STAGES.index(c[0]))    # stable: rule order within a stage
    stages = {}
    for s, _, pts, _ in checks:
        stages[s] = stages.get(s, 0) + pts
    return {"score": sum(c[2] for c in checks), "stages": stages, "checks": checks,
            "reasons": "; ".join(f"{c} {p:+d}: {r}" for _, c, p, r in checks)}


def score_fight(f: dict, lo: Loadout | None = None) -> dict:
    """A fight scored on its own (no follow-up window known): the before and fight stages."""
    return score_play(Play(fight=f, loadout=lo))


def stage_of(check: str) -> str | None:
    """Which stage a check name belongs to ('info' -> 'intel_before')."""
    return next((r.stage for r in RULES if CHECK_OF.get(r.name, r.name) == check), None)


# ---- the rules ----------------------------------------------------------------------------------
# Rule function name -> check name shown in reasons (kept short and stable for the report/CSVs).
CHECK_OF = {"intel_before": "info", "warned_before": "info", "after_kill": "refrag",
            "low_hp_entry": "numbers", "magazine": "reload", "utility_before": "utility", "engagement": "engagement",
            "initiative": "initiative", "outcome": "outcome", "intel_after": "intel_after",
            "health_push": "health", "enemy_scan": "lion"}


@rule("intel_before", sides=("defense",))
def warned_before(p: Play) -> Check:
    """Defense: a teammate's voice callout of the attackers in the 15 s before the fight (r6playbook.audio).
    Only a bonus: defenders hold and wait, so having no warning isn't a mistake."""
    f = p.fight
    called = list(dict.fromkeys(x for x in (f.get("team_callouts_before") or "").split("|") if x))
    called_rooms = [r for r in (f.get("team_callout_rooms_before") or "").split("|") if r]
    cams = [r for r in (f.get("drone_rooms_before") or "").split("|") if r]
    if f.get("room") and f["room"] in called_rooms:
        return "info", WEIGHTS["info_same_area"], f"a teammate called out {f['room']} in the 15 s before"
    if f.get("room") and f["room"] in cams:
        return "info", WEIGHTS["cams_same_area"], f"watched {f['room']} on cameras in the 15 s before"
    if called:
        return "info", WEIGHTS["info_elsewhere"], f"a teammate called out {', '.join(called)} in the 15 s before"
    if cams:
        return "info", WEIGHTS["cams_elsewhere"], f"checked cameras ({', '.join(cams)}) in the 15 s before"
    return "info", WEIGHTS["warned_none"], "no camera check in the 15 s before"


@rule("intel_before", sides=("attack",))
def intel_before(p: Play) -> Check:
    f, lo = p.fight, p.loadout
    c = "info"
    gadget_info = _info_gadgets_used(f, lo)
    if not f.get("moved_in"):
        return c, 0, "n/a: holding a position, not entering"
    if p.rushed:
        return c, 0, f"n/a: {f['clock']} s left"
    rooms = [r for r in (f.get("drone_rooms_before") or "").split("|") if r]
    spots = f.get("spots_before") or 0
    cleared = f.get("cleared_before") or 0
    lost = [r for r in (f.get("drone_lost_before") or "").split("|") if r]
    called = [x for x in (f.get("team_callouts_before") or "").split("|") if x]
    scans = [x for x in (f.get("lion_scans") or "").split("|") if x.startswith("-")]   # a teammate's scan before it
    called_rooms = [r for r in (f.get("team_callout_rooms_before") or "").split("|") if r]
    if f["room"] and f["room"] in called_rooms:
        return c, WEIGHTS["info_same_area"], f"a teammate called out {f['room']} in the 15 s before"
    fresh = [s for s in _scan_times(f) if -LION_PUSH_S <= s <= 0.5]
    if fresh:
        whose = "your" if p.loadout and p.loadout.operator == "lion" else "a teammate's"
        return c, WEIGHTS["info_same_area"], f"pushed on {whose} Lion scan ({-fresh[-1]:.0f} s after it)"
    if f["room"] and f["room"] in lost:
        return c, WEIGHTS["info_same_area"], f"drone destroyed in {f['room']} in the 15 s before: knew an enemy was there"
    if f["room"] and f["room"] in rooms:
        return c, WEIGHTS["info_same_area"], f"droned {f['room']} in the 15 s before"
    if rooms and any(_floor(r) == _floor(f["room"]) for r in rooms):
        return c, WEIGHTS["info_same_area"], f"droned the same floor ({', '.join(rooms)}) in the 15 s before"
    if rooms or spots or cleared or lost or gadget_info or called or scans:
        what = ", ".join(filter(None, [f"droned {', '.join(rooms)}" if rooms else "",
                                       f"used {gadget_info}" if gadget_info else "",
                                       f"drone destroyed ({', '.join(lost)})" if lost else "",
                                       f"{spots} spot(s)" if spots else "",
                                       f"cleared {cleared} camera(s)/drone(s)" if cleared else "",
                                       f"teammate called out {', '.join(dict.fromkeys(called))}" if called else "",
                                       "a teammate's Lion scan" if scans else ""]))
        return c, WEIGHTS["info_elsewhere"], f"some info: {what}, not on this area"
    if f.get("drones_left") == 0 and f.get("last_drone_ago_s") is None:
        return c, 0, "n/a: no drones left"
    ago = f.get("last_drone_ago_s")
    seen = f.get("seen_before_s")
    if f.get("round_from_start") is False and seen is not None and seen < 15:
        return c, 0, f"n/a: the footage starts {seen:.0f} s before the fight (droning before it can't be seen)"
    if ago is not None:
        last = f"last drone {ago:.0f} s earlier"
    else:
        last = "no drone this round" if f.get("round_from_start") is not False else "no drone in the footage before it"
    return c, WEIGHTS["info_none"], f"entered {f['room'] or 'the room'} with no info ({last})"


def _scan_times(f: dict) -> list[float]:
    """Lion scans around a fight, in s from its start (negative: before)."""
    out = []
    for x in (f.get("lion_scans") or "").split("|"):
        try:
            out.append(float(x.rstrip("s")))
        except ValueError:
            pass
    return sorted(out)


@rule("fight", sides=("defense",))
def enemy_scan(p: Play) -> Check | None:
    """Defense: the attackers' Lion scan shows anyone who moves. Moving into a fight while it was
    live and dying costs a point; holding still through it and winning earns one."""
    f = p.fight
    live = [s for s in _scan_times(f) if LION_LIVE[0] <= -s <= LION_LIVE[1]]
    if not live:
        return None
    if f.get("moved_in") and f.get("outcome") == "died":
        return "lion", -1, "moved during the enemy's Lion scan and died: stay still while it's live"
    if not f.get("moved_in") and f.get("outcome") == "won":
        return "lion", 1, "held still through the enemy's Lion scan and won the fight"
    return None


@rule("utility", sides=("attack",))
def utility_before(p: Play) -> Check:
    f, lo = p.fight, p.loadout
    c = "utility"
    used = f.get("utility_before") or ""
    avail, what = _utility_available(f, lo)
    if p.rushed:
        return c, 0, f"n/a: {f['clock']} s left"
    if not f.get("moved_in") and not used:
        # utility is for taking a fight, not for one that comes to you while holding
        return c, 0, "n/a: holding a position, not entering"
    if "secondary_gadget_used" in used or "unique_gadget_used" in used:
        return c, WEIGHTS["utility_used"], f"used {_name_used(used, lo)} first"
    if avail is None:
        return c, 0, "n/a: no loadout given"
    if not avail:
        return c, 0, f"n/a: {what}"
    return c, WEIGHTS["utility_missed"], f"{what} available, not used"


@rule("fight")
def engagement(p: Play) -> list[Check]:
    f = p.fight
    out = []
    n = f.get("clean_kills") or 0
    if n:
        out.append(("engagement", n * WEIGHTS["engagement_clean_kill"],
                    f"{n} clean kill(s): no damage taken within 2 s"))
    if f.get("died_unanswered") is True:
        out.append(("engagement", WEIGHTS["engagement_unanswered_death"],
                    "died without returning fire (no shots in the 2 s before)"))
    elif f.get("died_unanswered") is None and f.get("outcome") in ("died", "traded"):
        out.append(("engagement", 0, "unclear if fire was returned (ammo unreadable)"))
    return out


@rule("fight")
def initiative(p: Play) -> Check:
    i = p.fight.get("initiated")
    if i == "player":
        return "initiative", WEIGHTS["initiative_player"], "shot first"
    if i == "enemy":
        return "initiative", WEIGHTS["initiative_enemy"], "caught: took damage before firing"
    return "initiative", 0, "unclear who shot first"


@rule("fight")
def outcome(p: Play) -> Check:
    f = p.fight
    o = f["outcome"]
    return "outcome", WEIGHTS.get(f"outcome_{o}", 0), {
        "won": f"won ({f.get('kills', 0)} kill(s))", "traded": "traded", "died": "died", "survived": "survived"}[o]


@rule("fight")
def after_kill(p: Play) -> Check | None:
    """After a kill, expect a re-frag (the team's rule, clip review 2026-11-25): hold for it or
    change angle; don't push on or swing, and don't re-peek the angle the kill revealed.
      pushed on   moved after the kill and took this fight by swinging (shot first) or died: -2
      re-peeked   same room as the kill, and the enemy shot first: -2
      held/reset  the enemy came to you while you held, or you fought from a new angle: +1"""
    f = p.fight
    if f.get("post_kill_moved") and f.get("post_kill_s") is not None:      # within this fight
        # moving after a kill is right when it's to a safer angle (clip 8), wrong when it's
        # into the re-frag (clip 3); what happened next is the evidence until the scene model
        # can see cover
        if f.get("post_kill_hurt") or f.get("outcome") in ("died", "traded"):
            what = "died" if f.get("outcome") in ("died", "traded") else "took damage"
            return ("refrag", WEIGHTS["refrag_pushed"],
                    f"pushed on after your kill and {what} {f['post_kill_s']:.0f} s later: expect a re-frag, hold or reset")
        return ("refrag", WEIGHTS["refrag_reset"],
                f"rotated after your kill and took the next fight cleanly {f['post_kill_s']:.0f} s later")
    t = f.get("after_kill_s")
    if t is None:
        return None
    moved, room, killroom = f.get("moved_after_kill"), f.get("room") or "", f.get("kill_room") or ""
    if room and room == killroom and f.get("outcome") in ("died", "traded"):
        return "refrag", WEIGHTS["refrag_repeek"], f"re-peeked {room} {t:.0f} s after your kill there: the enemy knew the angle"
    if moved and (f.get("initiated") == "player" or f.get("outcome") in ("died", "traded")):
        if room and killroom and room != killroom and f.get("outcome") == "won" and f.get("initiated") == "player":
            return "refrag", WEIGHTS["refrag_reset"], f"changed angle after your kill ({killroom} -> {room}) and won"
        return "refrag", WEIGHTS["refrag_pushed"], f"pushed on {t:.0f} s after a kill: expect a re-frag, hold or reset"
    if moved is False and f.get("initiated") == "enemy" and f.get("outcome") in ("won", "survived"):
        return "refrag", WEIGHTS["refrag_reset"], f"held for the re-frag {t:.0f} s after your kill and won it"
    return "refrag", 0, f"{t:.0f} s after a kill"


@rule("fight")
def low_hp_entry(p: Play) -> Check | None:
    """Taking the entry on low health while your team has the numbers (clip review: let a
    healthy teammate go first). Walked into another room (not holding), under 50 HP, more of
    your team alive than theirs."""
    f = p.fight
    hp, team, enemy = f.get("health_before"), f.get("team_alive"), f.get("enemies_alive")
    if not f.get("moved_in") or f.get("advancing") is False or None in (hp, team, enemy):
        return None
    if hp < 50 and team > enemy:
        return ("numbers", WEIGHTS["low_hp_with_numbers"],
                f"took the entry on {hp} HP while up {team}v{enemy}: let a healthy teammate go first")
    return None


@rule("fight")
def magazine(p: Play) -> Check | None:
    """Reload discipline (clips 10, 11): topping up in a safe moment before choosing a fight
    is good; choosing a fight with a nearly empty magazine is not. Only fights you started
    (shot first), and only weapon 1, whose magazine size is the most rounds seen this round."""
    f = p.fight
    if f.get("initiated") != "player" or f.get("ammo_before") is None or (f.get("mag_size") or 0) < 8:
        return None
    if f.get("reloaded_before"):
        return "reload", WEIGHTS["reload_topped_up"], "reloaded before taking the fight"
    if f["ammo_before"] <= 0.25 * f["mag_size"]:
        return ("reload", WEIGHTS["reload_low_mag"],
                f"started the fight with {f['ammo_before']} of {f['mag_size']} rounds")
    return None


def offensive(f: dict) -> tuple[bool | None, str]:
    """(offensive play?, why not). Offensive = walked into another room in the MOVE_WINDOW s
    before, was still moving when it started (if motion was read), and shot first. Holding a
    position, standing still in the room, or reacting to an enemy's attack isn't offensive."""
    if not f.get("moved_in"):
        return False, "holding a position"
    if f.get("advancing") is False:
        return False, "standing still when the fight started"
    if f.get("initiated") == "enemy":
        return False, "reacting: the enemy shot first"
    if f.get("initiated") != "player":
        return None, "unclear who shot first"
    return True, ""


@rule("fight")
def health_push(p: Play) -> Check:
    """The lower the health, the higher the penalty for an offensive play (see offensive)."""
    f = p.fight
    off, why = offensive(f)
    if not off:
        return "health", 0, f"n/a: {why}"
    hp = f.get("health_before")
    if hp is None:
        return "health", 0, "n/a: health not read before the fight"
    if p.rushed and p.side == "attack":
        return "health", 0, f"n/a: {f['clock']} s left, had to push"
    site = [s for s in (f.get("site") or "").split("|") if s]
    clock = f.get("clock")
    if (p.side == "defense" and f.get("came_from") in site and isinstance(clock, (int, float))
            and clock >= EARLY_ROAM_CLOCK):
        return "health", 0, (f"n/a: early roam from site ({f['came_from']}) into {f['room'] or 'the next room'}"
                             f" at {clock // 60}:{clock % 60:02d}")
    pts = next(pts for floor, pts in HEALTH_TIERS if hp >= floor)
    where = f"into {f['room']}" if f.get("room") else "into a new room"
    return "health", pts, (f"pushed {where} at {hp} health" + ("" if pts else " (healthy)"))


@rule("intel_after", sides=("attack",))
def intel_after(p: Play) -> Check | None:
    """Bonus for learning something right after the fight (re-droning, cams, spots, an info
    gadget): the next fight starts from better info. No penalty when there's none: a dead
    player can't, and a fight that ends the round leaves nothing to learn. Attack only, like
    intel before (defense identifications are scored per round already)."""
    a = p.after
    if not a:                           # scored without a follow-up window (score_fight)
        return None
    if p.fight.get("outcome") in ("died", "traded"):
        # dead attackers spectate: teammates' drones and spots aren't the player's intel (their
        # own callouts after dying are scored as callouts, score.score_callouts)
        return "intel_after", 0, "n/a: died in the fight"
    lo = p.loadout
    info_gadgets = [e for e in a.get("gadgets", [])
                    if lo and ((e["event"] == "unique_gadget_used" and lo.unique_category == "info")
                               or (e["event"] == "secondary_gadget_used" and lo.gadget_category == "info"))]
    summary = a.get("summary", "")
    if info_gadgets:
        names = ", ".join(dict.fromkeys(lo.unique if e["event"] == "unique_gadget_used" else lo.gadget
                                        for e in info_gadgets))
        summary = ", ".join(filter(None, [summary, f"used {names}"]))
    if (a.get("drone_s", 0) >= MIN_DRONE_S or a.get("spots") or a.get("drone_lost") or a.get("cleared")
            or info_gadgets):
        return "intel_after", WEIGHTS["intel_after_gained"], f"{summary} in the {a['window_s']:.0f} s after"
    return "intel_after", WEIGHTS["intel_after_none"], f"none in the {a['window_s']:.0f} s after"
