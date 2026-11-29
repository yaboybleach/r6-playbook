"""Updates for the beta: new installers go into the team's shared Drive folder, not GitHub (the
players don't need accounts). tools/build.py puts each release in <team folder>/Releases:

    R6PlaybookSetup-1.0.0b2.exe       the installer (run it over the old version: data stays)
    r6playbook-1.0.0b2-source.zip     the source code of that version (the AGPL: whoever gets the
                                      app can get its source)
    latest.json                       {"version", "installer", "source", "notes", "date"}

The app reads latest.json (Drive for desktop keeps it on the PC) and shows "Update available"
when it's newer than the running version. It never installs anything on its own.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import __version__

RELEASES = "Releases"


def version_key(v: str) -> tuple:
    """'1.0.0b1' < '1.0.0b2' < '1.0.0rc1' < '1.0.0' < '1.0.1'."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?", (v or "").strip())
    if not m:
        return (-1,)
    major, minor, patch, pre, n = m.groups()
    rank = {"a": 0, "b": 1, "rc": 2, None: 3}[pre]
    return (int(major), int(minor), int(patch), rank, int(n or 0))


def check(team_folder: Path | None, current: str = __version__) -> dict:
    """{"current", "available": newer version or None, "installer", "folder", "notes"}."""
    out = {"current": current, "available": None, "installer": None, "folder": None, "notes": ""}
    if not team_folder:
        return out
    folder = Path(team_folder) / RELEASES
    try:
        latest = json.loads((folder / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    v = str(latest.get("version") or "")
    inst = folder / str(latest.get("installer") or "")
    if version_key(v) > version_key(current) and inst.is_file():
        out.update(available=v, installer=str(inst), folder=str(folder), notes=str(latest.get("notes") or "")[:500])
    return out
