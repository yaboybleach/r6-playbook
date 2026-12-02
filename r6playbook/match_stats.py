"""Match history from Siege's own match reports (r6playbook.replays): your K/D/A, headshots, opening
duels, plants and operators per match, each round of a match, your teammates' K/D, and trends
over the whole history (last 10 / last 20 / all, by map, operator and mode).

Only the game's match reports, read offline: no Tracker, no Ubisoft API.

Players are known by profile_id, never by name: with streamer mode the in-game name changes
every match. In a report's round intel the player is "You"; teammates go by their name in that
match, which the report's team list ties to their profile_id.

Totals per match come from the game's own scoreboard (intel.team_stats) when the report has
one; else they're counted from the round kill feeds. The two can differ by a death or so: the
feed misses a death now and then (a player who left, a repeat the decoder drops).
"""
from __future__ import annotations

from collections import Counter

YOU = "You"
WINDOWS = (("last 10", 10), ("last 20", 20), ("all", None))
MIN_MATCHES = 2                  # a map / operator / mode with fewer isn't listed in the trends


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 2) if b else (float(a) if a else None)


def _pct(a: int, n: int) -> float | None:
    return round(a / n, 3) if n else None


def _intel_rounds(rep: dict) -> list[dict]:
    return list(((rep.get("intel") or {}).get("rounds")) or [])


def me_of(rep: dict) -> dict | None:
    """The player's own entry in a report's team list."""
    return next((p for p in rep.get("team") or [] if p.get("me")), None)


def names_by_pid(rep: dict) -> dict:
    """{name in this match (as the round feed spells it): profile_id}; the player is "You"."""
    out = {}
    for p in rep.get("team") or []:
        if p.get("profile_id"):
            out[YOU if p.get("me") else p.get("name")] = p["profile_id"]
    return out


def _feed_counts(rounds: list[dict]) -> tuple[Counter, Counter, Counter]:
    """(kills, deaths, headshot kills) by name, from the rounds' kill feeds."""
    k, d, hs = Counter(), Counter(), Counter()
    for r in rounds:
        for e in r.get("events") or []:
            if e.get("type") == "kill" and e.get("by"):
                k[e["by"]] += 1
                hs[e["by"]] += bool(e.get("headshot"))
            if e.get("type") in ("kill", "death") and e.get("target"):
                d[e["target"]] += 1
    return k, d, hs


def _side_of(rep: dict, rnd: int, intel: dict | None) -> str | None:
    if intel and intel.get("role"):
        return intel["role"]
    x = next((r for r in rep.get("rounds") or [] if r.get("round") == rnd), None)
    return (x or {}).get("side")


def match_line(rep: dict) -> dict:
    """One match of the history: result, your K/D/A, HS %, opening duels, plants, rounds won by
    side, operators. Stats are None when the report has no round intel."""
    rounds = rep.get("rounds") or []
    sides = {"attack": [0, 0], "defense": [0, 0]}
    for r in rounds:
        s = r.get("side")
        if s in sides and r.get("won") is not None:
            sides[s][1] += 1
            sides[s][0] += bool(r["won"])
    me = me_of(rep) or {}
    ops = Counter(v for v in (me.get("operators") or {}).values() if v)
    if not ops:
        ops = Counter(r["my_operator"] for r in rounds if r.get("my_operator"))
    line = {"key": rep.get("key"), "id": rep.get("id"), "started": rep.get("started"), "map": rep.get("map"),
            "match_type": rep.get("match_type"), "season": rep.get("season"), "final": rep.get("final"), "won": rep.get("won"),
            "rounds": len(rounds), "sides": sides,
            "operators": [{"name": o, "rounds": n} for o, n in ops.most_common()],
            "profile_id": me.get("profile_id"), "intel": False,
            "kills": None, "deaths": None, "assists": None, "headshots": None, "kd": None, "hs_pct": None,
            "opening": None, "plants": None, "defuses": None, "source": None}
    ir = _intel_rounds(rep)
    if not ir:
        return line
    k, d, hs = _feed_counts(ir)
    ts = next((s for s in (rep["intel"].get("team_stats") or []) if s.get("me")), None)
    if ts and ts.get("kills") is not None and ts.get("deaths") is not None:
        kills, deaths, heads, src = ts["kills"], ts["deaths"], ts.get("headshots"), "scoreboard"
        assists = ts.get("assists")
    else:
        kills, deaths, heads, src = k[YOU], d[YOU], hs[YOU], "feed"
        assists = sum((r.get("me") or {}).get("assists") or 0 for r in ir)
    if heads is None:
        heads = hs[YOU]
    fb_won = sum((r.get("first_blood") or {}).get("by") == YOU for r in ir)
    fb_lost = sum((r.get("first_blood") or {}).get("target") == YOU for r in ir)
    line.update(intel=True, kills=kills, deaths=deaths, assists=assists, headshots=heads,
                kd=_ratio(kills, deaths), hs_pct=_pct(heads, kills), source=src,
                opening={"won": fb_won, "lost": fb_lost},
                plants=sum((r.get("plant") or {}).get("by") == YOU for r in ir),
                defuses=sum((r.get("defuse") or {}).get("by") == YOU for r in ir),
                team_plants=sum(bool(r.get("plant")) and (r["plant"].get("by_team") == "us") for r in ir))
    return line


