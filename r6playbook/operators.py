"""Operator loadouts (r6playbook/data/operators.json) and what each player had available."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data" / "operators.json"
OVERRIDES = Path(__file__).parent / "data" / "operator_overrides.json"
FIELDS = ("name", "unique", "unique_category", "gadgets")


@lru_cache(maxsize=1)
def load() -> dict:
    """operators.json with the team's corrections (operator_overrides.json) applied."""
    with open(DATA, encoding="utf-8") as f:
        d = json.load(f)
    if OVERRIDES.exists():
        apply_overrides(d, json.loads(OVERRIDES.read_text(encoding="utf-8")).get("operators", {}))
    return d


def apply_overrides(d: dict, overrides: dict) -> None:
    """Patch the table in place. An operator not in the table needs 'side' and 'name'."""
    for key, o in overrides.items():
        cur = d["attackers"].get(key) or d["defenders"].get(key)
        if cur is None:
            side = {"attack": "attackers", "defense": "defenders"}.get(o.get("side"))
            if side is None or "name" not in o:
                raise ValueError(f"operator_overrides.json: new operator {key!r} needs 'name' and 'side'")
            cur = d[side][key] = {"name": o["name"], "unique": None, "unique_category": None, "gadgets": []}
        known = set(d["gadgets"]) | set(d["defender_gadgets"])
        bad = [g for g in o.get("gadgets", []) if g not in known]
        if bad:
            raise ValueError(f"operator_overrides.json: {key}: unknown gadget(s) {bad}; known: {sorted(known)}")
        cur.update({k: v for k, v in o.items() if k in FIELDS})


def slug(name: str) -> str:
    """'Capitão' -> 'capitao', 'Solid Snake' -> 'solid-snake', 'NØKK' -> 'nokk'."""
    s = name.lower().replace("ã", "a").replace("ø", "o").replace("ä", "a").replace("ó", "o")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


@dataclass(frozen=True)
class Loadout:
    operator: str            # slug
    name: str
    side: str                # 'attack' or 'defense'
    gadget: str | None       # the secondary gadget the player picked
    gadget_category: str | None
    unique: str | None
    unique_category: str | None

    def has_pre_fight_utility(self) -> dict[str, bool]:
        """Which of the player's tools count as pre-fight utility ('entry'/'clear')."""
        pre = set(load()["pre_fight_categories"])
        return {"gadget": self.gadget_category in pre, "unique": self.unique_category in pre}


def loadout(operator: str, gadget: str | None = None) -> Loadout:
    """Loadout for an operator (attacker or defender) and the secondary gadget they picked.
    Raises ValueError for an unknown operator or a gadget the operator can't take."""
    d = load()
    key = slug(operator)
    side = "attack" if key in d["attackers"] else "defense"
    op = d["attackers"].get(key) or d["defenders"].get(key)
    if op is None:
        known = sorted(d["attackers"]) + sorted(d["defenders"])
        raise ValueError(f"unknown operator {operator!r}; known: {', '.join(known)}")
    if gadget is not None:
        match = [g for g in op["gadgets"] if g.lower() == gadget.lower()]
        if not match:
            raise ValueError(f"{op['name']} can't take {gadget!r}; options: {', '.join(op['gadgets'])}")
        gadget = match[0]
    cats = d["gadgets"] if side == "attack" else d["defender_gadgets"]
    return Loadout(operator=key, name=op["name"], side=side, gadget=gadget,
                   gadget_category=cats.get(gadget) if gadget else None,
                   unique=op["unique"], unique_category=op.get("unique_category"))
