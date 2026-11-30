"""Team messages (Messages tab): the IGL and the players send each other text, plays, guides and
links through the team folder, like comments on team plays (r6playbook.teamplay).

Every app writes only its own file, so two people never change the same Drive file at once:
- <team folder>/<player>/messages.json: the messages that player sent (and edited), and, for
  the IGL and backups, their hide marks on anyone's message.
- Older messages move to messages-archive.json in the same folder (KEEP stay in the file).
- What you've read stays on your PC (<data>/messages_read.json), never in Drive.

A message: who sent it, when, who it's for (the whole team, or chosen players on the roster),
the text, and what it carries:
- "plan": a play (the play itself, so it can be added to your plays; and its team play id when
  it's one of the team's);
- "guide": a guide's title and link, with its draft plays;
- "link": a web link (http or https only) with a title. The app never opens or fetches a
  link by itself: it opens in your browser when you click it.
Replies point at the message they answer (reply_to).

Notifications (r6playbook.app.service) never show while Siege is running: they wait for it to
close. Nothing is ever drawn over the game.
"""
from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime
from pathlib import Path

from . import playbook, team as teammod
from .snapshot import player_dir

FILE = "messages.json"
ARCHIVE = "messages-archive.json"
KEEP = 500
TEXT_MAX = 2000
TITLE_MAX = 200
PLAYS_MAX = 12
KINDS = ("text", "plan", "guide", "link")
URL_RE = re.compile(r"^https?://[^\s<>\"']{1,2000}$")


class MessageError(ValueError):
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


def roster(team: dict | None) -> dict:
    """{profile id: name} of the team's members."""
    return {m["profile_id"]: m.get("name") or "?" for m in (team or {}).get("members") or [] if m.get("profile_id")}


def editors(team: dict | None) -> set:
    if not team or not team.get("igl"):
        return set()
    return {team["igl"], *team.get("backups", [])}


def _check_member(team, me):
    if not me or not me.get("profile_id"):
        raise MessageError("your player name isn't known yet: play a match first")
    if me["profile_id"] not in roster(team):
        raise PermissionError("you're not on the team's roster (Team tab)")


def _own(folder: Path, me: dict) -> tuple[Path, dict]:
    f = Path(folder) / player_dir(me.get("profile_id"), me.get("name")) / FILE
    data = _read(f, {"messages": [], "hidden": {}})
    if not isinstance(data, dict):
        data = {"messages": [], "hidden": {}}
    data.update({"by_pid": me["profile_id"], "by": me.get("name")})
    return f, data


def clean_url(url) -> str | None:
    url = str(url or "").strip()
    if not url:
        return None
    if not URL_RE.match(url):
        raise MessageError("only web links (http:// or https://)")
    return url


def _clean_play(p) -> dict:
    q = playbook.clean_play(p if isinstance(p, dict) else {})
    if not q.get("name"):
        raise MessageError("the play has no name")
    return q


def clean_message(body: dict, team: dict | None) -> dict:
    """What a sent message holds, checked: kind, text, recipients and what it carries."""
    kind = body.get("kind") or "text"
    if kind not in KINDS:
        raise MessageError("text, plan, guide or link")
    text = str(body.get("text") or "").strip()[:TEXT_MAX]
    names = roster(team)
    to = body.get("to")
    if to:
        to = [str(x) for x in to if str(x) in names]
        if not to:
            raise MessageError("choose who it's for from the roster")
        to = sorted(set(to))
    else:
        to = None                       # the whole team
    m = {"kind": kind, "text": text, "to": to, "reply_to": str(body.get("reply_to") or "") or None}
    if kind == "plan":
        m["play"] = _clean_play(body.get("play"))
        tid = str(body.get("team_play_id") or "")
        m["team_play_id"] = tid if tid.startswith("t-") else None
    elif kind == "guide":
        plays = [_clean_play(p) for p in (body.get("plays") or [])[:PLAYS_MAX]]
        m["source"] = {"title": str((body.get("source") or {}).get("title") or "Guide")[:TITLE_MAX],
                       "url": clean_url((body.get("source") or {}).get("url"))}
        if not plays and not m["source"]["url"]:
            raise MessageError("the guide has no plays and no link")
        m["plays"] = plays
    elif kind == "link":
        m["url"] = clean_url(body.get("url"))
        if not m["url"]:
            raise MessageError("paste a link")
        m["title"] = str(body.get("title") or "").strip()[:TITLE_MAX] or None
    elif not text:
        raise MessageError("write a message")
    return m


