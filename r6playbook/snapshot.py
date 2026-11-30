"""Stats snapshots (r6playbook.app): one JSON file of your stats, written to a folder you choose after
each match. Put the folder in Google Drive for desktop and Drive uploads it: that is how the team
update will share stats (each player's app reads the others' snapshots), and a copy of your
stats you have even when the PC is off.

<folder>/player-<your account id>/snapshot.json, replaced in one step (written beside it, then
renamed), so Drive never uploads half a file. What it holds:
- your profile (roles), your tips, your matches list;
- every match report (the game's .rec, as r6playbook.replays keeps it): rounds, operators, sites,
  your team by name; enemies only as operators. Each carries the game's own match id, the same
  on every player's PC, so the team update can join the copies of one match;
- your fights (numbers only) and your playbook with its calls and their results.
Never: video, pictures, file paths on your PC, mic recordings or callout transcripts.
"""
from __future__ import annotations

import json
import os
import re
import string
from datetime import datetime
from pathlib import Path

VERSION = 1
NAME = "snapshot.json"
APP = "r6playbook"           # marks a snapshot as ours (older ones say "r6hud")
DRIVE_DIR = "R6 Playbook"            # the folder suggested inside Google Drive's My Drive
PRIVATE = {"video", "report", "prefix", "path", "file", "_video", "_match", "quotes"}


def find_google_drive() -> Path | None:
    """Google Drive for desktop's 'My Drive' folder (a drive letter, or the older folder in your
    user folder), else None."""
    cands = [Path(f"{d}:/My Drive") for d in string.ascii_uppercase if d not in "AB"]
    home = Path(os.path.expanduser("~"))
    cands += [home / "Google Drive" / "My Drive", home / "Google Drive", home / "My Drive"]
    for c in cands:
        try:
            if c.is_dir():
                return c
        except OSError:
            continue
    return None


def is_team_folder(folder: Path) -> bool:
    """A shared team folder: it has the roster (team.json) or the releases (Releases/latest.json)."""
    try:
        return (Path(folder) / "team.json").is_file() or (Path(folder) / "Releases" / "latest.json").is_file()
    except OSError:
        return False


def find_team_folders(drive: Path | None = None) -> list[Path]:
    """Team folders Drive for desktop has on this PC: in My Drive (a shared folder shows up there
    once you've added a shortcut to it) and in Shared drives, one level down."""
    drive = drive or find_google_drive()
    if not drive:
        return []
    roots = [drive, drive.parent / "Shared drives"]
    roots += [c for c in _subdirs(drive.parent / "Shared drives")]
    out = []
    for r in roots:
        out += [c for c in _subdirs(r) if is_team_folder(c)]
    return out


def _subdirs(folder: Path) -> list[Path]:
    try:
        return sorted(c for c in Path(folder).iterdir() if c.is_dir())
    except OSError:
        return []


def suggested_folder() -> Path | None:
    """The team folder when Drive has one on this PC, else a new 'R6 Playbook' folder in My Drive."""
    d = find_google_drive()
    if not d:
        return None
    teams = find_team_folders(d)
    return teams[0] if teams else d / DRIVE_DIR


def player_name(reps: list[dict]) -> str | None:
    """Your name in the game, from the newest match report."""
    for r in sorted(reps, key=lambda r: r.get("started") or "", reverse=True):
        me = next((p for p in r.get("team") or [] if p.get("me")), None)
        if me and me.get("name"):
            return me["name"]
    return None


def player_dir(profile_id: str | None, name: str | None = None) -> str:
    """A player's folder in the team folder: from their Ubisoft account id, which never changes
    (streamer mode gives you a new in-game name every match)."""
    if profile_id:
        return "player-" + safe_dir(str(profile_id))[:8]
    return safe_dir(name)


def safe_dir(name: str | None) -> str:
    s = re.sub(r"[^\w.-]+", "_", name or "").strip("._")
    return s[:40] or "me"


def clean(x):
    """No paths, video or transcripts (recursively)."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items() if k not in PRIVATE}
    if isinstance(x, list):
        return [clean(v) for v in x]
    return x


def build(service) -> dict:
    """The snapshot of everything the app knows about your play (see the module doc)."""
    from . import history, playbook, profile, replays, team
    reps = replays.stored(service.replay_store)
    me = team.me_of(reps) or {}
    chosen = profile.load(service.profile_path).get("name")
    fights = []
    if service.db.exists():
        con = history.connect(service.db)
        try:
            fights = history.fights(con)
        finally:
            con.close()
    match_ids = {}                    # scan prefix -> the game's match id (from its match report)
    rows = service._history_matches()
    linked, _ = service._links(rows)
    for m in rows:
        if m["id"] in linked:
            match_ids[m["prefix"]] = linked[m["id"]].get("id")
    for f in fights:
        f["match_id"] = match_ids.get(f.get("_match"))
    plays, uses, _, _ = service._play_uses()
    uses = [{k: v for k, v in u.items() if k != "text"} for u in uses]     # voice calls: no transcript
    tips = service.tips()
    return clean({
        "app": APP, "version": VERSION, "made": datetime.now().isoformat(timespec="seconds"),
        "player": chosen or player_name(reps), "profile_id": me.get("profile_id"),
        "profile": {k: v for k, v in service.profile().items() if k in ("saved", "effective", "names", "detected")},
        "tips": tips,
        "matches": service.matches(),
        "replays": reps,
        "fights": fights,
        "playbook": {"plays": plays, "uses": uses, "removed": playbook.removed_names(service.play_store)},
    })


def fingerprint(service) -> tuple:
    """Changes when there's something new to save: a match report, a scan, a call, a profile or
    playbook edit."""
    def stamp(p: Path):
        try:
            return p.stat().st_mtime_ns
        except OSError:
            return 0
    reps = sorted(Path(service.replay_store).glob("Match-*.json"))
    return (len(reps), reps[-1].name if reps else None, stamp(service.db), stamp(service.play_store),
            stamp(service.play_calls), stamp(service.profile_path))


def write(folder: Path, data: dict) -> Path:
    """<folder>/<player>/snapshot.json, replaced in one step."""
    d = Path(folder) / player_dir(data.get("profile_id"), data.get("player"))
    d.mkdir(parents=True, exist_ok=True)
    f = d / NAME
    tmp = d / (NAME + ".part")
    tmp.write_text(json.dumps(data, default=str, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, f)
    return f
