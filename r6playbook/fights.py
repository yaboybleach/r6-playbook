"""Group the event stream into fights and record what happened around each one.

A fight is a burst of the player's own combat signals in the action phase: shots fired
(magazine drops), damage taken, their death, their kills (Kill / Head Shot pop-ups). Signals
less than FIGHT_GAP seconds apart belong to the same fight, unless the player went on a drone
or camera in between (nobody drones mid-gunfight: shots before the drone were something else).
Shooting a camera or drone (Destroyed pop-ups) doesn't start a fight; it counts as info for
the next one, as does the player's own drone being destroyed while they watch it (an enemy
was next to it). Enemy deaths seen on the roster
are attached to a fight when they happen during it, but don't start one (a teammate may have
got the kill elsewhere).

For each fight we also record the context the scoring rules need: where it happened, whether
the player walked into it, who shot first, and what info (drone/camera time, spots) and
utility the player used shortly before. Nothing is judged here; that's the scoring step.
"""
from __future__ import annotations

from collections.abc import Collection
import re

FIGHT_GAP = 8.0       # seconds between signals that still count as the same fight
INFO_WINDOW = 15.0    # look-back for drone/camera/spot info (agreed with the team)
UTILITY_WINDOW = 5.0   # look-back for utility use: most fights are shorter than this, so utility
                       # thrown earlier (a flash that has worn off) gives the enemy time to respond
MOVE_WINDOW = 5.0     # a room change this soon before the fight = walked into it
ADVANCE_WINDOW = 3.0  # moving (not still/turning) this soon before the fight = still advancing
RELOAD_BEFORE = 8.0   # a reload this soon before a fight was topping up for it
TRADE_WINDOW = 2.0    # clean kill: no damage this long before/after; unanswered death: no shots

ANCHORS = {"shots", "damage", "death"}
KILL_POPUPS = {"Kill", "Head Shot"}
ASSIST_POPUPS = {"Assist"}
DESTROY_POPUPS = {"Drone Destroyed", "Camera Destroyed", "Gadget Destroyed"}
SPOT_EVENTS = {"enemy_known"}
UTILITY_EVENTS = {"secondary_gadget_used", "unique_gadget_used", "drone_thrown"}
SMALL_AMMO_DROP = 3
SHOT_CONTEXT = 3.0


def _drop(detail: str) -> int:
    """'weapon 1: 7->3' or '135->115' -> 4 / 20."""
    m = re.search(r"(\d+)->(\d+)", detail or "")
    return int(m.group(1)) - int(m.group(2)) if m else 0


def _is_anchor(e: dict) -> bool:
    return e["event"] in ANCHORS or (e["event"] == "popup" and e["detail"] in KILL_POPUPS)


def _near_event(evs: list[dict], shot: dict, events: Collection[str],
                details: Collection[str] = frozenset()) -> bool:
    return any(e.get("round") == shot.get("round")
               and abs(e["video_s"] - shot["video_s"]) <= SHOT_CONTEXT
               and (e["event"] in events or (e["event"] == "popup" and e.get("detail") in details))
               for e in evs)


def _ignored_shot(shot: dict, evs: list[dict], side: str | None) -> str | None:
    """Why an ammo drop is not a fight anchor, or None when it remains eligible."""
    if shot.get("phase") == "prep" and side == "defense":
        if not _near_event(evs, shot, set(), {"Drone Destroyed"}):
            return "site prep"
    elif shot.get("phase") == "action" and 0 < _drop(shot.get("detail", "")) <= SMALL_AMMO_DROP:
        if not _near_event(evs, shot, {"damage"}, KILL_POPUPS | ASSIST_POPUPS):
            return "destruction"
    return None


