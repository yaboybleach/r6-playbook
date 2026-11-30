"""Links to each map's floor plans on Stratbook (stratbook.gg), opened in the browser.

The app doesn't copy or ship anyone's map art (Stratbook's terms reserve its maps, and the game's
art is Ubisoft's): a play or a match only links to the map's page there. Stratbook covers the
ranked pool; other maps (arcade, retired) get no link.
"""
from __future__ import annotations

import re

STRATBOOK = "https://stratbook.gg/maps/"
SLUGS = {                         # the game's name (letters only, lower case) -> Stratbook's page
    "bank": "bank", "border": "border", "calypsocasino": "casino", "chalet": "chalet",
    "clubhouse": "clubhouse", "coastline": "coastline", "consulate": "consulate", "fortress": "fortress",
    "kafedostoyevsky": "kafe-dostoyevsky", "kafe": "kafe-dostoyevsky", "kanal": "kanal", "lair": "lair",
    "nighthavenlabs": "nighthaven-labs", "oregon": "oregon", "outback": "outback",
    "skyscraper": "skyscraper", "themepark": "theme-park", "villa": "villa",
}


def stratbook(map_name: str | None) -> str | None:
    """The map's floor plans on Stratbook, or None for a map it doesn't cover."""
    slug = SLUGS.get(re.sub(r"[^a-z0-9]", "", str(map_name or "").lower()))
    return STRATBOOK + slug if slug else None