def round_rows(rep: dict) -> list[dict]:
    """Each round of a match: side, site, result, your kills / deaths / headshots, the first
    blood, plant / defuse, your operator, and the round's kill feed."""
    intel = {r.get("round"): r for r in _intel_rounds(rep)}
    out = []
    for r in rep.get("rounds") or []:
        n = r.get("round")
        x = intel.get(n)
        me = (x or {}).get("me") or {}
        fb = (x or {}).get("first_blood")
        out.append({"round": n, "side": _side_of(rep, n, x), "site": (x or {}).get("site"),
                    "won": r.get("won") if r.get("won") is not None else (x or {}).get("won"),
                    "score_after": r.get("score_after"), "operator": r.get("my_operator"),
                    "win_condition": (x or {}).get("win_condition"),
                    "kills": me.get("kills") if x else None, "died": me.get("died") if x else None,
                    "headshots": me.get("headshots") if x else None,
                    "first_blood": fb and {"by": fb.get("by"), "by_team": fb.get("by_team"), "target": fb.get("target"),
                                           "mine": fb.get("by") == YOU, "on_me": fb.get("target") == YOU},
                    "plant": (x or {}).get("plant"), "defuse": (x or {}).get("defuse"),
                    "events": [e for e in (x or {}).get("events") or [] if e.get("type") in ("kill", "down", "death", "plant", "defuse")]})
    return out


def teammates(rep: dict, names: dict | None = None) -> list[dict]:
    """Your team in a match, by profile_id: name (yours or the squad's chosen one from `names`,
    else the name in that match), K / D / A, headshots, operators by round."""
    names = names or {}
    ir = _intel_rounds(rep)
    k, d, hs = _feed_counts(ir)
    board = {s.get("name"): s for s in ((rep.get("intel") or {}).get("team_stats") or [])}
    out = []
    for p in rep.get("team") or []:
        feed_name = YOU if p.get("me") else p.get("name")
        s = board.get(feed_name)
        if s and s.get("kills") is not None:
            kills, deaths, assists, heads, src = s["kills"], s.get("deaths"), s.get("assists"), s.get("headshots"), "scoreboard"
        elif ir:
            kills, deaths, assists, heads, src = k[feed_name], d[feed_name], None, hs[feed_name], "feed"
        else:
            kills = deaths = assists = heads = src = None
        ops = p.get("operators") or {}
        out.append({"profile_id": p.get("profile_id"), "me": bool(p.get("me")),
                    "name": names.get(p.get("profile_id")) or p.get("name") or "?", "match_name": p.get("name"),
                    "kills": kills, "deaths": deaths, "assists": assists, "headshots": heads,
                    "kd": _ratio(kills, deaths) if kills is not None and deaths is not None else None,
                    "hs_pct": _pct(heads or 0, kills) if kills else None, "source": src,
                    "operators": [ops[r] for r in sorted(ops, key=lambda x: int(x) if str(x).isdigit() else 0)],
                    "top_operators": [o for o, _ in Counter(v for v in ops.values() if v).most_common(3)]})
    out.sort(key=lambda p: (not p["me"], -(p["kills"] or 0)))
    return out


def detail(rep: dict | None, names: dict | None = None, impact_ctx: dict | None = None) -> dict | None:
    """What a match page shows from the match report: the line, the rounds and the team (with
    each player's impact rating when impact_ctx is given)."""
    if not rep:
        return None
    team = teammates(rep, names)
    if impact_ctx is not None:
        add_impact(team, rep, impact_ctx)
    return {"line": match_line(rep), "rounds": round_rows(rep), "team": team}


# ---- impact rating (r6playbook.impact) -------------------------------------------------------