def _after_plant(rnd_rows: list[dict], start: float, r0: dict) -> int | None:
    """Seconds since the defuser went down, for a fight with no clock: the plant replaces the
    round clock with the defuser icon for the rest of the round, so the clock vanishes
    mid-action and doesn't come back. None when the clock is there or comes back later."""
    if r0.get("clock_s") is not None or r0.get("clock_est") is not None:
        return None
    seen = [r["video_s"] for r in rnd_rows if r.get("planted") and r["video_s"] <= start]
    if seen:                    # the defuser icon itself (scans since 2026-11-25)
        return round(start - seen[0])
    action = [r for r in rnd_rows if r.get("phase") == "action" and r.get("clock_s") is not None]
    before = [r for r in action if r["video_s"] < start]
    if not before or any(r["video_s"] > start for r in action):
        return None
    return round(start - before[-1]["video_s"])


def find_fights(rows: list[dict], events: list[dict]) -> list[dict]:
    fights: list[dict] = []
    by_round: dict = {}
    for e in events:
        if e.get("round") is not None:
            by_round.setdefault(e["round"], []).append(e)
    for rnd, evs in sorted(by_round.items()):
        died_at = min((e["video_s"] for e in evs if e["event"] == "death"), default=None)
        side = next((r.get("side") for r in rows if r.get("round") == rnd and r.get("side")), None)
        anchors = []
        for e in evs:
            if not _is_anchor(e) or (died_at is not None and e["video_s"] > died_at):
                continue
            e.pop("ignored_as", None)
            if e["event"] == "shots":
                ignored_as = _ignored_shot(e, evs, side)
                if ignored_as:
                    e["ignored_as"] = ignored_as
                    continue
            if e.get("phase") == "action":
                anchors.append(e)
            elif (e.get("phase") == "prep" and side == "defense" and e["event"] == "shots"
                  and _near_event(evs, e, set(), {"Drone Destroyed"})):
                anchors.append(e)
        drone_ts = [r["video_s"] for r in rows if r.get("round") == rnd and r.get("drone_view")]
        groups: list[list[dict]] = []
        for e in anchors:
            last = groups[-1][-1]["video_s"] if groups else None
            if (last is not None and e["video_s"] - last <= FIGHT_GAP
                    and not any(last < t < e["video_s"] for t in drone_ts)):
                groups[-1].append(e)
            else:
                groups.append([e])
        for g in groups:
            fights.append(_describe(rnd, g, evs, rows))
    for n, f in enumerate(fights, 1):
        f["fight"] = n
    after_kills(fights, rows)
    return fights


AFTER_KILL_S = 15.0      # a fight this soon after one of your kills is part of its aftermath
MOVED_SHARE = 0.4        # moving for this share of the time between = you didn't hold


def after_kills(fights: list[dict], rows: list[dict]) -> None:
    """What the player did between their last kill and this fight (the team's rule: after a
    kill, expect a re-frag; hold for it or rotate to a new angle, don't push or swing).
    Adds: after_kill_s (seconds since the last fight you got a kill in, same round, within
    AFTER_KILL_S; else None), kill_room, moved_after_kill (moving most of the time between, or
    a different room: True/False; None without motion data or rooms)."""
    for f in fights:
        f["after_kill_s"] = f["kill_room"] = f["moved_after_kill"] = None
        prev = [p for p in fights if p["round"] == f["round"] and p["end_s"] < f["start_s"]
                and p.get("kills") and f["start_s"] - p["end_s"] <= AFTER_KILL_S]
        if not prev:
            continue
        p = prev[-1]
        f["after_kill_s"] = round(f["start_s"] - p["end_s"], 1)
        f["kill_room"] = p.get("room") or ""
        between = [r.get("motion") for r in rows if r.get("round") == f["round"]
                   and p["end_s"] < r["video_s"] < f["start_s"] and r.get("motion") in ("still", "turning", "moving")]
        room_changed = bool(f.get("room") and p.get("room") and f["room"] != p["room"])
        if between:
            f["moved_after_kill"] = room_changed or between.count("moving") / len(between) >= MOVED_SHARE
        elif f.get("room") and p.get("room"):
            f["moved_after_kill"] = room_changed


def _row_at(rows, t):
    """Last row at or before time t."""
    best = None
    for r in rows:
        if r["video_s"] > t:
            break
        best = r
    return best


