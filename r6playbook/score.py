"""Scoring weights and the round-level items. Fights are scored as plays in r6playbook.plays
(intel before, utility, the fight, intel after); the checks below are described here.

Each check is met, missed, or doesn't apply (n/a), and every result carries a reason in plain
words, so the report can say why. A player is never marked down for a tool they didn't have:
no drones left, no pre-fight utility in their loadout, or no loadout given.

Checks (attack, gunfights only):
  info       walked into the fight: did they drone/camera the area or get a spot in the 15 s
             before? Same room counts fully, a different room on the same floor partly.
             Using an info gadget (the operator's unique or secondary tagged 'info' in
             operators.json: Lion, Jackal, Dokkaebi...) in the 15 s before counts like a spot.
             Shooting enemy cameras/drones on the way in counts as some info; so does having
             the drone you were watching destroyed (an enemy was next to it), fully if that
             was in the room of the fight.

Prep intel (attack): at the start of the action phase, +1 per enemy operator known from
the roster (icon shown, or already dead) and -1 per one still unknown ("?"): -5 to +5.
Intel (defense): attackers can't be seen in prep, so +1 for each attacker identified during
the action phase (a roster slot turning from "?" to an icon), no penalty for unknowns.

Setup (defense): +1 for each secondary gadget placed in prep or the first 15 s of the action
phase (barbed wire, bulletproof camera, deployable shield, observation blocker, proximity
alarm, and nitro cells / impact grenades, which then are rotation setup). +1 for each use of
the unique gadget, at any time. -2 for each secondary gadget still unused when the round
ends, -4 each if the player dies with it.

Operator rules (both sides, data/operator_rules.json, a draft): what each operator's own
gadget is for, judged once a round: a hard breach or info gadget used by 1:30, defenders'
anti-gadget, traps and cameras placed in setup time, nothing left over at the end.

Utility on its own (attack):
  wasted     a grenade (frag/stun/EMP) thrown with nothing to show for it: no pop-up (kill,
             gadget destroyed, ...) within PAYOFF_WINDOW s and no fight within the
             utility window (5 s): thrown too early for the fight that followed counts as wasted.
  utility    did they use pre-fight utility (entry/clear) in the 5 s before, if they had some?
  engagement was the fight a good one to take? A kill with no damage taken within 2 s either
             side is the best result there is (+3 per kill); dying without firing a shot in
             the 2 s before is the worst (-3). Both sides.
  initiative did they shoot first, or were they caught?
  outcome    won / traded / died; weighted low on purpose: decisions matter more than results.
"""
from __future__ import annotations

from .fights import UTILITY_WINDOW
from .operators import Loadout, load as load_ops

WEIGHTS = {
    "info_same_area": 2, "info_elsewhere": 1, "info_none": -3,
    "utility_used": 2, "utility_missed": -2,
    "initiative_player": 1, "initiative_enemy": -1,
    "outcome_won": 0, "outcome_traded": 0, "outcome_died": -1,
    "utility_wasted": -1,
    "engagement_clean_kill": 2, "engagement_unanswered_death": -3,
    "roster_known": 1, "roster_unknown": -1,
    "site_found_own": 1,
    "callout_part": 1,
    "refrag_pushed": -2, "refrag_repeek": -2, "refrag_reset": 1,
    "low_hp_with_numbers": -2, "cams_same_area": 2, "cams_elsewhere": 1, "reload_topped_up": 1, "reload_low_mag": -1,
}
ROAM_EARLY = 120        # "roaming" is useful info before 2:00 (or in prep); later it's no news
# Offensive plays while hurt: (health at or above, points), checked top down. Full health
# costs nothing; the lower the health, the bigger the penalty for taking a fight on purpose.
HEALTH_TIERS = [(75, 0), (50, -1), (25, -2), (0, -3)]
# Defenders roaming out of the bomb site early aren't penalised: dangerous retakes come later.
EARLY_ROAM_CLOCK = 90    # at or above 1:30 on the round clock
ROSTER_SIDES = {"attack"}   # start-of-round intel; defense is scored by identifications instead
WEIGHTS.update({"defense_identified": 1, "defense_setup": 1, "defense_unique": 1,
                "defense_unused_end": -2, "defense_unused_death": -4})
ACTION_CLOCK = 180      # the action phase starts at 3:00
SETUP_BUFFER = 15       # defense setup still counts this long into the action phase
# Grenades whose point is a fight or a pop-up. Smokes (plants, crossings), claymores and
# breach charges do their job without either, so they're never called wasted.
WASTE_CHECKED = {"Frag Grenade", "Stun Grenade", "Impact EMP Grenade"}
PAYOFF_WINDOW = 10.0
NO_PAYOFF_POPUPS = {"Reinforced", "Enemy Identified"}
LOW_CLOCK = 20          # seconds left: no time to prepare, info/utility don't apply
GUNFIGHT = {"won", "traded", "died", "survived"}


def _floor(room: str) -> str:
    return room.split()[0] if room else ""


