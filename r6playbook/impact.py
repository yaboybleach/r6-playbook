"""Impact rating: how much a player helped their team in a match, 1.00 = an average player.

Modelled on SiegeGG's pro rating (siege.gg, "Player Rating Rebalance", 2026), which isn't published
as a formula. Its weights were recovered from the article's own example (one pro match, ten
players, the old and new ratings side by side): the old formula reproduces the first table, and
the new ratings fit within about 0.01 as

    0.08 + 0.46 KPR + 0.49 KOST + 0.61 SRV + 0.13 (opening kills - deaths)/r
         + 0.16 (sum over rounds of n^2 - n kills)/r + 0.48 (plants + defuses)/r

SiegeGG's trade differential and clutches aren't in those tables; they get small weights here.
Instead of pro averages, each stat is measured against the average of the players in your own
matches (BASELINE), so a typical player in your lobbies is 1.00:

    rating = 1.00 + rounds / (rounds + SHRINK_ROUNDS) * sum(weight * (stat - average))

The pro weights come from 12-round maps; ranked matches here are often 4-6 rounds, where one
round swings a per-round stat a lot. So a match's difference from average is scaled by
rounds / (rounds + SHRINK_ROUNDS): a 6-round match counts half, and over many matches (their rounds
added up) it hardly matters. With 6, ratings spread like the pros' (most between 0.65 and 1.40).

The stats come from the game's match replay (r6playbook.replays: the kill feed of every round).
Enemies are only named by their operator there, so only your team's players are rated.
"""
from __future__ import annotations

from collections import defaultdict

TRADE_S = 10.0            # a death avenged this soon counts as traded
SHRINK_ROUNDS = 6         # short matches are pulled toward 1.00 (see above)
WEIGHTS = {               # rating points per unit of each stat (per round, or a share of rounds)
    "kpr": 0.46, "kost": 0.49, "srv": 0.61, "opening": 0.13, "multi": 0.16, "obj": 0.48,
    "trade": 0.10, "clutch": 0.10,
}
PRO_CONST = 0.08          # the recovered pro formula's constant (pro_rating)
STATS = list(WEIGHTS)
LABELS = {"kpr": "Kills per round", "kost": "KOST", "srv": "Survival", "opening": "Opening duels",
          "multi": "Multikills", "obj": "Plants and defuses", "trade": "Trades", "clutch": "Clutches"}


def _names(rep: dict) -> dict:
    """Kill-feed name -> (profile id, shown name, is me). 'You' is you (your own name is hidden)."""
    out = {}
    for p in rep.get("team") or []:
        key = (p.get("profile_id") or p["name"], p["name"], bool(p.get("me")))
        out[p["name"]] = key
        if p.get("me"):
            out["You"] = key
    return out


def _elapsed(t_from, t_to) -> float:
    """Seconds between two kill-feed times (the round clock counts down); unknown = never a trade."""
    if t_from is None or t_to is None:
        return float("inf")
    return t_from - t_to if t_to <= t_from else t_from + (45 - t_to)      # the plant restarted the clock