def _describe(rnd, group, round_events, rows) -> dict:
    start, end = group[0]["video_s"], group[-1]["video_s"]
    kinds = [e["event"] if e["event"] != "popup" else "kill" for e in group]
    shots = sum(_drop(e["detail"]) for e in group if e["event"] == "shots")
    damage = sum(_drop(e["detail"]) for e in group if e["event"] == "damage")
    kill_ts, headshots = _kills(group, round_events)
    kills = len(kill_ts)
    death = next((e for e in group if e["event"] == "death"), None)
    clean_kills, unanswered = _engagement(kill_ts, round_events, rows, rnd, death)
    # inside this fight, after its first kill: did you push on (to a death or another swing)?
    post_kill_s = post_kill_moved = post_kill_hurt = None
    if kill_ts:
        k0 = min(kill_ts)
        later = sorted([death["video_s"]] if death and death["video_s"] > k0 + 0.8 else []
                       + [k for k in kill_ts if k > k0 + 0.8])
        if later:
            post_kill_s = round(later[0] - k0, 1)
            seg = [r for r in rows if r.get("round") == rnd and k0 <= r["video_s"] <= later[0]]
            mv = [r.get("motion") for r in seg if r.get("motion") in ("still", "turning", "moving")]
            rooms_seen = {r.get("room_stable") for r in seg if r.get("room_stable") and not r.get("drone_view")}
            moved = (mv.count("moving") / len(mv) >= 0.4) if mv else None
            # a different room is movement too (a short push can be too quick to measure)
            post_kill_moved = True if len(rooms_seen) > 1 else moved
            # hurt on the way: damage or death between the first kill and what came next
            post_kill_hurt = any(e["event"] in ("damage", "death") and k0 < e["video_s"] <= later[0] + 0.5
                                 for e in round_events)
    enemy_downs = [e for e in round_events if e["event"] == "enemy_down" and start - 1 <= e["video_s"] <= end + 2]

    destroyed = [e["detail"] for e in round_events if e["event"] == "popup"
                 and e["detail"] in DESTROY_POPUPS and start - SHOT_CONTEXT <= e["video_s"] <= end + 3]
    first_t = group[0]["video_s"]
    firsts = {k for e, k in zip(group, kinds) if e["video_s"] == first_t}
    if firsts & {"shots", "kill"} and not firsts & {"damage", "death"}:
        initiated = "player"
    elif firsts & {"damage", "death"} and not firsts & {"shots", "kill"}:
        initiated = "enemy"
    else:
        initiated = "unclear"

    if death and kills:
        outcome = "traded"
    elif death:
        outcome = "died"
    elif kills or enemy_downs:
        outcome = "won"
    elif destroyed:
        outcome = "destroyed " + destroyed[0].split()[0].lower()   # shot a drone/camera/gadget
    elif damage == 0 and not death:
        outcome = "no contact"      # shots only: prefire, a wall, a reinforcement
    else:
        outcome = "survived"

    r0 = _row_at(rows, start) or {}
    # the player's own room (on-foot callouts only; on a drone the callout is the drone's room)
    rnd_rows = [r for r in rows if r.get("round") == rnd]
    room = r0.get("room_stable") if r0.get("round") == rnd else None
    room = room or ""
    before = [r for r in rnd_rows if start - MOVE_WINDOW <= r["video_s"] <= start and not r.get("drone_view")]
    rooms_before = [r.get("room_stable") for r in before if r.get("room_stable")]
    moved_in = len(set(rooms_before)) > 1
    # the room walked in from: the last other room in the MOVE_WINDOW s before
    came_from = next((x for x in reversed(rooms_before) if x != room), "") if moved_in else ""
    hp = [r.get("health_stable") for r in rnd_rows if r["video_s"] <= start and r.get("health_stable") is not None]
    motion = [r.get("motion") for r in rnd_rows if start - ADVANCE_WINDOW <= r["video_s"] < start
              and r.get("motion") in ("still", "turning", "moving")]

    info_rows = [r for r in rows if start - INFO_WINDOW <= r["video_s"] < start and r.get("drone_view")]
    drone_rooms = sorted({r.get("callout") for r in info_rows if r.get("callout")})
    last_drone = max((r["video_s"] for r in rows if r.get("drone_view") and r["video_s"] < start), default=None)
    spots = [e for e in round_events if start - INFO_WINDOW <= e["video_s"] < start
             and (e["event"] in SPOT_EVENTS or (e["event"] == "popup" and e["detail"] == "Enemy Identified"))]
    gadget_uses = [e for e in round_events if start - INFO_WINDOW <= e["video_s"] < start
                   and e["event"] in ("unique_gadget_used", "secondary_gadget_used")]
    cleared = [e["detail"] for e in round_events if start - INFO_WINDOW <= e["video_s"] < start - 1
               and e["event"] == "popup" and e["detail"] in DESTROY_POPUPS]
    lost = [e["detail"] for e in round_events if start - INFO_WINDOW <= e["video_s"] < start
            and e["event"] == "drone_lost"]
    utility = [e for e in round_events if start - UTILITY_WINDOW <= e["video_s"] <= start
               and e["event"] in UTILITY_EVENTS]
    # teammates' voice callouts of enemies (r6playbook.audio): a room or an enemy operator
    heard = [e for e in round_events if start - INFO_WINDOW <= e["video_s"] < start
             and e["event"] == "callout" and e.get("source") == "team" and e.get("enemy")]
    # the magazine going in: rounds left in weapon 1 vs the most seen this round (its size),
    # and a reload in the RELOAD_BEFORE s before
    mag = [r.get("ammo_1_stable") for r in rnd_rows if r["video_s"] <= start and r.get("ammo_1_stable") is not None]
    reloaded = any(e["event"] == "reload" and start - RELOAD_BEFORE <= e["video_s"] < start for e in round_events)

    return {
        "round": rnd, "side": r0.get("side"), "start_s": start, "end_s": end,
        "clock": r0.get("clock_s") if r0.get("clock_s") is not None else r0.get("clock_est"),
        "after_plant_s": _after_plant(rnd_rows, start, r0),
        "room": room, "moved_in": moved_in, "came_from": came_from,
        "health_before": hp[-1] if hp else None,
        # still walking in when the fight started (None: no motion read; see r6playbook.motion)
        "advancing": ("moving" in motion) if motion else None,
        "initiated": initiated, "outcome": outcome, "shots": shots, "damage_taken": damage,
        "kills": kills, "headshots": headshots, "enemy_downs": len(enemy_downs),
        "clean_kills": clean_kills, "died_unanswered": unanswered,
        "post_kill_s": post_kill_s, "post_kill_moved": post_kill_moved, "post_kill_hurt": post_kill_hurt,
        "killed_by": death["detail"].removeprefix("killed by ") if death else "",
        "destroyed": "|".join(destroyed),
        "enemies_alive": r0.get("enemies_alive"),
        "ammo_before": mag[-1] if mag else None, "mag_size": max(mag) if mag else None,
        "reloaded_before": reloaded,
        # your team still alive (you included), from your team's roster
        "team_alive": r0.get("team_alive"),
        "drone_s_before": round(_duration(info_rows, rows), 1),
        "drone_rooms_before": "|".join(drone_rooms),
        "last_drone_ago_s": round(start - last_drone, 1) if last_drone is not None else None,
        # the footage shows this round from its start (prep, or the action phase's first
        # seconds): otherwise "no drone this round" can't be known (a clip, a late start)
        "round_from_start": any(r.get("phase") == "prep" or (r.get("clock_s") or 0) >= 170 for r in rnd_rows),
        # how much of the round before the fight the footage shows
        "seen_before_s": round(start - rnd_rows[0]["video_s"], 1) if rnd_rows else None,
        "spots_before": len(spots),
        "cleared_before": len(cleared),
        "unique_used_info_window": sum(e["event"] == "unique_gadget_used" for e in gadget_uses),
        "secondary_used_info_window": sum(e["event"] == "secondary_gadget_used" for e in gadget_uses),
        "drone_lost_before": "|".join(r or "?" for r in lost),
        "team_callouts_before": "|".join(dict.fromkeys(
            x for e in heard for x in ((e.get("operators") or "").split("|") + (e.get("locations") or "").split("|")) if x)),
        "team_callout_rooms_before": "|".join(dict.fromkeys(x for e in heard for x in (e.get("rooms") or "").split("|") if x)),
        # team intel (recorded, not scored yet): a Lion scan in the 15 s before or during the fight
        # seconds relative to the fight's start: "-6.0s" = 6 s before it
        "lion_scans": "|".join(f"{e['video_s'] - start:+.1f}s" for e in round_events
                               if e["event"] == "lion_scan" and start - INFO_WINDOW <= e["video_s"] <= end),
        "utility_before": "|".join(f"{e['event']}({e['detail']})" for e in utility),
        "drones_left": r0.get("drones_stable"),
        "secondary_left": r0.get("secondary_stable"),
        "unique_left": r0.get("unique_stable"),
    }