def _utility_available(f: dict, lo: Loadout | None) -> tuple[bool | None, str]:
    """(available, what). None = unknown (no loadout given)."""
    if lo is None:
        return None, "no loadout given"
    pre = set(load_ops()["pre_fight_categories"])
    tools = []
    if lo.gadget_category in pre and (f.get("secondary_left") or 0) > 0:
        tools.append(lo.gadget)
    if lo.unique_category in pre and (f.get("unique_left") or 0) > 0:
        tools.append(lo.unique)
    return bool(tools), ", ".join(tools) if tools else f"{lo.name} had no entry/clear utility left"


def score_fight(f: dict, lo: Loadout | None = None) -> dict:
    """A fight's checks (see r6playbook.plays, where the rules live): {'score', 'checks', 'reasons', ...}."""
    from .plays import score_fight as play_score
    return play_score(f, lo)


def _info_gadgets_used(f: dict, lo: Loadout | None) -> str:
    """Names of the player's info-tagged gadgets used in the 15 s before the fight, or ''."""
    if lo is None:
        return ""
    names = []
    if lo.unique_category == "info" and f.get("unique_used_info_window"):
        names.append(lo.unique)
    if lo.gadget_category == "info" and f.get("secondary_used_info_window"):
        names.append(lo.gadget)
    return ", ".join(names)


def _name_used(used: str, lo: Loadout | None) -> str:
    """'secondary_gadget_used(2->1)|...' -> 'Smoke Grenade, Jegeo Payload' with a loadout."""
    names = []
    for part in used.split("|"):
        if part.startswith("secondary_gadget_used"):
            names.append(lo.gadget if lo and lo.gadget else "secondary gadget")
        elif part.startswith("unique_gadget_used"):
            names.append(lo.unique if lo and lo.unique else "unique gadget")
    return ", ".join(dict.fromkeys(names)) or "utility"


def score_fights(fights: list[dict], loadouts: dict[int, Loadout] | None = None) -> None:
    """Adds 'score' and 'reasons' to each fight (no follow-up window: use plays.build_plays
    for the full play). loadouts: round -> Loadout (optional)."""
    for f in fights:
        res = score_fight(f, (loadouts or {}).get(f["round"]))
        f["score"], f["reasons"] = res["score"], res["reasons"]


def score_utility(events: list[dict], fights: list[dict], sides: dict[int, str],
                  loadouts: dict[int, Loadout] | None = None) -> list[dict]:
    """One item per checked grenade thrown on attack; -1 if it was wasted (see top).
    sides: round -> 'attack'/'defense'. Needs the loadout to know what was thrown."""
    out = []
    for e in events:
        if e["event"] != "secondary_gadget_used" or e.get("phase") != "action":
            continue
        rnd, t = e["round"], e["video_s"]
        lo = (loadouts or {}).get(rnd)
        if sides.get(rnd) != "attack" or lo is None or lo.gadget not in WASTE_CHECKED:
            continue
        clock = e.get("clock_s")
        when = f"{clock // 60}:{clock % 60:02d}" if clock is not None else "?"
        pops = [x["detail"] for x in events if x["round"] == rnd and t <= x["video_s"] <= t + PAYOFF_WINDOW
                and x["event"] == "popup" and x["detail"] not in NO_PAYOFF_POPUPS]
        fight = next((f for f in fights if f["round"] == rnd and t <= f["start_s"] <= t + UTILITY_WINDOW), None)
        late = next((f for f in fights if f["round"] == rnd and t + UTILITY_WINDOW < f["start_s"] <= t + PAYOFF_WINDOW),
                    None)
        if pops:
            pts, why = 0, f"{lo.gadget} at {when}: paid off ({', '.join(dict.fromkeys(pops))})"
        elif fight:
            pts, why = 0, f"{lo.gadget} at {when}: used before fight #{fight['fight']} (scored there)"
        elif late:
            pts, why = WEIGHTS["utility_wasted"], (f"{lo.gadget} at {when} wasted: fight #{late['fight']} came "
                                                   f"{late['start_s'] - t:.0f} s later: too early to help it "
                                                   f"(within {UTILITY_WINDOW:.0f} s counts)")
        else:
            pts, why = WEIGHTS["utility_wasted"], (f"{lo.gadget} at {when} wasted: no pop-up and no fight "
                                                   f"within {PAYOFF_WINDOW:.0f} s")
        out.append({"round": rnd, "video_s": t, "clock": clock, "item": "utility", "gadget": lo.gadget,
                    "score": pts, "reasons": why})
    return out


def score_roster(rows: list[dict], sides: dict[int, str]) -> list[dict]:
    """One item per round: how many enemy operators were identified by the end of prep,
    read from the roster in the first action-phase frame that shows all five slots."""
    out, done = [], set()
    for r in rows:
        rnd = r.get("round")
        e = r.get("enemies_stable") or ""
        if rnd in done or r.get("phase") != "action" or sides.get(rnd) not in ROSTER_SIDES:
            continue
        if r.get("clock_s") is not None and r["clock_s"] < ACTION_CLOCK - 5:
            done.add(rnd)      # footage starts mid-round: what was known after prep isn't shown
            continue
        if len(e) != 5:
            continue
        done.add(rnd)
        known, unknown = e.count("K") + e.count("D"), e.count("U")    # L: left the match
        pts = known * WEIGHTS["roster_known"] + unknown * WEIGHTS["roster_unknown"]
        out.append({"round": rnd, "video_s": r["video_s"], "clock": r.get("clock_s"), "item": "prep intel",
                    "score": pts, "reasons": f"prep intel: {known} of 5 enemy operators known, "
                                             f"{unknown} unknown at the start of the round ({e})"})
    return out


