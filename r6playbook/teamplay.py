"""The team playbook (r6playbook.playbook for the squad): plays the IGL controls, and everyone's
comments and suggested changes, shared through the team folder (r6playbook.team).

Every app writes only into its own player folder, so two people never change the same Drive
file at once:
- <team folder>/<player>/team_plays.json: the team plays the IGL or a backup IGL wrote. Files
  from anyone else are ignored. Each play keeps when it was changed; the newest change of a
  play wins, so the IGL and the backup can both edit. A removed play is kept as removed.
- <team folder>/<player>/comments.json: that player's comments, and suggested changes to a
  play (the play as they'd have it). The IGL's and backups' files also hold their decisions
  on suggestions: accepted (the change is made to the team play) or declined.

Team plays show in everyone's Playbook tab beside their own plays and are called the same way;
the play's id ("t-...") is the same for everyone, so the IGL's calls give it a team record.
As with the roster, the IGL control is the apps keeping to it, not a lock on the folder.
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime
from pathlib import Path

from . import playbook, team as teammod
from .snapshot import player_dir

PLAYS = "team_plays.json"
TALK = "comments.json"
TEXT_MAX = 600
STATUSES = ("accepted", "declined")
MARKS = ("done", "open")            # the IGL's mark on a comment (deleted: see delete_comment)


class TeamPlayError(ValueError):
    pass


def _now() -> str:
    return datetime.now().isoformat(timespec="microseconds")


def _read(f: Path, default):
    try:
        return json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(f: Path, data) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".part")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def editors(team: dict | None) -> set:
    if not team or not team.get("igl"):
        return set()
    return {team["igl"], *team.get("backups", [])}


def my_dir(folder: Path, me: dict) -> Path:
    return Path(folder) / player_dir(me.get("profile_id"), me.get("name"))


def _files(folder: Path, name: str):
    if folder and Path(folder).is_dir():
        for f in sorted(Path(folder).glob(f"*/{name}")):
            d = _read(f, None)
            if isinstance(d, dict):
                yield f, d


# ---- plays ----------------------------------------------------------------------------------

def plays(folder: Path | None, team: dict | None, with_removed: bool = False) -> list[dict]:
    """The team plays: every IGL and backup file merged, the newest change of each play."""
    ok = editors(team)
    best: dict = {}
    for _, d in _files(folder, PLAYS):
        if d.get("by_pid") not in ok:
            continue
        for p in d.get("plays") or []:
            if p.get("id") and (p["id"] not in best or (p.get("updated") or "") > (best[p["id"]].get("updated") or "")):
                best[p["id"]] = p
    out = [{**p, "origin": "team", "hidden": False} for p in best.values() if with_removed or not p.get("removed")]
    return sorted(out, key=lambda p: p.get("created") or p.get("updated") or "")


def _check_editor(team, me):
    if not me or me.get("profile_id") not in editors(team):
        raise PermissionError("only the IGL or a backup IGL can change team plays")


def publish(folder: Path, team: dict | None, me: dict, play: dict) -> dict:
    """Add a play to the team (a new id) or change a team play ("t-..." id): IGL and backups."""
    _check_editor(team, me)
    p = playbook.clean_play(play)
    known = {x["id"]: x for x in plays(folder, team, with_removed=True)}
    if p["id"].startswith("t-"):
        if p["id"] not in known:
            raise TeamPlayError("no such team play")
        p["created"] = known[p["id"]].get("created")
        p["from"] = known[p["id"]].get("from")
    else:
        p["from"] = p["id"] or None
        p["id"] = "t-" + secrets.token_hex(4)
        p["created"] = _now()
    p.update({"updated": _now(), "by": me.get("name"), "removed": False})
    f = my_dir(folder, me) / PLAYS
    data = _read(f, {"plays": []})
    data.update({"by_pid": me["profile_id"], "by": me.get("name")})
    data["plays"] = [x for x in data.get("plays") or [] if x.get("id") != p["id"]] + [p]
    _write(f, data)
    return {**p, "origin": "team"}


def unpublish(folder: Path, team: dict | None, me: dict, play_id: str) -> bool:
    """Take a play out of the team playbook (its calls stay in the record under its name)."""
    _check_editor(team, me)
    cur = next((p for p in plays(folder, team) if p["id"] == play_id), None)
    if cur is None:
        return False
    gone = {k: v for k, v in cur.items() if k not in ("origin", "hidden")}
    gone.update({"removed": True, "updated": _now(), "by": me.get("name")})
    f = my_dir(folder, me) / PLAYS
    data = _read(f, {"plays": []})
    data.update({"by_pid": me["profile_id"], "by": me.get("name")})
    data["plays"] = [x for x in data.get("plays") or [] if x.get("id") != play_id] + [gone]
    _write(f, data)
    return True


def names(folder: Path | None, team: dict | None) -> dict:
    """{play id: name} of every team play, removed ones too (for the call record)."""
    return {p["id"]: p["name"] for p in plays(folder, team, with_removed=True)}


# ---- comments and suggestions ---------------------------------------------------------------

def comment(folder: Path, team: dict | None, me: dict, play_id: str, text: str, suggestion: dict | None = None) -> dict:
    """A comment on a team play, or a suggested change (the play as you'd have it). Anyone in
    the team folder."""
    if not me or not me.get("profile_id"):
        raise TeamPlayError("your player name isn't known yet: play a match first")
    cur = next((p for p in plays(folder, team) if p["id"] == play_id), None)
    if cur is None:
        raise TeamPlayError("no such team play")
    text = " ".join(str(text or "").split())[:TEXT_MAX]
    sug = None
    if suggestion:
        sug = playbook.clean_play({**suggestion, "id": play_id})
    if not text and not sug:
        raise TeamPlayError("write a comment")
    before = {k: cur.get(k) for k in ("name", "side", "map", "site", "kind", "summary", "steps", "aliases")} if sug else None
    c = {"id": "k-" + secrets.token_hex(5), "play_id": play_id, "text": text, "suggestion": sug, "before": before, "t": _now(),
         "by": me.get("name"), "by_pid": me["profile_id"]}
    f = my_dir(folder, me) / TALK
    data = _read(f, {"comments": [], "decisions": {}})
    data.update({"by_pid": me["profile_id"], "by": me.get("name")})
    data.setdefault("comments", []).append(c)
    _write(f, data)
    return c


def thread(folder: Path | None, team: dict | None, play_id: str | None = None) -> list[dict]:
    """Every comment (of one play, or all), oldest first, with a suggestion's status:
    pending, accepted or declined (the latest decision of the IGL or a backup), and the IGL's
    mark: done (or open again). Comments the IGL or a backup deleted are left out."""
    ok = editors(team)
    out, decided, marked = [], {}, {}
    for _, d in _files(folder, TALK):
        if d.get("by_pid") in ok:
            for cid, dec in (d.get("decisions") or {}).items():
                if cid not in decided or (dec.get("t") or "") > (decided[cid].get("t") or ""):
                    decided[cid] = {**dec, "by": d.get("by")}
            for cid, m in (d.get("marks") or {}).items():
                if cid not in marked or (m.get("t") or "") > (marked[cid].get("t") or ""):
                    marked[cid] = {**m, "by": d.get("by")}
        for c in d.get("comments") or []:
            if c.get("by_pid") != d.get("by_pid"):
                continue                       # a player's file speaks only for them
            if play_id is None or c.get("play_id") == play_id:
                out.append(c)
    out = [c for c in out if (marked.get(c["id"]) or {}).get("state") != "deleted"]
    for c in out:
        dec = decided.get(c["id"])
        c["status"] = (dec or {}).get("status", "pending") if c.get("suggestion") else None
        c["decided_by"] = (dec or {}).get("by")
        m = marked.get(c["id"]) or {}
        c["done"] = m.get("state") == "done"
        c["done_by"] = m.get("by") if c["done"] else None
    return sorted(out, key=lambda c: c.get("t") or "")


def _own(folder: Path, me: dict) -> tuple[Path, dict]:
    if not me or not me.get("profile_id"):
        raise TeamPlayError("your player name isn't known yet: play a match first")
    f = my_dir(folder, me) / TALK
    data = _read(f, {"comments": [], "decisions": {}})
    data.update({"by_pid": me["profile_id"], "by": me.get("name")})
    return f, data


def edit_comment(folder: Path, team: dict | None, me: dict, comment_id: str, text: str) -> dict:
    """Change the words of your own comment (a suggested change keeps its change)."""
    f, data = _own(folder, me)
    c = next((x for x in data.get("comments") or [] if x.get("id") == comment_id), None)
    if c is None:
        raise PermissionError("you can only edit your own comments")
    text = " ".join(str(text or "").split())[:TEXT_MAX]
    if not text and not c.get("suggestion"):
        raise TeamPlayError("write a comment (or delete it)")
    c.update({"text": text, "edited": _now()})
    _write(f, data)
    return c


def delete_comment(folder: Path, team: dict | None, me: dict, comment_id: str) -> bool:
    """Your own comment: taken out of your file. Anyone else's: only the IGL or a backup, by a
    mark in their own file (every app writes only its own folder), which hides it for everyone."""
    f, data = _own(folder, me)
    if any(x.get("id") == comment_id for x in data.get("comments") or []):
        data["comments"] = [x for x in data["comments"] if x.get("id") != comment_id]
        _write(f, data)
        return True
    _check_editor(team, me)
    if not any(c["id"] == comment_id for c in thread(folder, team)):
        return False
    data.setdefault("marks", {})[comment_id] = {"state": "deleted", "t": _now()}
    _write(f, data)
    return True


def mark(folder: Path, team: dict | None, me: dict, comment_id: str, state: str) -> dict:
    """The IGL or a backup marks a comment done (dealt with), or open again."""
    _check_editor(team, me)
    if state not in MARKS:
        raise TeamPlayError("done or open")
    c = next((x for x in thread(folder, team) if x["id"] == comment_id), None)
    if c is None:
        raise TeamPlayError("no such comment")
    f, data = _own(folder, me)
    data.setdefault("marks", {})[comment_id] = {"state": state, "t": _now()}
    _write(f, data)
    return {**c, "done": state == "done", "done_by": me.get("name") if state == "done" else None}


def decide(folder: Path, team: dict | None, me: dict, comment_id: str, status: str) -> dict:
    """Accept (the change is made to the team play) or decline a suggestion: IGL and backups."""
    _check_editor(team, me)
    if status not in STATUSES:
        raise TeamPlayError("accepted or declined")
    c = next((x for x in thread(folder, team) if x["id"] == comment_id), None)
    if c is None or not c.get("suggestion"):
        raise TeamPlayError("no such suggestion")
    if status == "accepted":
        publish(folder, team, me, {**c["suggestion"], "id": c["play_id"]})
    f = my_dir(folder, me) / TALK
    data = _read(f, {"comments": [], "decisions": {}})
    data.update({"by_pid": me["profile_id"], "by": me.get("name")})
    data.setdefault("decisions", {})[comment_id] = {"status": status, "t": _now()}
    _write(f, data)
    return {**c, "status": status, "decided_by": me.get("name")}


def counts(folder: Path | None, team: dict | None) -> dict:
    """{play id: {"comments", "pending"}} for the play cards."""
    out: dict = {}
    for c in thread(folder, team):
        x = out.setdefault(c["play_id"], {"comments": 0, "pending": 0})
        x["comments"] += 1
        x["pending"] += c.get("status") == "pending"
    return out


def context(folder: Path | None, own_reps: list[dict], my_name: str | None = None) -> dict:
    """{"folder", "team", "me", "editor"}: what the Playbook needs to know about the team.
    my_name: your name on the team (Profile), else the in-game name of your last match."""
    t = teammod.load_team(folder) if folder else None
    me = teammod.me_of(own_reps)
    if me and my_name:
        me = {**me, "name": my_name}
    return {"folder": folder, "team": t, "me": me, "on": bool(folder and t and t.get("igl")),
            "editor": bool(me and me["profile_id"] in editors(t))}