KILL_SHOWN = 4.0      # roughly how long a Kill pop-up stays up


def _kills(group, round_events) -> tuple[list[float], int]:
    """(kill times, headshots) for a fight, from the points pop-up: one Kill event per kill
    (events.build counts stacked Kill entries). A kill's time is the roster death it matches
    (the roster updates the moment the enemy dies; the pop-up can lag), else the pop-up's.
    "Head Shot" is a bonus line under a kill: it counts as a kill only when no Kill entry was
    read for it."""
    pops = [e for e in group if e["event"] == "popup" and e["detail"] in KILL_POPUPS]
    kill_pops = [e for e in pops if e["detail"] == "Kill"]
    heads = [e for e in pops if e["detail"] == "Head Shot"]
    kill_pops += [h for h in heads
                  if not any(-1.5 <= h["video_s"] - k["video_s"] <= KILL_SHOWN for k in kill_pops)]
    downs = sorted(e["video_s"] for e in round_events if e["event"] == "enemy_down")
    used, times = set(), []
    for k in sorted(kill_pops, key=lambda e: e["video_s"]):
        t = k["video_s"]
        near = [d for d in downs if t - 1.5 <= d <= t + 1.0 and d not in used]
        if near:
            used.add(near[0])
            t = near[0]
        times.append(t)
    return times, len(heads)


