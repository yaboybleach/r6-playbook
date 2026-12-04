"""Setting up the team folder (Settings > Team folder): the shared folder the squad's apps meet in
(r6playbook.team, r6playbook.snapshot, messages, the team playbook), on Google Drive or OneDrive.

The cloud app on the PC does the syncing; R6 Playbook only reads and writes a folder:
- Google Drive for desktop: "My Drive" (a drive letter such as G:, or a folder in your user folder);
  shared drives beside it.
- OneDrive: its folder in your user folder (OneDrive, or "OneDrive - <work>" for work accounts).

A team folder is one with the roster in it (team.json, r6playbook.team). Creating one makes the
folder in the cloud folder you pick and writes the roster with you as its first member and IGL.
Your teammates join once the folder is shared with them and shows on their PC:
- Google Drive: in drive.google.com, "Shared with me", the folder's menu > "Organize > Add
  shortcut", into My Drive;
- OneDrive: in onedrive.live.com, "Shared", the folder's menu > "Add shortcut to My files".
Then it's one level inside their cloud folder, where team_folders() finds it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import snapshot

DEFAULT_NAME = "R6 Playbook Team"
SHARE_HELP = {
    "google": "https://drive.google.com/drive/my-drive",
    "onedrive": "https://onedrive.live.com/",
}
INSTALL = {
    "google": "https://www.google.com/drive/download/",
    "onedrive": "https://www.microsoft.com/microsoft-365/onedrive/download",
}


def find_onedrive() -> list[Path]:
    """OneDrive's folders on this PC (personal and work), from the variables OneDrive sets, then the
    usual names in the user folder."""
    out: list[Path] = []
    for var in ("OneDriveConsumer", "OneDrive", "OneDriveCommercial"):
        v = os.environ.get(var)
        if v:
            out.append(Path(v))
    home = Path(os.path.expanduser("~"))
    try:
        out += sorted(c for c in home.iterdir() if c.is_dir() and c.name.startswith("OneDrive"))
    except OSError:
        pass
    seen, found = set(), []
    for p in out:
        try:
            key = str(p.resolve()).lower()
            if key not in seen and p.is_dir():
                seen.add(key)
                found.append(p)
        except OSError:
            continue
    return found


def clouds() -> list[dict]:
    """The cloud folders on this PC: [{"id", "name", "root"}]."""
    out = []
    g = snapshot.find_google_drive()
    if g:
        out.append({"id": "google", "name": "Google Drive", "root": str(g)})
    for i, o in enumerate(find_onedrive()):
        out.append({"id": "onedrive" if i == 0 else f"onedrive{i + 1}",
                    "name": o.name.replace("OneDrive - ", "OneDrive (") + (")" if " - " in o.name else ""),
                    "root": str(o)})
    return out


def _subdirs(folder: Path) -> list[Path]:
    try:
        return sorted(c for c in Path(folder).iterdir() if c.is_dir() and not c.name.startswith("."))
    except OSError:
        return []


def team_folders() -> list[dict]:
    """Team folders on this PC (with a roster), in any cloud folder, up to two levels down:
    [{"path", "cloud", "name"}]."""
    from .team import load_team
    out, seen = [], set()
    for c in clouds():
        root = Path(c["root"])
        roots = [root] + ([root.parent / "Shared drives"] if c["id"] == "google" else [])
        cands = []
        for r in roots:
            for d in _subdirs(r):
                cands.append(d)
                cands += _subdirs(d)         # a team folder inside a folder of your own
        for d in cands:
            if not snapshot.is_team_folder(d):
                continue
            key = str(d).lower()
            if key in seen:
                continue
            seen.add(key)
            t = None
            try:
                t = load_team(d)
            except (OSError, ValueError):
                pass
            out.append({"path": str(d), "cloud": c["name"], "name": (t or {}).get("name") or d.name})
    return sorted(out, key=lambda x: (x["cloud"], x["name"].lower()))


def safe_name(name: str | None) -> str:
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", (name or "").strip()).strip(". ")
    return n[:60] or DEFAULT_NAME


def create(cloud_id: str, name: str | None, me: dict | None) -> Path:
    """Make the team folder in that cloud folder, with the roster (you as its first member and IGL
    when your player id is known from a match). An existing team folder of that name is an error:
    join it instead."""
    from . import team
    c = next((c for c in clouds() if c["id"] == cloud_id), None)
    if c is None:
        raise ValueError("that cloud folder isn't on this PC")
    folder = Path(c["root"]) / safe_name(name)
    if snapshot.is_team_folder(folder):
        raise ValueError(f"{folder.name} is already a team folder: join it instead")
    folder.mkdir(parents=True, exist_ok=True)
    members = [{"profile_id": me["profile_id"], "name": me.get("name") or "?", "main": True}] if me else []
    team.save_team(folder, {"name": safe_name(name), "members": members,
                            "igl": me["profile_id"] if me else None}, me["profile_id"] if me else None)
    return folder
