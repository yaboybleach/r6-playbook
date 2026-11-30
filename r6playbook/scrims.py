"""Scrims: matches kept apart from your ranked numbers, with the other team's name and a note.

A match is a scrim by default when the game's match report says it was anything other than
Ranked (Unranked, Quick Match, a custom game). Matches without a report (the mode isn't known)
aren't. Either way one click changes it: what you set is kept in scrims.json, by the match's
replay key (or "scan:<name>" for a recording without a report).

Scrims stay out of History & trends, Tips and the plays' records by default; the Scrims view shows
them per opponent: your record, rounds won, maps and your Impact rating.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .paths import data

STORE = data("scrims.json")
MAX_NAME, MAX_NOTE = 60, 500
NO_OPPONENT = "No opponent set"


def load(path: Path = STORE) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path: Path, d: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def default(match_type: str | None) -> bool:
    """A scrim unless the report says a Ranked queue (Ranked, Solo/Duo, Flex) or doesn't say."""
    from .replays import NEW_QUEUE, is_ranked
    if str(match_type or "").startswith(NEW_QUEUE):        # not named yet: could be a ranked queue
        return False
    return bool(match_type) and not is_ranked(match_type)


def tag(key: str | None, match_type: str | None, store: dict) -> dict:
    """{key, on, auto, opponent, note} of one match."""
    o = store.get(key or "") or {}
    return {"key": key, "on": o["scrim"] if "scrim" in o else default(match_type), "auto": "scrim" not in o,
            "opponent": o.get("opponent") or "", "note": o.get("note") or ""}


def set_tag(key: str, body: dict, path: Path = STORE) -> dict:
    """Change one match: scrim True/False (None: back to the default), opponent, note."""
    key = str(key or "").strip()
    if not key or len(key) > 200:
        raise ValueError("no match")
    d = load(path)
    o = dict(d.get(key) or {})
    if "scrim" in body:
        if body["scrim"] is None:
            o.pop("scrim", None)
        else:
            o["scrim"] = bool(body["scrim"])
    if "opponent" in body:
        o["opponent"] = " ".join(str(body["opponent"] or "").split())[:MAX_NAME]
    if "note" in body:
        o["note"] = str(body["note"] or "").strip()[:MAX_NOTE]
    o = {k: v for k, v in o.items() if v not in ("", None) and k != "updated"}
    if o:
        o["updated"] = datetime.now().isoformat(timespec="seconds")
        d[key] = o
    else:
        d.pop(key, None)
    _save(path, d)
    return o


def keys_on(reps: list[dict], store: dict) -> set[str]:
    """The replay keys of every match that counts as a scrim."""
    return {r["key"] for r in reps if tag(r.get("key"), r.get("match_type"), store)["on"]}


def opponents(reps: list[dict], store: dict, my_impact: dict | None = None) -> list[dict]:
    """Scrims per opponent (reps oldest first): matches, won-lost, rounds won, maps, your Impact
    (my_impact: {replay key: rating}) and each match."""
    groups: dict = {}
    for r in reps:
        t = tag(r.get("key"), r.get("match_type"), store)
        if not t["on"]:
            continue
        g = groups.setdefault(t["opponent"] or NO_OPPONENT, {"opponent": t["opponent"] or NO_OPPONENT,
                                                              "named": bool(t["opponent"]), "matches": []})
        rounds = r.get("rounds") or []
        g["matches"].append({"key": r["key"], "started": r.get("started"), "map": r.get("map"),
                             "mode": r.get("match_type"), "won": r.get("won"), "final": r.get("final"),
                             "rounds_won": sum(bool(x.get("won")) for x in rounds), "rounds": len(rounds),
                             "impact": (my_impact or {}).get(r["key"]), "note": t["note"]})
    out = []
    for g in groups.values():
        ms = g["matches"]
        decided = [m for m in ms if m["won"] is not None]
        rw, rn = sum(m["rounds_won"] for m in ms), sum(m["rounds"] for m in ms)
        imp = [m["impact"] for m in ms if m["impact"] is not None]
        maps: dict = {}
        for m in ms:
            x = maps.setdefault(m["map"] or "Unknown map", [0, 0])
            x[0] += bool(m["won"])
            x[1] += 1
        out.append({**g, "matches": ms[::-1], "played": len(ms), "won": sum(bool(m["won"]) for m in decided),
                    "lost": sum(not m["won"] for m in decided), "rounds_won": rw, "rounds": rn,
                    "round_rate": round(100 * rw / rn) if rn else None,
                    "impact": round(sum(imp) / len(imp), 2) if imp else None,
                    "maps": [{"map": k, "won": v[0], "played": v[1]} for k, v in sorted(maps.items(), key=lambda kv: -kv[1][1])],
                    "last": ms[-1]["started"]})
    out.sort(key=lambda g: g["last"] or "", reverse=True)            # most recent first...
    out.sort(key=lambda g: not g["named"])                              # ...named opponents before the rest
    return out
