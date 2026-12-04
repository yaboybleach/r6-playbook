"""Exported layouts (Edit + > Export / Import): a player's tabs and boxes as a file, to keep or to give
the squad.

By default they go to the team folder's Layouts folder, so everyone on the team sees them in Import;
without a team folder, to the app's own data folder. Any other existing folder works too. A file is
JSON: {"app": "r6playbook-layout", "version": 1, "name", "by", "exported", "layout"}. The layout is
checked on import the same way as when it's saved (r6playbook.app.service.clean_layout).
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from .paths import data as _data

APP = "r6playbook-layout"
VERSION = 1
SUB = "Layouts"
MAX_BYTES = 200_000


def default_folder(team_folder: str | Path | None) -> Path:
    if team_folder and Path(team_folder).is_dir():
        return Path(team_folder) / SUB
    return _data("layouts")


def safe_name(name: str | None) -> str:
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", (name or "").strip()).strip(". ")
    return n[:50] or "My layout"


def export(layout: dict, name: str | None, folder: str | Path, by: str | None = None) -> Path:
    """Write the layout to <folder>/<name>.json (an existing file of that name is replaced)."""
    folder = Path(folder)
    if not folder.parent.is_dir() and not folder.is_dir():
        raise ValueError(f"{folder} isn't there")
    folder.mkdir(exist_ok=True)
    n = safe_name(name)
    f = folder / f"{n}.json"
    doc = {"app": APP, "version": VERSION, "name": n, "by": by,
           "exported": datetime.now().isoformat(timespec="seconds"), "layout": layout}
    tmp = f.with_name(f.name + ".part")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, f)
    return f


def read(path: str | Path) -> dict:
    """An exported layout file -> its document. Raises ValueError for anything else."""
    p = Path(path)
    try:
        if p.suffix.lower() != ".json" or p.stat().st_size > MAX_BYTES:
            raise ValueError
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"{p.name} isn't an R6 Playbook layout") from None
    if not isinstance(doc, dict) or doc.get("app") != APP or not isinstance(doc.get("layout"), dict):
        raise ValueError(f"{p.name} isn't an R6 Playbook layout")
    return doc


def listing(folder: str | Path) -> list[dict]:
    """The layouts in a folder, newest first: [{"name", "path", "by", "exported"}]."""
    out = []
    try:
        files = sorted(Path(folder).glob("*.json"))
    except OSError:
        return out
    for f in files:
        try:
            doc = read(f)
        except ValueError:
            continue
        out.append({"name": doc.get("name") or f.stem, "path": str(f), "by": doc.get("by"),
                    "exported": doc.get("exported")})
    return sorted(out, key=lambda x: x.get("exported") or "", reverse=True)
