"""Operator loadouts (r6hud/data/operators.json) and what each player had available."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data" / "operators.json"


@lru_cache(maxsize=1)
def load() -> dict:
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)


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
