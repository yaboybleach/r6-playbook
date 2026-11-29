"""The player's profile (the Profile tab): team role (IGL or player) and a role on each side.

A side's role is either picked from the list or "auto": then it comes from the operators you
actually played, read from Siege's match replays (r6playbook.replays), which name your operator
every round. Each operator plays one or more roles (data/roles.json, main role first): the main
role counts a full round, the others half.

Tips (r6playbook.tips) use the profile to put the habits that matter for your role first and to word
the advice for it; an IGL also gets tips on the plays they call (r6playbook.playbook).
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from . import operators

ROOT = Path(__file__).resolve().parents[1]
from .paths import data as _data
STORE = _data("profile.json")
ROLES = Path(__file__).resolve().parent / "data" / "roles.json"
TEAM_ROLES = {"igl": "IGL (in-game leader)", "player": "Player"}
SIDES = ("attack", "defense")
MIN_ROUNDS = 8          # rounds on a side before "auto" names a role
OTHER_ROLE = 0.5        # an operator's other roles count this much of a round
DEFAULT = {"team": "player", "attack": "auto", "defense": "auto", "name": ""}
NAME_MAX = 24             # "name": what teammates see (streamer mode changes the in-game name every match)


def table() -> dict:
    return json.loads(ROLES.read_text(encoding="utf-8"))


def roles(side: str) -> dict:
    """{role id: {"name", "about"}} for a side."""
    return table()[f"{side}_roles"]


def role_name(side: str, role: str | None) -> str | None:
    return (roles(side).get(role) or {}).get("name") if role else None


def op_roles(name: str | None, side: str | None = None, t: dict | None = None) -> list[str]:
    """An operator's roles, main first: from roles.json, else its unique gadget's category."""
    if not name:
        return []
    t = t or table()
    s = operators.slug(name)
    if s in t["operators"]:
        return list(t["operators"][s])
    ops = operators.load()
    side = side or ("attack" if s in ops["attackers"] else "defense" if s in ops["defenders"] else None)
    cat = ((ops["attackers"] if side == "attack" else ops["defenders"]).get(s) or {}).get("unique_category") if side else None
    r = t["from_category"].get(side or "", {}).get(cat)
    return [r] if r else []


def load(store: Path = STORE) -> dict:
    p = dict(DEFAULT)
    try:
        p.update({k: v for k, v in json.loads(Path(store).read_text(encoding="utf-8")).items() if k in DEFAULT})
    except (OSError, ValueError):
        pass
    return clean(p)


def clean(p: dict) -> dict:
    out = dict(DEFAULT)
    if p.get("team") in TEAM_ROLES:
        out["team"] = p["team"]
    for side in SIDES:
        v = p.get(side)
        if v == "auto" or v in roles(side):
            out[side] = v
    out["name"] = " ".join(str(p.get("name") or "").split())[:NAME_MAX]
    return out


def save(p: dict, store: Path = STORE) -> dict:
    """Keeps the stored value of anything missing or not valid in p."""
    old = load(store)
    out = {k: p[k] if k in p and clean({k: p[k]})[k] == p[k] else old[k] for k in DEFAULT}
    if "name" in p:
        out["name"] = clean({"name": p["name"]})["name"]
    Path(store).parent.mkdir(parents=True, exist_ok=True)
    Path(store).write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def detect(reps: list[dict]) -> dict:
    """Per side, from your operator every round: {"rounds", "roles": [{"id","name","share"}],
    "operators": [{"name", "rounds", "roles"}], "role": top role or None (too few rounds)}."""
    t = table()
    out = {}
    for side in SIDES:
        ops = Counter(x.get("my_operator") for r in reps for x in r.get("rounds") or []
                      if x.get("side") == side and x.get("my_operator"))
        n = sum(ops.values())
        weight = Counter()
        for op, k in ops.items():
            for i, role in enumerate(op_roles(op, side, t)):
                weight[role] += k * (1 if i == 0 else OTHER_ROLE)
        total = sum(weight.values()) or 1
        ranked = [{"id": r, "name": role_name(side, r) or r, "share": round(w / total, 3)}
                  for r, w in weight.most_common()]
        out[side] = {"rounds": n, "roles": ranked,
                     "operators": [{"name": op, "rounds": k, "roles": [role_name(side, r) or r for r in op_roles(op, side, t)]}
                                   for op, k in ops.most_common(8)],
                     "role": ranked[0]["id"] if ranked and n >= MIN_ROUNDS else None}
    return out


def effective(p: dict, found: dict) -> dict:
    """{"team", "attack", "defense"}: the picked roles, with "auto" replaced by the detected one
    (None while there are too few rounds)."""
    return {"team": p["team"], **{s: (found[s]["role"] if p[s] == "auto" else p[s]) for s in SIDES}}
