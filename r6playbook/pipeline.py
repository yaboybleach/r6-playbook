"""Frames in, a scored match out, in memory: the one analysis both `r6playbook analyze` (which then
writes the CSVs and the report) and `r6playbook live` (which runs it again every few seconds while
the match goes on) use."""
from __future__ import annotations

from .audio import callout_events
from .callouts import resolve_rows, round_sites
from .events import build
from .fights import find_fights
from .lineup import auto_loadouts, footage_sides, round_enemies
from .plays import build_plays
from .score import (round_totals, score_callouts, score_defense, score_holds, score_operator_rules, score_roster,
                    score_detections, score_site_found,
                    score_utility)


def compute_match(rows: list[dict], map_name=None, side=None, loadouts=None, callouts=None, log=print,
                  replay=None) -> dict:
    """rows: frame readings (FrameReader). Returns map_name, rows, events, fights, plays,
    items (scored things that aren't fights, in time order), rounds [(n, side)], totals,
    loadouts, lineups. `rows` is changed in place (rooms, rounds, phases). replay: the match's
    round intel (r6playbook.dissect): the scan's kills and deaths are corrected by it before fights."""
    map_name = resolve_rows(rows, map_name)
    rows, events = build(rows, side)
    if side is None:   # the operator played settles the side where the HUD guess disagrees
        fix = {rnd: s for rnd, s in footage_sides(rows).items()
               if s != next((r["side"] for r in rows if r["round"] == rnd), None)}
        if fix:
            log("side from the operator played: " + ", ".join(f"R{k} {v}" for k, v in sorted(fix.items())))
            rows, events = build(rows, side, fix)
    if side is None and replay and replay.get("rounds"):
        # a side the HUD couldn't tell, from the match record (its round role: Siege's replay file or
        # game events). Only gaps are filled; a side the scan read stays.
        roles = {str(x.get("round")): {"attacker": "attack", "attack": "attack", "defender": "defense",
                                       "defense": "defense"}.get((x.get("role") or "").lower())
                 for x in replay["rounds"]}
        seen = {}
        for r in rows:
            if r.get("round"):
                seen.setdefault(str(r["round"]), r.get("side"))
        gaps = {int(k) if k.isdigit() else k: roles[k] for k, s in seen.items() if not s and roles.get(k)}
        if gaps:
            log("side from the match record: " + ", ".join(f"R{k} {v}" for k, v in sorted(gaps.items())))
            rows, events = build(rows, side, {**{r: s for r, s in footage_sides(rows).items()}, **gaps})
    if callouts:
        heard = callout_events(callouts, rows)
        events = sorted(events + heard, key=lambda e: e["video_s"])
        log(f"{len(heard)} callouts heard ({sum(e['source'] == 'mic' for e in heard)} yours, "
            f"{sum(e['source'] == 'team' for e in heard)} team, {sum(e['source'] == 'game' for e in heard)} announcer)")
    fixes = []
    if replay and replay.get("rounds"):
        from .dissect import correct_events
        events, fixes = correct_events(events, rows, replay["rounds"], log)
    auto, lineups = auto_loadouts(rows)
    loadouts = {**auto, **(loadouts or {})}      # --operator / --loadouts override the footage
    for rnd in sorted(set(lineups) | set(loadouts)):
        lo = loadouts.get(rnd)
        src = "given" if lo and lo is not auto.get(rnd) else "footage"
        team = ", ".join(s or "?" for s in lineups.get(rnd, [])) or "not seen"
        log(f"R{rnd} loadout: " + (f"{lo.name} ({lo.gadget or 'gadget ?'}, {src})" if lo else "unknown")
            + f"; team: {team}")
    fights = find_fights(rows, events)
    sites = round_sites(rows, map_name)
    for f in fights:
        f["site"] = "|".join(sites.get(f["round"], ())) if f.get("side") == "defense" else ""
    for rnd, site in sorted(sites.items()):
        log(f"R{rnd} objective: {' / '.join(site)}")
    plays = build_plays(rows, events, fights, loadouts)     # also scores each fight
    rounds = sorted({(r["round"], r["side"]) for r in rows if r["round"]})
    utility = score_utility(events, fights, dict(rounds), loadouts)
    intel = (score_roster(rows, dict(rounds)) + score_defense(rows, events, dict(rounds), loadouts)
             + score_holds(rows, events) + score_site_found(events, dict(rounds))
             + score_callouts(events, fights) + score_operator_rules(rows, events, dict(rounds), loadouts))
    won = {x.get("round"): x.get("won") for x in (replay or {}).get("rounds") or [] if x.get("round") is not None}
    won = {int(k) if isinstance(k, str) and k.isdigit() else k: v for k, v in won.items()}
    intel += score_detections(rows, events, fights, dict(rounds), lineups, won, sites)
    items = sorted(intel + utility, key=lambda u: u["video_s"])
    totals = round_totals(fights, rounds, items)
    enemies = round_enemies(rows)
    for rnd, ops in sorted(enemies.items()):
        log(f"R{rnd} enemies: " + ", ".join(o or "?" for o in ops))
    return {"map_name": map_name, "rows": rows, "events": events, "fights": fights, "plays": plays, "enemies": enemies,
            "items": items, "rounds": rounds, "totals": totals, "loadouts": loadouts, "lineups": lineups,
            "sites": sites, "replay_fixes": fixes}