def _engagement(kill_ts, round_events, rows, rnd, death) -> tuple[int, bool | None]:
    """(clean kills, died without returning fire).

    A clean kill is a Kill/Head Shot with no damage taken (and no death) within TRADE_WINDOW s
    either side. An unanswered death is one with no shots in the TRADE_WINDOW s before it;
    None when the ammo counter couldn't be read then (shots would be invisible)."""
    w = TRADE_WINDOW
    hurt = [e["video_s"] for e in round_events if e["event"] in ("damage", "death")]
    clean = sum(1 for k in kill_ts if not any(k - w <= t <= k + w for t in hurt))
    if death is None:
        return clean, False
    t = death["video_s"]
    if any(t - w <= e["video_s"] <= t for e in round_events
           if e["event"] == "shots" and not e.get("ignored_as")):
        return clean, False
    readable = [r for r in rows if r.get("round") == rnd and t - w <= r["video_s"] <= t
                and (r.get("ammo_1") is not None or r.get("ammo_2") is not None)]
    return clean, (True if readable else None)


def _duration(subset, rows) -> float:
    """Seconds covered by `subset` (rows of `rows`), each row lasting until the next sample
    (at most 1 s). Sampling is denser around fights, so a fixed sample interval would be wrong."""
    nxt = {id(a): b["video_s"] - a["video_s"] for a, b in zip(rows, rows[1:])}
    return sum(min(1.0, nxt.get(id(r), 0.5)) for r in subset)


def _sample_dt(rows) -> float:
    if len(rows) < 2:
        return 0.5
    return max(0.01, (rows[-1]["video_s"] - rows[0]["video_s"]) / (len(rows) - 1))