def score_site_found(events: list[dict], sides: dict[int, str]) -> list[dict]:
    """Attack: +1 when the announcer says the player's own drone located the bomb (once a
    round). From the audio (r6playbook listen); a teammate's drone finding it scores nothing."""
    out, done = [], set()
    for e in events:
        rnd = e.get("round")
        if (e["event"] == "callout" and e.get("value") == "site_found_own" and sides.get(rnd) == "attack"
                and rnd not in done):
            done.add(rnd)
            out.append({"round": rnd, "video_s": e["video_s"], "clock": e.get("clock_s"), "item": "site found",
                        "score": WEIGHTS["site_found_own"],
                        "reasons": "your drone located the bomb (announcer)"
                                   + (" in prep" if e.get("phase") == "prep" else f" at {_mmss(e.get('clock_s'))}")})
    return out


CALL_PARTS = ("operator", "location", "action", "health")


def callout_parts(e: dict) -> dict[str, str]:
    """The parts of the player's call that count (r6playbook.audio): an enemy operator, a location,
    an action, a health state. A call needs an enemy operator or a location to hang on ('she was
    running' alone says nothing usable); roaming only counts early; a call where the speaker
    talks about themselves ('I'm holding Bar') has none."""
    if e.get("self") or not (e.get("operators") or e.get("locations")):
        return {}           # about the speaker, or no enemy or place to hang the call on
    actions = [a for a in (e.get("actions") or "").split("|") if a]
    early = e.get("phase") == "prep" or (isinstance(e.get("clock_s"), (int, float)) and e["clock_s"] >= ROAM_EARLY)
    if not early:
        actions = [a for a in actions if not a.startswith("roam")]
    parts = {"operator": e.get("operators") or "", "location": e.get("locations") or "",
             "action": "|".join(actions), "health": e.get("health") or ""}
    return {k: v.replace("|", ", ") for k, v in parts.items() if v}


def score_callouts(events: list[dict], fights: list[dict] | None = None) -> list[dict]:
    """Callouts, both sides: 1 point per part (operator, location, action, health; 4 for "Ash
    inside Hookah pushing Bar, half"). No context: what happened after the call doesn't matter.
    Scored: the player's own mic track, or the single mixed track of an edited export (whose
    voice it is can't be told there). A call that only points at a ping ("on my ping",
    "caution ping") is listed with 0: it says something's there, not who or where. (fights:
    unused, kept for callers.)"""
    out = []
    for e in events:
        if (e["event"] != "callout" or e.get("source") not in ("mic", "mix") or e.get("kind") != "call"
                or str(e.get("live", True)) == "False"):
            continue        # a teammate's (scored as intel before your fights), or between rounds
        parts = callout_parts(e)
        said = f'"{e["text"]}"' if e.get("text") else (e.get("value", "") + (" (any voice)" if e["source"] == "mix" else ""))
        when = "in prep" if e.get("phase") == "prep" else f"at {_mmss(e.get('clock_s'))}"
        if not parts:
            if e.get("ping") and not e.get("self"):
                out.append({"round": e["round"], "video_s": e["video_s"], "clock": e.get("clock_s"),
                            "item": "callout", "score": 0,
                            "reasons": f"{said} {when}: ping only, no operator or location"})
            continue
        missing = [p for p in CALL_PARTS if p not in parts]
        out.append({"round": e["round"], "video_s": e["video_s"], "clock": e.get("clock_s"), "item": "callout",
                    "score": len(parts) * WEIGHTS["callout_part"], "parts": "|".join(parts),
                    "reasons": f"{said} {when}: " + ", ".join(f"{k} {v}" for k, v in parts.items())
                               + (f" (missing {', '.join(missing)})" if missing else " (all four parts)")})
    return out