def impact_context(reps: list[dict]) -> dict:
    """Every match's impact lines and the baseline they're rated against (all of them)."""
    from . import impact
    lines = {r["key"]: impact.match_lines(r) for r in reps if _intel_rounds(r)}
    lines = {k: v for k, v in lines.items() if v}
    return {"lines": lines, "base": impact.baseline([l for ls in lines.values() for l in ls])}


def _impact_row(line: dict, base: dict) -> dict:
    from . import impact
    x = impact.rate(line, base)
    r = max(1, line["rounds"])
    return {"impact": x["rating"], "impact_parts": x["parts"], "impact_stats": x["stats"],
            "opening_kills": line["opening_kills"], "opening_deaths": line["opening_deaths"],
            "clutches": line["clutches"], "objectives": line["obj"], "kost": round(line["kost"] / r, 2),
            "srv": round(line["survived"] / r, 2), "kpr": round(line["kills"] / r, 2), "rounds": line["rounds"]}


def add_impact(team: list[dict], rep: dict, ctx: dict) -> None:
    """Each player of a match's team table gets their impact rating and its parts."""
    by_id = {l["profile_id"]: l for l in ctx["lines"].get(rep.get("key"), [])}
    for p in team:
        l = by_id.get(p.get("profile_id"))
        if l:
            p.update(_impact_row(l, ctx["base"]))


def impact_trends(reps: list[dict], ctx: dict, me_id: str | None, names: dict | None = None,
                  min_matches: int = 3, known: set | None = None) -> dict:
    """Your impact over the history (reps oldest first): one point per match, windows, by map,
    and your squad's ratings: teammates you played with at least min_matches times who are on your
    team (`known`: the roster, by default the players in `names`). Other players are never followed
    across matches (Siege's custom-name privacy rules)."""
    from . import impact
    names = names or {}
    known = set(names) if known is None else set(known)
    base, mine, by_map, mates = ctx["base"], [], {}, {}
    for r in reps:
        for l in ctx["lines"].get(r.get("key"), []):
            if l["me"] or l["profile_id"] == me_id:
                mine.append((r, l))
                by_map.setdefault(r.get("map") or "Unknown map", []).append(l)
            elif l["profile_id"] in known:
                mates.setdefault(l["profile_id"], []).append((r, l))
    series = [{"key": r["key"], "started": r.get("started"), "map": r.get("map"), "won": r.get("won"),
               "mode": r.get("match_type"), "impact": impact.rate(l, base)["rating"]} for r, l in mine]

    def period(ls):
        return impact.rate(impact.combine(ls), base)["rating"] if ls else None
    ls = [l for _, l in mine]
    windows = [{"label": label, "matches": len(ls[-n:] if n else ls), "impact": period(ls[-n:] if n else ls)}
               for label, n in WINDOWS if not (n and len(ls) <= n)]
    from .replays import is_ranked
    ranked = [l for r, l in mine if is_ranked(r.get("match_type"))]
    squad = []
    for pid, xs in mates.items():
        if len(xs) < min_matches:
            continue
        lx = [l for _, l in xs]
        squad.append({"profile_id": pid, "name": names.get(pid) or xs[-1][1]["name"], "matches": len(xs),
                      "impact": period(lx), "last10": period(lx[-10:]),
                      "series": [impact.rate(l, base)["rating"] for l in lx[-20:]]})
    squad.sort(key=lambda x: -x["matches"])
    return {"series": series, "windows": windows,
            "ranked_last10": period(ranked[-10:]), "ranked_matches": len(ranked),
            "by_map": sorted([{"name": m, "matches": len(v), "impact": period(v)} for m, v in by_map.items()
                              if len(v) >= MIN_MATCHES], key=lambda x: -x["matches"]),
            "squad": squad, "base": {k: round(v, 3) for k, v in base.items()},
            "weights": dict(impact.WEIGHTS), "labels": dict(impact.LABELS)}


# ---- trends ----------------------------------------------------------------------------

def _agg(lines: list[dict]) -> dict:
    """Totals over some matches. K/D, HS % and openings only count matches with intel."""
    st = [x for x in lines if x["intel"]]
    k = sum(x["kills"] or 0 for x in st)
    d = sum(x["deaths"] or 0 for x in st)
    h = sum(x["headshots"] or 0 for x in st)
    a = sum(x["assists"] or 0 for x in st)
    ow = sum(x["opening"]["won"] for x in st)
    ol = sum(x["opening"]["lost"] for x in st)
    decided = [x for x in lines if x["won"] is not None]
    wins = sum(bool(x["won"]) for x in decided)
    rw = sum(x["sides"][s][0] for x in lines for s in x["sides"])
    rn = sum(x["sides"][s][1] for x in lines for s in x["sides"])
    return {"matches": len(lines), "with_stats": len(st), "wins": wins, "losses": len(decided) - wins,
            "win_rate": _pct(wins, len(decided)), "kills": k, "deaths": d, "assists": a, "headshots": h,
            "kd": _ratio(k, d), "hs_pct": _pct(h, k), "opening_won": ow, "opening_lost": ol,
            "opening_rate": _pct(ow, ow + ol), "rounds_won": rw, "rounds": rn, "round_rate": _pct(rw, rn),
            "plants": sum(x["plants"] or 0 for x in st)}