def match_lines(rep: dict) -> list[dict]:
    """Each player on your team in one match: rounds, kills, deaths and the counts behind each stat."""
    names = _names(rep)
    ops = {p["name"]: p.get("operators") or {} for p in rep.get("team") or []}
    rows = defaultdict(lambda: defaultdict(float))
    for x in (rep.get("intel") or {}).get("rounds") or []:
        rnd = str(x.get("round"))
        here = [n for n, o in ops.items() if rnd in o] or list(ops)
        players = {names[n][0]: names[n] for n in here if n in names}
        ev = [e for e in x.get("events") or [] if e.get("type") in ("kill", "death")]
        kills, died, traded, trade_kills = defaultdict(int), {}, set(), defaultdict(int)
        alive_us, alive_them = set(players), 5
        clutcher = None
        for i, e in enumerate(ev):
            by, tgt = names.get(e.get("by") or ""), names.get(e.get("target") or "")
            if e.get("target_team") == "us" and tgt:
                died[tgt[0]] = e
                alive_us.discard(tgt[0])
                # traded: the killer died to us within TRADE_S
                for f in ev[i + 1:]:
                    if _elapsed(e.get("t"), f.get("t")) > TRADE_S:
                        break
                    if f.get("type") == "kill" and f.get("target") == e.get("by") and f.get("by_team") == "us":
                        traded.add(tgt[0])
                        k = names.get(f.get("by") or "")
                        if k:
                            trade_kills[k[0]] += 1
                        break
            elif e.get("target_team") == "them":
                alive_them -= 1
                if e.get("type") == "kill" and e.get("by_team") == "us" and by:
                    kills[by[0]] += 1
            if len(alive_us) == 1 and alive_them > 0 and clutcher is None:
                clutcher = next(iter(alive_us))
        fb = x.get("first_blood") or {}
        obj = defaultdict(int)
        for k in ("plant", "defuse"):
            e = x.get(k) or {}
            p = names.get(e.get("by") or "")
            if p and e.get("by_team") == "us":
                obj[p[0]] += 1
        for pid, (pid_, name, me) in players.items():
            r = rows[pid]
            r["rounds"] += 1
            r["name"], r["me"] = name, me                       # type: ignore[assignment]
            n = kills[pid]
            r["kills"] += n
            r["deaths"] += pid in died
            r["survived"] += pid not in died
            r["kost"] += bool(n or obj[pid] or pid not in died or pid in traded)
            r["multi"] += n * n - n
            r["obj"] += obj[pid]
            r["trade_kills"] += trade_kills[pid]
            r["untraded_deaths"] += pid in died and pid not in traded
            fb_by, fb_tgt = names.get(fb.get("by") or ""), names.get(fb.get("target") or "")
            r["opening_kills"] += bool(fb_by and fb_by[0] == pid and fb.get("by_team") == "us")
            r["opening_deaths"] += bool(fb_tgt and fb_tgt[0] == pid)
            r["clutches"] += clutcher == pid and bool(x.get("won")) and pid not in died
            r["headshots"] += sum(1 for e in ev if e.get("type") == "kill" and e.get("headshot")
                                  and names.get(e.get("by") or "", (None,))[0] == pid)
    out = []
    for pid, r in rows.items():
        out.append({"profile_id": pid, **{k: (v if isinstance(v, (str, bool)) else int(v)) for k, v in r.items()}})
    return out


def stats(line: dict) -> dict:
    """The rating's stats for one line (per round, or a share of rounds)."""
    r = max(1, line["rounds"])
    return {"kpr": line["kills"] / r, "kost": line["kost"] / r, "srv": line["survived"] / r,
            "opening": (line["opening_kills"] - line["opening_deaths"]) / r, "multi": line["multi"] / r,
            "obj": line["obj"] / r, "trade": (line["trade_kills"] - line["untraded_deaths"]) / r,
            "clutch": line["clutches"] / r}


def baseline(lines: list[dict]) -> dict:
    """The average of every stat over these lines, weighted by rounds played."""
    total = sum(l["rounds"] for l in lines) or 1
    return {k: sum(stats(l)[k] * l["rounds"] for l in lines) / total for k in STATS}


def rate(line: dict, base: dict) -> dict:
    """The impact rating of one line against a baseline, and what each stat added."""
    s = stats(line)
    f = line["rounds"] / (line["rounds"] + SHRINK_ROUNDS)
    parts = {k: WEIGHTS[k] * (s[k] - base[k]) * f for k in STATS}
    return {"rating": round(1.0 + sum(parts.values()), 2), "parts": {k: round(v, 3) for k, v in parts.items()},
            "stats": {k: round(v, 3) for k, v in s.items()}}


def combine(lines: list[dict]) -> dict:
    """Several matches of one player as one line (counts added up): a rating over a period."""
    out = {"rounds": 0}
    for l in lines:
        for k, v in l.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out[k] = out.get(k, 0) + v
    if lines:
        out.update({"profile_id": lines[-1]["profile_id"], "name": lines[-1]["name"], "me": lines[-1]["me"]})
    return out


def pro_rating(line: dict) -> float:
    """The recovered pro formula as it is (pro averages built in), for comparison."""
    s = stats(line)
    return round(PRO_CONST + sum(WEIGHTS[k] * s[k] for k in STATS if k not in ("trade", "clutch")), 2)