def score_defense(rows: list[dict], events: list[dict], sides: dict[int, str],
                  loadouts: dict[int, Loadout] | None = None) -> list[dict]:
    """Defense items (see top): attackers identified, gadgets placed in setup time, unique
    gadget uses, and secondary gadgets left unused at the end of the round or at death."""
    out, seen = [], set()
    for e in events:
        rnd = e.get("round")
        if sides.get(rnd) != "defense":
            continue
        lo = (loadouts or {}).get(rnd)
        clock = e.get("clock_s")
        if (e["event"] == "enemy_known" and e.get("phase") == "action" and clock is not None
                and (rnd, e["detail"]) not in seen):
            # clock shown = round live (not the end-of-round/death screens, which reveal everyone)
            seen.add((rnd, e["detail"]))
            out.append({"round": rnd, "video_s": e["video_s"], "clock": clock, "item": "intel",
                        "score": WEIGHTS["defense_identified"],
                        "reasons": f"attacker identified ({e['detail']}) at {_mmss(clock)}"})
        elif e["event"] == "secondary_gadget_used" and _setup_time(e):
            what = lo.gadget if lo and lo.gadget else "secondary gadget"
            when = "in prep" if e.get("phase") == "prep" else f"at {_mmss(clock)} (setup buffer)"
            out.append({"round": rnd, "video_s": e["video_s"], "clock": clock, "item": "setup",
                        "gadget": what, "score": WEIGHTS["defense_setup"],
                        "reasons": f"{what} placed {when} ({e['detail']} left)"})
        elif e["event"] == "unique_gadget_used":
            what = lo.unique if lo and lo.unique else "unique gadget"
            out.append({"round": rnd, "video_s": e["video_s"], "clock": clock, "item": "unique",
                        "gadget": what, "score": WEIGHTS["defense_unique"],
                        "reasons": f"{what} used " + (f"at {_mmss(clock)}" if e.get("phase") == "action"
                                                      else "in prep") + f" ({e['detail']} left)"})
    out += _unused_secondaries(rows, events, sides, loadouts)
    return sorted(out, key=lambda u: u["video_s"])


def _setup_time(e: dict) -> bool:
    """Prep, or the first SETUP_BUFFER s of the action phase."""
    return e.get("phase") == "prep" or (e.get("phase") == "action" and e.get("clock_s") is not None
                                        and e["clock_s"] >= ACTION_CLOCK - SETUP_BUFFER)


def _unused_secondaries(rows, events, sides, loadouts) -> list[dict]:
    """Penalty for secondary gadgets still in hand when the round ended or the player died.
    Uses the last readable counter before that moment; no reading = no judgement."""
    out = []
    for rnd in sorted({r.get("round") for r in rows if sides.get(r.get("round")) == "defense"}):
        death = next((e for e in events if e["round"] == rnd and e["event"] == "death"), None)
        last = None
        for r in rows:
            if r.get("round") != rnd or (death and r["video_s"] > death["video_s"]):
                continue
            if r.get("secondary_stable") is not None and r.get("phase") == "action":
                last = r
        if last is None or not last["secondary_stable"]:
            continue
        n = last["secondary_stable"]
        lo = (loadouts or {}).get(rnd)
        what = lo.gadget if lo and lo.gadget else "secondary gadget"
        per = WEIGHTS["defense_unused_death"] if death else WEIGHTS["defense_unused_end"]
        t = death or last
        out.append({"round": rnd, "video_s": t["video_s"], "clock": t.get("clock_s"), "item": "unused",
                    "gadget": what, "score": n * per,
                    "reasons": f"{n} {what}(s) never used: " + ("died with them" if death else "round ended")})
    return out


# ---- per-operator gadget rules (data/operator_rules.json, a draft) ------------------------------

def operator_rules() -> dict:
    import json
    from pathlib import Path
    return json.loads((Path(__file__).parent / "data" / "operator_rules.json").read_text(encoding="utf-8"))


def operator_rule(lo: Loadout | None, rules: dict | None = None) -> dict | None:
    """The rule for a loadout's operator, or None (no rule, or a gadget the HUD doesn't count)."""
    if lo is None:
        return None
    rules = rules or operator_rules()
    if lo.operator in rules.get("uncounted", []):
        return None
    if lo.operator in rules.get("operators", {}):
        return rules["operators"][lo.operator]
    return rules.get("by_category", {}).get(f"{lo.side}:{lo.unique_category}")


def score_operator_rules(rows: list[dict], events: list[dict], sides: dict[int, str],
                         loadouts: dict[int, Loadout] | None = None) -> list[dict]:
    """One item per round where the operator's gadget rule applies (operator_rule): used by the
    time it should be, or placed in setup, and not still held at the end. Only rounds where the
    HUD showed the gadget's counter are judged."""
    rules = operator_rules()
    out = []
    for rnd, lo in sorted((loadouts or {}).items()):
        rule = operator_rule(lo, rules)
        if rule is None or sides.get(rnd) != lo.side:
            continue
        rr = [r for r in rows if r.get("round") == rnd]
        if not any(r.get("unique_stable") is not None for r in rr):
            continue                                  # counter never read: can't judge
        ev = [e for e in events if e.get("round") == rnd]
        uses = [e for e in ev if e["event"] == "unique_gadget_used"]
        death = next((e for e in ev if e["event"] == "death"), None)
        name, why = lo.unique or "unique gadget", rule.get("why", "")
        clocks = [r["clock_est"] if r.get("clock_est") is not None else r.get("clock_s") for r in rr
                  if r.get("phase") == "action"]
        clocks = [c for c in clocks if isinstance(c, (int, float))]
        low = min(clocks) if clocks else None
        end = rr[-1] if rr else None

        def item(t, clock, pts, text):
            out.append({"round": rnd, "video_s": t, "clock": clock, "item": "operator", "gadget": name,
                        "score": pts, "reasons": f"{lo.name}: {text} ({why})" if why else f"{lo.name}: {text}"})
        if rule["kind"] == "use_by":
            by = rule["clock"]
            first = next((e for e in uses if e.get("phase") == "prep" or (e.get("clock_s") or 0) >= by), None)
            if first is not None:
                item(first["video_s"], first.get("clock_s"), rule["used"], f"{name} used by {_mmss(by)}")
            elif uses:
                item(uses[0]["video_s"], uses[0].get("clock_s"), 0, f"{name} used late ({_mmss(uses[0].get('clock_s'))})")
            elif death is not None and (death.get("clock_s") is None or death["clock_s"] > by):
                continue                              # died before it was due: no judgement
            elif low is not None and low <= by:
                at = next((r for r in rr if r.get("phase") == "action" and isinstance(r.get("clock_est"), (int, float))
                           and r["clock_est"] <= by), end)
                item(at["video_s"], by, rule["unused"], f"{name} not used by {_mmss(by)}")
        elif rule["kind"] == "setup":
            setup = [e for e in uses if _setup_time(e)]
            if setup and rule.get("placed"):
                item(setup[0]["video_s"], setup[0].get("clock_s"), rule["placed"],
                     f"{name} placed in setup time ({len(setup)})")
            elif not setup and rule.get("none") and not (death and _setup_time(death)):
                t = next((r for r in rr if r.get("phase") == "action"), end)
                item(t["video_s"], ACTION_CLOCK - SETUP_BUFFER, rule["none"], f"no {name} placed in setup time")
            if rule.get("leftover") and death is None and end is not None:
                # counters only go down: the lowest reading is the one to trust (a flicker reads high)
                left = [r["unique_stable"] for r in rr if r.get("phase") == "action" and r.get("unique_stable") is not None]
                if left and min(left):
                    item(end["video_s"], None, rule["leftover"], f"{min(left)} {name} still unused at the round's end")
    return out