def send(folder: Path, team: dict | None, me: dict, body: dict) -> dict:
    """A new message from you (anyone on the roster)."""
    _check_member(team, me)
    m = clean_message(body, team)
    m.update({"id": "m-" + secrets.token_hex(6), "t": _now(), "by": me.get("name"), "by_pid": me["profile_id"]})
    f, data = _own(folder, me)
    data.setdefault("messages", []).append(m)
    _archive(f, data)
    _write(f, data)
    return m


def _archive(f: Path, data: dict) -> None:
    """Move all but the newest KEEP messages to the archive file."""
    msgs = data.get("messages") or []
    if len(msgs) <= KEEP:
        return
    old, data["messages"] = msgs[:-KEEP], msgs[-KEEP:]
    a = f.with_name(ARCHIVE)
    arch = _read(a, {"messages": []})
    arch.setdefault("messages", []).extend(old)
    arch.update({"by_pid": data.get("by_pid"), "by": data.get("by")})
    _write(a, arch)


def edit(folder: Path, team: dict | None, me: dict, message_id: str, text: str) -> dict:
    """Change the words of your own message."""
    _check_member(team, me)
    f, data = _own(folder, me)
    m = next((x for x in data.get("messages") or [] if x.get("id") == message_id), None)
    if m is None:
        raise PermissionError("you can only edit your own messages")
    text = str(text or "").strip()[:TEXT_MAX]
    if not text and m.get("kind") == "text":
        raise MessageError("write a message (or delete it)")
    m.update({"text": text, "edited": _now()})
    _write(f, data)
    return m


def delete(folder: Path, team: dict | None, me: dict, message_id: str) -> bool:
    """Your own message: taken out of your file. Anyone else's: the IGL or a backup only, by a
    hide mark in their own file."""
    _check_member(team, me)
    f, data = _own(folder, me)
    if any(x.get("id") == message_id for x in data.get("messages") or []):
        data["messages"] = [x for x in data["messages"] if x.get("id") != message_id]
        _write(f, data)
        return True
    if me["profile_id"] not in editors(team):
        raise PermissionError("only the IGL or a backup IGL can delete someone else's message")
    if not any(m["id"] == message_id for m in everything(folder, team)):
        return False
    data.setdefault("hidden", {})[message_id] = _now()
    _write(f, data)
    return True


def everything(folder: Path | None, team: dict | None) -> list[dict]:
    """Every message on the team (not the archives), oldest first, without the ones the IGL or
    a backup hid. A file only speaks for its own player, and only roster members count."""
    if not folder or not Path(folder).is_dir():
        return []
    names, ok = roster(team), editors(team)
    out, hidden = [], set()
    for f in sorted(Path(folder).glob(f"*/{FILE}")):
        d = _read(f, None)
        if not isinstance(d, dict) or d.get("by_pid") not in names:
            continue
        if d["by_pid"] in ok:
            hidden |= set((d.get("hidden") or {}).keys())
        for m in d.get("messages") or []:
            if isinstance(m, dict) and m.get("by_pid") == d["by_pid"] and m.get("id"):
                out.append({**m, "by": names.get(m["by_pid"]) or m.get("by")})
    return sorted((m for m in out if m["id"] not in hidden), key=lambda m: m.get("t") or "")


def visible(folder: Path | None, team: dict | None, me: dict | None) -> list[dict]:
    """The messages you can see: the team's, the ones sent to you, and your own."""
    pid = (me or {}).get("profile_id")
    return [m for m in everything(folder, team)
            if not m.get("to") or pid in m["to"] or m.get("by_pid") == pid]


# ---- what you've read (on this PC only) ------------------------------------------------------

def read_ids(path: Path) -> set:
    return set(_read(path, {}).get("read") or [])


def mark_read(path: Path, ids) -> None:
    have = list(_read(path, {}).get("read") or [])
    seen = set(have)
    have += [i for i in ids if i not in seen]
    _write(Path(path), {"read": have[-5000:]})


def unread(msgs: list[dict], read: set, me: dict | None) -> list[dict]:
    pid = (me or {}).get("profile_id")
    return [m for m in msgs if m.get("by_pid") != pid and m["id"] not in read]


def teamview(folder: Path | None, team: dict | None, me: dict | None, read_path: Path) -> dict:
    """The Messages tab: your messages with their read state, the roster to send to, and who
    can delete what."""
    msgs = visible(folder, team, me)
    read = read_ids(read_path)
    pid = (me or {}).get("profile_id")
    names = roster(team)
    return {"messages": [{**m, "unread": m.get("by_pid") != pid and m["id"] not in read,
                          "to_names": [names.get(x, "?") for x in m.get("to") or []]} for m in msgs],
            "unread": len(unread(msgs, read, me)),
            "members": [{"profile_id": k, "name": v} for k, v in names.items() if k != pid],
            "me_pid": pid, "editor": bool(pid and pid in editors(team)),
            "member": bool(pid and pid in names)}