def _group(lines: list[dict], key) -> list[dict]:
    groups: dict = {}
    for x in lines:
        for g in key(x):
            if g:
                groups.setdefault(g, []).append(x)
    out = [{"name": g, **_agg(xs)} for g, xs in groups.items() if len(xs) >= MIN_MATCHES]
    return sorted(out, key=lambda r: (-r["matches"], r["name"]))


def _by_operator(reps: list[dict]) -> list[dict]:
    """Per operator, by the rounds you played it: rounds, round win rate, your kills and deaths
    in those rounds (from the round feeds), opening duels."""
    agg: dict = {}
    for rep in reps:
        ir = {r.get("round"): r for r in _intel_rounds(rep)}
        for r in rep.get("rounds") or []:
            op = r.get("my_operator")
            if not op:
                continue
            a = agg.setdefault(op, {"name": op, "side": r.get("side"), "rounds": 0, "won": 0, "stat_rounds": 0,
                                    "kills": 0, "deaths": 0, "headshots": 0, "opening_won": 0, "opening_lost": 0})
            a["rounds"] += 1
            a["won"] += bool(r.get("won"))
            x = ir.get(r.get("round"))
            if x:
                me = x.get("me") or {}
                a["stat_rounds"] += 1
                a["kills"] += me.get("kills") or 0
                a["deaths"] += bool(me.get("died"))
                a["headshots"] += me.get("headshots") or 0
                fb = x.get("first_blood") or {}
                a["opening_won"] += fb.get("by") == YOU
                a["opening_lost"] += fb.get("target") == YOU
    out = []
    for a in agg.values():
        if a["rounds"] < MIN_MATCHES:
            continue
        out.append({**a, "round_rate": _pct(a["won"], a["rounds"]), "kd": _ratio(a["kills"], a["deaths"]),
                    "hs_pct": _pct(a["headshots"], a["kills"]),
                    "kpr": round(a["kills"] / a["stat_rounds"], 2) if a["stat_rounds"] else None,
                    "opening_rate": _pct(a["opening_won"], a["opening_won"] + a["opening_lost"])})
    return sorted(out, key=lambda r: (-r["rounds"], r["name"]))


def trends(reps: list[dict]) -> dict:
    """Over the history (reps oldest first): windows (last 10, last 20, all), one point per match
    for the charts, and by map, operator and mode."""
    lines = [match_line(r) for r in reps]
    windows = []
    for label, n in WINDOWS:
        if n and len(lines) <= n:
            continue                      # "last 20" of 15 matches is just "all"
        windows.append({"label": label, **_agg(lines[-n:] if n else lines)})
    series = [{"key": x["key"], "started": x["started"], "map": x["map"], "won": x["won"], "kd": x["kd"],
               "hs_pct": x["hs_pct"], "kills": x["kills"], "deaths": x["deaths"], "headshots": x["headshots"],
               "opening": x["opening"]} for x in lines]
    return {"windows": windows, "series": series,
            "by_map": _group(lines, lambda x: [x["map"] or "Unknown map"]),
            "by_mode": _group(lines, lambda x: [x["match_type"]]),
            "by_operator": _by_operator(reps)}


def history(reps: list[dict], my_name: str | None = None, me_id: str | None = None,
            names: dict | None = None, impact_ctx: dict | None = None) -> dict:
    """The History view: every match (newest first), the trends and your impact rating."""
    lines = [match_line(r) for r in reps]
    ctx = impact_ctx if impact_ctx is not None else impact_context(reps)
    imp = impact_trends(reps, ctx, me_id, names)
    by_key = {x["key"]: x["impact"] for x in imp["series"]}
    for x in lines:
        x["impact"] = by_key.get(x["key"])
    return {"me": my_name or YOU, "matches": lines[::-1], "trends": trends(reps), "impact": imp,
            "missing_intel": sum(not x["intel"] for x in lines)}