def _mmss(clock) -> str:
    return f"{clock // 60}:{clock % 60:02d}" if clock is not None else "?"


HOLD_FREE = 30.0        # s of holding one spot before it starts to cost
HOLD_STEP = 5.0         # then -1 per this many seconds
LEAVE_WINDOW, LEAVE_SHARE = 2.0, 0.6   # moving this share of the last 2 s = left the spot
UNSEEN_RESET = 3.0      # s of unreadable motion (smoke, dark) ends a hold: no penalty for time we can't see
HOLD_RESETS = {"shots", "damage", "death", "secondary_gadget_used", "unique_gadget_used", "drone_thrown"}
WEIGHTS["stale_hold"] = -1


def score_holds(rows: list[dict], events: list[dict]) -> list[dict]:
    """Penalty for holding one spot or angle too long without anything happening.

    A hold is a run of action-phase samples where the player isn't moving (still or turning;
    a single "moving" sample from an aim adjustment or a misread doesn't count, only moving
    for most of the last 2 s does). It ends with: moving, a kill, shots, damage, a gadget or drone used,
    going on a drone/camera, the defuser being planted (guarding it is a good reason to hold),
    death, the round ending, or more than UNSEEN_RESET s of unreadable motion. Past HOLD_FREE s
    it costs -1 per HOLD_STEP s. Needs the 'motion' column (r6playbook.motion.fill_motion)."""
    resets = sorted(e["video_s"] for e in events
                    if e["event"] in HOLD_RESETS or (e["event"] == "popup" and e["detail"] == "Kill"))
    out = []
    by_round: dict = {}
    for r in rows:
        if r.get("phase") == "action" and r.get("motion"):
            by_round.setdefault(r.get("round"), []).append(r)
    for rnd, rr in by_round.items():
        raw = [r["motion"] for r in rr]
        # leaving the spot = moving for most of the last LEAVE_WINDOW s; single "moving"
        # samples (an aim adjustment, a shuffle, a misread) don't end a hold
        states = []
        for i, r in enumerate(rr):
            w = [x for r2, x in zip(rr[:i + 1], raw[:i + 1])
                 if r["video_s"] - r2["video_s"] < LEAVE_WINDOW and x not in ("unclear", "drone")]
            if raw[i] in ("unclear", "drone"):
                states.append(raw[i])
            elif w and sum(x == "moving" for x in w) / len(w) >= LEAVE_SHARE and len(w) >= 3:
                states.append("moving")
            else:
                states.append("holding")
        start = last = None
        unseen_since = None
        ri = 0

        def close():
            if start is None:
                return
            dur = last["video_s"] - start["video_s"]
            ticks = int((dur - HOLD_FREE) // HOLD_STEP)
            if ticks > 0:
                room = start.get("room_stable") or last.get("room_stable") or "one spot"
                out.append({"round": rnd, "video_s": start["video_s"], "clock": start.get("clock_s"),
                            "item": "stale hold", "score": ticks * WEIGHTS["stale_hold"],
                            "reasons": f"held {room} for {dur:.0f} s from {_mmss(start.get('clock_s'))} "
                                       f"with no movement, kill, shots or utility"})

        for r, st in zip(rr, states):
            t = r["video_s"]
            hit = False
            while ri < len(resets) and resets[ri] <= t:
                hit = hit or (start is not None and resets[ri] >= start["video_s"])
                ri += 1
            planted = r.get("clock_s") is None
            if st == "unclear":
                unseen_since = unseen_since if unseen_since is not None else t
                if t - unseen_since <= UNSEEN_RESET and not planted:
                    continue
            else:
                unseen_since = None
            if st in ("moving", "drone", "unclear") or hit or planted or r.get("drone_view"):
                close()
                start = last = None
                continue
            if start is None:
                start = r
            last = r
        close()
    return out


def round_totals(fights: list[dict], rounds: list[tuple], extras: list[dict] | None = None) -> list[dict]:
    """Point total per round: its scored fights plus other scored items (prep intel, utility).
    rounds: [(round, side), ...].
    A round with nothing scored has total None, not 0: no evidence either way."""
    out = []
    for rnd, side in rounds:
        scored = [f["score"] for f in fights if f["round"] == rnd and f.get("score") is not None]
        scored += [u["score"] for u in (extras or []) if u["round"] == rnd]
        out.append({"round": rnd, "side": side, "fights": sum(f["round"] == rnd for f in fights),
                    "scored": len(scored), "total": sum(scored) if scored else None})
    return out


# ---- detected by an enemy ability (docs/plan_detection_scoring.md) ------------------------------
# The status slots and alert line (r6playbook.status, events.status_events) show when an enemy's
# ability found the player; these rules score what the player did about it.
WEIGHTS.update({"lion_moved_unforced": -2, "snake_killed": 2, "snake_still_died": -2,
                "dokkaebi_survived": 1, "dokkaebi_followup_win": 1, "dokkaebi_blew_low": -1,
                "dokkaebi_died_unhealed": -2, "mute_jammer_death": -1, "spotted_still_died": -1,
                "grim_killed_on_site": 1, "grim_marked_off_site": -1, "grim_fight_off_site": -2,
                "jackal_still_died": -2, "jackal_moved_died": -1})
LION_PING_PAD = (0.5, 1.0)   # s before / after Lion's icon a "PINGED" alert still belongs to it
LION_FORCED_S = 0.5          # damage up to this long after the ping still forced the move
SNAKE_WINDOW = 10.0          # s after Snake's radar to react
DOKK_BLOW = (-1.0, 2.0)      # damage this close to the end of Dokkaebi's call: the phone blew
DOKK_MIN_HP = 60             # the explosion does 40 plus a burn: below this it isn't worth it
DOKK_SURVIVE = 3.0           # alive this long after the explosion = survived it
DOKK_FOLLOWUP = 30.0         # a fight won or the round won this soon after: +1 more
SPOT_ACT, SPOT_DIED = 5.0, 15.0   # spotted by scan: shoot and move within 5 s; died within 15 s
JAMMED = ("deimos", "dokkaebi", "snake")   # detections Mute's jammers cancel
STATUS_OP = {"snake": "solid-snake", "kona": "thunderbird"}   # status icon name -> operator key
JACKAL_AFTER = 5.0           # a death this soon after Jackal's tracking ended still came from it (the last ping)
GRIM_ROOM_S = 5.0            # the room read up to this long before the bees landed
GRIM_AFTER = 1.0             # a fight or kill this soon after the mark ended still happened while marked
STATUS_NAME = {"lion": "Lion", "snake": "Snake", "dokkaebi": "Dokkaebi", "deimos": "Deimos"}


def _moved(rows: list[dict], a: float, b: float) -> bool:
    """Two 'moving' motion readings in a row between a and b (one can be a misread)."""
    prev = False
    for r in rows:
        if a <= r["video_s"] <= b and r.get("motion"):
            m = r["motion"] == "moving"
            if m and prev:
                return True
            prev = m
    return False


def _enemies_died(rows: list[dict], a: float, b: float) -> list[str]:
    """Operators whose enemy roster slot turned dead (D) between a and b ('' when unknown)."""
    before, out = None, []
    for r in rows:
        st = r.get("enemies") or ""
        if len(st) != 5:
            continue
        if r["video_s"] < a:
            before = st
            continue
        if r["video_s"] > b:
            break
        if before is not None:
            ops = (r.get("enemy_ops") or "").split(",")
            for i in range(5):
                if before[i] != "D" and st[i] == "D" and i not in [x[0] for x in out]:
                    out.append((i, ops[i] if i < len(ops) else ""))
        before = st
    return [op for _, op in out]


def _revealed(rows: list[dict], op: str, before: float) -> bool:
    return any(op in (r.get("enemy_ops") or "").split(",") for r in rows if r["video_s"] < before)


def _room_at(rows: list[dict], t: float) -> str:
    """The room the player was in at t (the last one read in the GRIM_ROOM_S before it)."""
    room = ""
    for r in rows:
        if t - GRIM_ROOM_S <= r["video_s"] <= t + 0.5 and r.get("room_stable"):
            room = r["room_stable"]
    return room


def score_detections(rows: list[dict], events: list[dict], fights: list[dict], sides: dict[int, str],
                     lineups: dict | None = None, won: dict | None = None, sites: dict | None = None) -> list[dict]:
    """One item ('detected') per time an enemy ability found the player, scored on the response:
    Lion (moving into his live scan unforced), Snake (punish the radar cue), Dokkaebi (the phone:
    hang up, or let it blow at enough health), Mute's jammers (dying to a jammable operator whose
    ability hit you, with Mute on your team), spotted by a drone or camera (shoot it and move).
    Deimos's mark is shown, not scored yet. lineups: round -> own team's operators; won: round ->
    the round's result (the match record); sites: round -> the bomb site's rooms (defense).
    Jackal's Eyenox: staying still while tracked and dying costs 2, moving and still dying 1.
    Grim's bees: on site, being marked is fine and killing Grim while marked earns a point; off site,
    being marked outside a fight costs a point and starting a fight while marked costs two."""
    out = []
    lineups, won, sites = lineups or {}, won or {}, sites or {}
    by_round: dict = {}
    for e in events:
        by_round.setdefault(e.get("round"), []).append(e)
    rows_by: dict = {}
    for r in rows:
        rows_by.setdefault(r.get("round"), []).append(r)

    def item(rnd, e, name, pts, text):
        out.append({"round": rnd, "video_s": e["video_s"], "clock": e.get("clock_s"), "item": "detected",
                    "gadget": name, "score": pts, "reasons": text})

    for rnd, ev in sorted(by_round.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)):
        if not rnd:
            continue
        rr = rows_by.get(rnd, [])
        end_t = rr[-1]["video_s"] if rr else None
        death = next((e for e in ev if e["event"] == "death"), None)
        death_t = death["video_s"] if death else None
        damage = [e for e in ev if e["event"] == "damage"]
        team = {o for o in (lineups.get(rnd) or []) if o}
        segs = []
        for e in ev:
            if e["event"] == "debuff":
                end = next((x for x in ev if x["event"] == "debuff_end" and x["detail"] == e["detail"]
                            and x["video_s"] >= e["video_s"]), None)
                segs.append((e, end["video_s"] if end else e["video_s"]))
        for e, end in segs:
            name, s = e["detail"], e["video_s"]
            if name == "lion":
                ping = next((x for x in ev if x["event"] == "lion_pinged"
                             and s - LION_PING_PAD[0] <= x["video_s"] <= end + LION_PING_PAD[1]), None)
                if ping is None:
                    item(rnd, e, "lion", 0, "held still through Lion's scan")
                elif any(s - 1.0 <= d["video_s"] <= ping["video_s"] + LION_FORCED_S for d in damage):
                    item(rnd, ping, "lion", 0, "forced to move by damage during Lion's scan")
                else:
                    item(rnd, ping, "lion", WEIGHTS["lion_moved_unforced"],
                         "moved during Lion's scan without being forced: you were detected")
            elif name == "snake":
                w1 = s + SNAKE_WINDOW
                kills = [x for x in ev if x["event"] == "popup" and x["detail"] == "Kill" and s <= x["video_s"] <= w1]
                reacted = _moved(rr, s, w1) or any(x["event"] == "shots" and s <= x["video_s"] <= w1 for x in ev)
                victims = _enemies_died(rr, s, w1 + 1.0) if kills else []
                if kills and "solid-snake" in victims:
                    item(rnd, e, "snake", WEIGHTS["snake_killed"], "played off Snake's radar cue and killed him")
                elif kills:
                    item(rnd, e, "snake", 0, "kill after Snake's radar cue, but not on Snake" if all(victims)
                         and victims else "kill after Snake's radar cue; the victim couldn't be confirmed")
                elif death_t is not None and s <= death_t <= w1 and not reacted:
                    item(rnd, e, "snake", WEIGHTS["snake_still_died"], "stood still after Snake's radar cue and died")
                elif death_t is not None and s <= death_t <= w1:
                    item(rnd, e, "snake", 0, "reacted to Snake's radar cue, but died")
                else:
                    item(rnd, e, "snake", 0, "survived Snake's radar cue")
            elif name == "dokkaebi":
                blow = next((d for d in damage if end + DOKK_BLOW[0] <= d["video_s"] <= end + DOKK_BLOW[1]), None)
                if blow is None:
                    item(rnd, e, "dokkaebi", 0, "hung up Dokkaebi's call")
                    continue
                hp = [r["health_stable"] for r in rr if s - 3.0 <= r["video_s"] <= s and r.get("health_stable") is not None]
                hp_before = max(hp) if hp else None
                bt = blow["video_s"]
                healers = [x for x in ("doc", "thunderbird") if x in team]
                ctx = f" ({' and '.join(h.title() for h in healers)} on your team)" if healers else ""
                at = f" at {hp_before} HP" if hp_before is not None else ""
                after = [r["health_stable"] for r in rr if r["video_s"] > bt and r.get("health_stable") is not None
                         and (death_t is None or r["video_s"] < death_t)]
                healed = any(b > a for a, b in zip(after, after[1:]))
                if death_t is not None and death_t >= bt and not healed:
                    item(rnd, blow, "dokkaebi", WEIGHTS["dokkaebi_died_unhealed"],
                         f"let Dokkaebi's phone blow{at} and died without regaining HP{ctx}")
                elif hp_before is not None and hp_before < DOKK_MIN_HP:
                    item(rnd, blow, "dokkaebi", WEIGHTS["dokkaebi_blew_low"],
                         f"let Dokkaebi's phone blow{at}: below {DOKK_MIN_HP} HP it isn't worth the risk")
                elif death_t is not None and death_t - bt <= DOKK_SURVIVE:
                    item(rnd, blow, "dokkaebi", 0, f"let Dokkaebi's phone blow{at}, but didn't survive it")
                else:
                    pts, why = WEIGHTS["dokkaebi_survived"], f"let Dokkaebi's phone blow{at} and survived: no more calls{ctx}"
                    fw = any(f["round"] == rnd and f.get("outcome") == "won" and bt <= f["start_s"] <= bt + DOKK_FOLLOWUP
                             for f in fights)
                    rw = won.get(rnd) and end_t is not None and end_t - bt <= DOKK_FOLLOWUP
                    if fw or rw:
                        pts += WEIGHTS["dokkaebi_followup_win"]
                        why += "; then won " + ("a fight" if fw else "the round") + f" within {DOKK_FOLLOWUP:.0f} s"
                    item(rnd, blow, "dokkaebi", pts, why)
            elif name == "deimos":
                item(rnd, e, "deimos", 0, "marked by Deimos (not scored yet)")
            elif name == "grim":
                w1 = end + GRIM_AFTER
                room, site = _room_at(rr, s), [x.lower() for x in sites.get(rnd) or () if x]
                # fights going on while marked: already under way, or started during it
                started = [f for f in fights if f["round"] == rnd and f["start_s"] <= w1
                           and (f.get("end_s") if f.get("end_s") is not None else f["start_s"]) >= s]
                if not room or not site:
                    item(rnd, e, "grim", 0, "marked by Grim's bees (where you were vs the site wasn't read)")
                elif room.lower() in site:
                    kills = [x for x in ev if x["event"] == "popup" and x["detail"] == "Kill" and s <= x["video_s"] <= w1]
                    if kills and "grim" in _enemies_died(rr, s, w1 + 1.0):
                        item(rnd, e, "grim", WEIGHTS["grim_killed_on_site"],
                             f"killed Grim while marked by his bees, holding the site ({room})")
                    else:
                        item(rnd, e, "grim", 0, f"marked by Grim's bees on site ({room}): no cost while anchoring")
                elif any(f.get("initiated") == "player" and f["start_s"] >= s for f in started):
                    item(rnd, e, "grim", WEIGHTS["grim_fight_off_site"],
                         f"started a fight while marked by Grim's bees, off site ({room}): your position was given away")
                elif started:
                    item(rnd, e, "grim", 0, f"marked by Grim's bees off site ({room}), and they came to you")
                else:
                    item(rnd, e, "grim", WEIGHTS["grim_marked_off_site"],
                         f"marked by Grim's bees off site ({room}) outside a fight: stay out of the bees when roaming")
            elif name == "jackal":
                # like Lion's scan: his pings show where you are, so keep moving while tracked
                mv = _moved(rr, s, end)
                died = death_t is not None and s <= death_t <= end + JACKAL_AFTER
                if died and not mv:
                    item(rnd, e, "jackal", WEIGHTS["jackal_still_died"], "stayed still while Jackal tracked you, and died")
                elif died:
                    item(rnd, e, "jackal", WEIGHTS["jackal_moved_died"], "moved while Jackal tracked you, but died")
                elif mv:
                    item(rnd, e, "jackal", 0, "moved while Jackal tracked you, and survived")
                else:
                    item(rnd, e, "jackal", 0, "tracked by Jackal, and survived")
        # Mute's jammers cancel these detections: dying to one of them after their ability hit you,
        # with Mute on your team and that operator already seen on the enemy roster
        killer = next((x for x in ev if x["event"] == "killer" and death_t is not None
                       and death_t <= x["video_s"] <= death_t + 5.0), None)
        if killer and sides.get(rnd) == "defense" and "mute" in team:
            name = next((n for n in JAMMED if STATUS_OP.get(n, n) == killer["detail"]), None)
            if name and any(e["detail"] == name and e["video_s"] <= death_t for e, _ in segs) \
                    and _revealed(rr, killer["detail"], death_t):
                item(rnd, death, name, WEIGHTS["mute_jammer_death"],
                     f"died to {STATUS_NAME[name]} after their ability found you, with Mute on your team: "
                     f"play around the jammers")
        for a in (x for x in ev if x["event"] == "spotted_by_scan"):
            t = a["video_s"]
            shot = any(x["event"] == "shots" and t <= x["video_s"] <= t + SPOT_ACT for x in ev)
            moved = _moved(rr, t, t + SPOT_ACT)
            died = death_t is not None and t <= death_t <= t + SPOT_DIED
            if shot and moved:
                item(rnd, a, "scan", 0, "spotted by scan: shot the drone and moved")
            elif died:
                miss = "didn't shoot the drone or move" if not (shot or moved) else \
                    "shot the drone but stayed put" if shot else "moved but left the drone alive"
                item(rnd, a, "scan", WEIGHTS["spotted_still_died"], f"spotted by scan, {miss}, and died")
            else:
                item(rnd, a, "scan", 0, "spotted by scan")
    return out
