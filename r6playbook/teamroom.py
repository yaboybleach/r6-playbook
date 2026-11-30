"""The squad's review tools in the Team tab: the weekly report, the film room and the practice
focus. Built on the squad's rounds (r6playbook.team.gather) and the team folder, with the same
rule as the team playbook (r6playbook.teamplay): every app writes only its own player folder.

Weekly report: one week (Monday to Sunday) of squad matches against the week before: results,
rounds won on each side, opening duels, plants and retakes, best and worst map, who opened
rounds, and how the practice focus went that week. Built on demand from the match reports,
nothing stored. The IGL can send it to the team as a message.

Film room: moments the squad wants to look at together. A moment is a clock time (when it
happened), the match, round and a note. Only that goes through Drive, never video: each
player's app finds the moment in their own recording (the recording started at its file
time less its length), so everyone watches it from their own point of view. Anyone on the
roster adds moments and comments; the author can edit or delete theirs; the IGL and backups
mark moments reviewed or remove anyone's.
- <player>/filmroom.json: {"clips": [...], "comments": [...], "marks": {clip id: mark}}

Practice focus: what the whole squad works on, set by the IGL or a backup: one measurable
habit (FOCUS_METRICS), a target and from when. Progress is measured on the squad's rounds since
then, against the 30 days before, and per player where the habit belongs to one player (who
won or lost the opening duel). Measured from the game's match reports, so it covers teammates
who don't run the app.
- <player>/focus.json (the IGL's and backups' files only): {"focus": [...]}, newest change wins.
"""
from __future__ import annotations

import json
import os
import secrets
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from .snapshot import player_dir

FILM = "filmroom.json"
FOCUS = "focus.json"
TEXT_MAX = 600
TITLE_MAX = 80
FILM_KEEP = 300
MARKS = ("reviewed", "open", "removed")
BASELINE_DAYS = 30


class TeamRoomError(ValueError):
    pass


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read(f: Path, default):
    try:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(f: Path, data) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".part")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def roster(team: dict | None) -> dict:
    return {m["profile_id"]: m.get("name") or "?" for m in (team or {}).get("members") or [] if m.get("profile_id")}


def editors(team: dict | None) -> set:
    if not team or not team.get("igl"):
        return set()
    return {team["igl"], *team.get("backups", [])}


def _check_member(team, me):
    if not me or not me.get("profile_id"):
        raise TeamRoomError("your player name isn't known yet: play a match first")
    if me["profile_id"] not in roster(team):
        raise PermissionError("you're not on the team's roster (Team tab > Roster)")


def _text(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def _dirs(folder: Path | None, team: dict | None, only: set | None = None):
    """(profile id, player folder) for the roster's players (only: just these ids)."""
    if not folder:
        return
    for pid in roster(team):
        if only is None or pid in only:
            d = Path(folder) / player_dir(pid)
            if d.is_dir():
                yield pid, d


def _ts(iso) -> float:
    try:
        return datetime.fromisoformat(str(iso)).timestamp()
    except (TypeError, ValueError):
        return 0.0


# ==== weekly report ===========================================================================

def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _rate(rs, key=lambda r: bool(r["won"])) -> dict:
    rs = [r for r in rs if r.get("won") is not None]
    won = sum(1 for r in rs if key(r))
    return {"won": won, "n": len(rs), "pct": round(100 * won / len(rs)) if rs else None}


def _week_numbers(rounds: list[dict], squad: list[dict], names: dict) -> dict:
    ms = {m["id"]: m for m in squad}
    results = [ms[i]["rep"].get("won") for i in {r["match"] for r in rounds} if i in ms]
    atk = [r for r in rounds if r["side"] == "attack"]
    dfn = [r for r in rounds if r["side"] == "defense"]
    fb = [r for r in rounds if r.get("first_blood") in ("us", "them")]
    by_map = defaultdict(list)
    for r in rounds:
        by_map[r["map"] or "Unknown"].append(r)
    maps = sorted(({"map": k, **_rate(v)} for k, v in by_map.items() if len(v) >= 3),
                  key=lambda x: (-(x["pct"] or 0), -x["n"]))
    opens = defaultdict(lambda: [0, 0])
    played = Counter()
    for r in rounds:
        for pid in r.get("squad") or []:
            played[pid] += 1
        if r.get("first_pid") and r.get("first_blood") in ("us", "them"):
            opens[r["first_pid"]][0 if r["first_blood"] == "us" else 1] += 1
    players = sorted(({"profile_id": p, "name": names.get(p, "?"), "rounds": played[p], "first_kills": opens[p][0],
                       "first_deaths": opens[p][1]} for p in played), key=lambda x: (-x["first_kills"], x["first_deaths"]))
    return {"matches": len(results), "won": sum(w is True for w in results), "lost": sum(w is False for w in results),
            "rounds": _rate(rounds), "attack": _rate(atk), "defense": _rate(dfn),
            "opening": {"won": sum(r["first_blood"] == "us" for r in fb), "n": len(fb),
                        "pct": round(100 * sum(r["first_blood"] == "us" for r in fb) / len(fb)) if fb else None},
            "plants": {"won": sum(r["planted"] for r in atk), "n": len(atk),
                       "pct": round(100 * sum(r["planted"] for r in atk) / len(atk)) if atk else None},
            "retakes": _rate([r for r in dfn if r["planted"]]),
            "best_map": maps[0] if maps else None, "worst_map": maps[-1] if len(maps) > 1 else None,
            "maps": maps, "players": players}


def weekly(g: dict, start: date | None = None, today: date | None = None, focus: list[dict] | None = None,
           film: list[dict] | None = None, calls: list[dict] | None = None) -> dict:
    """The report for the week starting `start` (a Monday; default this week), with the week
    before for comparison. g: team.gather(). calls: your play uses (playbook.uses) for the
    plays the squad called that week."""
    today = today or date.today()
    start = week_start(start or today)
    end = start + timedelta(days=7)

    def within(rs, a, b):
        return [r for r in rs if a <= _day(r.get("started")) < b]
    rounds = g["rounds"]
    weeks = sorted({week_start(_day(r.get("started"))) for r in rounds if r.get("started")}, reverse=True)
    cur = _week_numbers(within(rounds, start, end), g["squad"], g["names"])
    prev = _week_numbers(within(rounds, start - timedelta(days=7), start), g["squad"], g["names"])
    out = {"start": start.isoformat(), "end": (end - timedelta(days=1)).isoformat(), "this_week": start == week_start(today),
           "weeks": [w.isoformat() for w in weeks[:26]], "week": cur, "before": prev,
           "prev": (start - timedelta(days=7)).isoformat(), "next": (end.isoformat() if end <= today else None)}
    if focus:
        out["focus"] = [{"id": f["id"], "title": f["title"], **progress(f, rounds, g["names"], (start, end))}
                        for f in focus]
    if film is not None:
        out["film"] = [c for c in film if start <= _day(c.get("made")) < end]
    if calls is not None:
        wk = [u for u in calls if start <= _day(u.get("started") or u.get("when")) < end]
        c = defaultdict(list)
        for u in wk:
            c[u["play"]].append(u)
        out["plays"] = sorted(({"play": k, "called": len(v), "won": sum(1 for u in v if u.get("won") is True),
                                "decided": sum(1 for u in v if u.get("won") is not None)} for k, v in c.items()),
                              key=lambda x: -x["called"])[:8]
    return out


def _day(iso) -> date:
    try:
        return datetime.fromisoformat(str(iso)).date()
    except (TypeError, ValueError):
        return date.min


def report_text(w: dict, team_name: str | None = None) -> str:
    """The weekly report as a message (the IGL's "Send to team")."""
    x, b = w["week"], w["before"]
    d0 = datetime.fromisoformat(w["start"]).strftime("%d %b")
    d1 = datetime.fromisoformat(w["end"]).strftime("%d %b")

    def pct(r):
        return "–" if r.get("pct") is None else f"{r['pct']}%"

    def delta(a, c):
        if a.get("pct") is None or c.get("pct") is None:
            return ""
        d = a["pct"] - c["pct"]
        return f" ({'+' if d >= 0 else ''}{d} on the week before)" if d else ""
    lines = [f"{team_name or 'Squad'} week {d0} – {d1}: {x['matches']} matches, {x['won']} won, {x['lost']} lost."]
    if x["rounds"]["n"]:
        lines.append(f"Rounds won {pct(x['rounds'])}{delta(x['rounds'], b['rounds'])}: "
                     f"attack {pct(x['attack'])}, defense {pct(x['defense'])}.")
        lines.append(f"Opening duels won {pct(x['opening'])}{delta(x['opening'], b['opening'])}. "
                     f"Plants on attack {pct(x['plants'])}. Retakes {pct(x['retakes'])}.")
    if x["best_map"]:
        lines.append(f"Best map: {x['best_map']['map']} ({x['best_map']['pct']}% of rounds)."
                     + (f" Worst: {x['worst_map']['map']} ({x['worst_map']['pct']}%)." if x["worst_map"] else ""))
    for f in w.get("focus") or []:
        if f.get("value") is not None:
            lines.append(f"Focus, {f['title']}: {f['value']}% this week (target {f['target']}%).")
    top = [p for p in x["players"] if p["first_kills"]][:2]
    if top:
        lines.append("Opened rounds: " + ", ".join(f"{p['name']} {p['first_kills']}" for p in top) + ".")
    if w.get("impact"):
        lines.append("Impact rating: " + ", ".join(f"{p['name']} {p['impact']:.2f}" for p in w["impact"]) + ".")
    return "\n".join(lines)


# ==== film room ===============================================================================

def _film_own(folder: Path, me: dict) -> tuple[Path, dict]:
    f = Path(folder) / player_dir(me.get("profile_id"), me.get("name")) / FILM
    data = _read(f, {})
    data.setdefault("clips", [])
    data.setdefault("comments", [])
    data.setdefault("marks", {})
    data.update({"by_pid": me["profile_id"], "by": me.get("name")})
    return f, data


def add_clip(folder: Path, team: dict | None, me: dict, body: dict) -> dict:
    """A moment for the film room: {"at": epoch seconds, "match_id", "map", "round", "side",
    "title", "note"}."""
    _check_member(team, me)
    try:
        at = float(body.get("at"))
    except (TypeError, ValueError):
        raise TeamRoomError("when did it happen?") from None
    title = _text(body.get("title"), TITLE_MAX)
    if not title:
        raise TeamRoomError("give the moment a title")
    c = {"id": "f-" + secrets.token_hex(5), "at": round(at, 1), "match_id": _text(body.get("match_id"), 80),
         "map": _text(body.get("map"), 40), "round": body.get("round") if isinstance(body.get("round"), int) else None,
         "side": body.get("side") if body.get("side") in ("attack", "defense") else None,
         "title": title, "note": _text(body.get("note"), TEXT_MAX), "made": _now(),
         "by_pid": me["profile_id"], "by": me.get("name")}
    f, data = _film_own(folder, me)
    data["clips"] = (data["clips"] + [c])[-FILM_KEEP:]
    _write(f, data)
    return c


def edit_clip(folder: Path, team: dict | None, me: dict, clip_id: str, body: dict) -> dict:
    _check_member(team, me)
    f, data = _film_own(folder, me)
    c = next((x for x in data["clips"] if x["id"] == clip_id), None)
    if c is None:
        raise PermissionError("only who added a moment can change it")
    if "title" in body:
        c["title"] = _text(body["title"], TITLE_MAX) or c["title"]
    if "note" in body:
        c["note"] = _text(body["note"], TEXT_MAX)
    c["edited"] = _now()
    _write(f, data)
    return c


def delete_clip(folder: Path, team: dict | None, me: dict, clip_id: str) -> bool:
    """Your own moment is deleted; the IGL or a backup removes anyone's (a mark)."""
    _check_member(team, me)
    f, data = _film_own(folder, me)
    n = len(data["clips"])
    data["clips"] = [x for x in data["clips"] if x["id"] != clip_id]
    if len(data["clips"]) < n:
        _write(f, data)
        return True
    if me["profile_id"] in editors(team):
        mark_clip(folder, team, me, clip_id, "removed")
        return True
    raise PermissionError("only who added a moment, or the IGL, can remove it")


def mark_clip(folder: Path, team: dict | None, me: dict, clip_id: str, state: str) -> dict:
    _check_member(team, me)
    if me["profile_id"] not in editors(team):
        raise PermissionError("only the IGL or a backup IGL marks moments")
    if state not in MARKS:
        raise TeamRoomError("reviewed, open or removed")
    f, data = _film_own(folder, me)
    m = {"state": state, "by": me.get("name"), "at": _now()}
    data["marks"][clip_id] = m
    _write(f, data)
    return m


def comment_clip(folder: Path, team: dict | None, me: dict, clip_id: str, text: str) -> dict:
    _check_member(team, me)
    text = _text(text, TEXT_MAX)
    if not text:
        raise TeamRoomError("write something first")
    c = {"id": "fc-" + secrets.token_hex(5), "clip": str(clip_id), "text": text, "made": _now(),
         "by_pid": me["profile_id"], "by": me.get("name")}
    f, data = _film_own(folder, me)
    data["comments"] = (data["comments"] + [c])[-FILM_KEEP * 4:]
    _write(f, data)
    return c


def delete_comment(folder: Path, team: dict | None, me: dict, comment_id: str) -> bool:
    _check_member(team, me)
    f, data = _film_own(folder, me)
    n = len(data["comments"])
    data["comments"] = [x for x in data["comments"] if x["id"] != comment_id]
    if len(data["comments"]) == n:
        return False
    _write(f, data)
    return True


def film(folder: Path | None, team: dict | None) -> list[dict]:
    """Every moment on the roster, newest first, with its comments and the editors' latest mark
    (removed ones left out)."""
    clips, comments, marks = [], [], {}
    ed = editors(team)
    for pid, d in _dirs(folder, team):
        data = _read(d / FILM, {})
        clips += [c for c in data.get("clips") or [] if isinstance(c, dict) and c.get("by_pid") == pid]
        comments += [c for c in data.get("comments") or [] if isinstance(c, dict) and c.get("by_pid") == pid]
        if pid in ed:
            for k, m in (data.get("marks") or {}).items():
                if isinstance(m, dict) and (k not in marks or str(m.get("at")) > str(marks[k].get("at"))):
                    marks[k] = m
    by_clip = defaultdict(list)
    for c in sorted(comments, key=lambda c: c.get("made") or ""):
        by_clip[c.get("clip")].append(c)
    out = []
    for c in clips:
        m = marks.get(c["id"]) or {}
        if m.get("state") == "removed":
            continue
        out.append({**c, "state": m.get("state") or "open", "marked_by": m.get("by"), "comments": by_clip.get(c["id"], [])})
    return sorted(out, key=lambda c: c.get("made") or "", reverse=True)


# ==== practice focus ==========================================================================

FOCUS_METRICS = {
    # id: (what, which rounds count, the round's success, per player?)
    "opening": ("Win the opening duel", "rounds with a first kill", True),
    "plant": ("Plant on attack", "attack rounds", False),
    "retake": ("Win retakes after their plant", "defense rounds where they planted", False),
    "attack": ("Win attack rounds", "attack rounds", True),
    "defense": ("Win defense rounds", "defense rounds", True),
}


def _metric_rounds(metric: str, rounds: list[dict]) -> tuple[list[dict], callable]:
    if metric == "opening":
        return [r for r in rounds if r.get("first_blood") in ("us", "them")], lambda r: r["first_blood"] == "us"
    if metric == "plant":
        return [r for r in rounds if r["side"] == "attack"], lambda r: bool(r["planted"])
    if metric == "retake":
        return [r for r in rounds if r["side"] == "defense" and r["planted"] and r.get("won") is not None], \
            lambda r: bool(r["won"])
    side = "attack" if metric == "attack" else "defense"
    return [r for r in rounds if r["side"] == side and r.get("won") is not None], lambda r: bool(r["won"])


def progress(f: dict, rounds: list[dict], names: dict | None = None, window: tuple[date, date] | None = None) -> dict:
    """How a focus is going: {"value" (%), "n", "baseline" (%), "base_n", "target", "players"}.
    window: only those days (the weekly report); else from its start to its end (or today)."""
    names = names or {}
    since = _day(f.get("since"))
    until = _day(f.get("until")) if f.get("until") else date.max
    lo, hi = window or (since, until + timedelta(days=1) if until != date.max else date.max)
    lo = max(lo, since)
    rs, ok = _metric_rounds(f["metric"], rounds)
    now = [r for r in rs if lo <= _day(r.get("started")) < hi]
    base = [r for r in rs if since - timedelta(days=BASELINE_DAYS) <= _day(r.get("started")) < since]

    def pct(x):
        return round(100 * sum(1 for r in x if ok(r)) / len(x)) if x else None
    out = {"metric": f["metric"], "what": FOCUS_METRICS[f["metric"]][0], "counts": FOCUS_METRICS[f["metric"]][1],
           "target": f.get("target"), "value": pct(now), "n": len(now), "baseline": pct(base), "base_n": len(base),
           "players": []}
    if f["metric"] == "opening":            # whose duel it was
        per = defaultdict(list)
        for r in now:
            if r.get("first_pid"):
                per[r["first_pid"]].append(r)
        out["players"] = sorted(({"profile_id": p, "name": names.get(p, "?"), "value": pct(v), "n": len(v)}
                                 for p, v in per.items()), key=lambda x: -x["n"])
    elif FOCUS_METRICS[f["metric"]][2]:      # the rounds each player was in
        per = defaultdict(list)
        for r in now:
            for p in r.get("squad") or []:
                per[p].append(r)
        out["players"] = sorted(({"profile_id": p, "name": names.get(p, "?"), "value": pct(v), "n": len(v)}
                                 for p, v in per.items()), key=lambda x: -x["n"])
    return out


def set_focus(folder: Path, team: dict | None, me: dict, body: dict) -> dict:
    """Add or change a focus (IGL or backup): {"id"?, "metric", "target", "title", "note",
    "since", "until"}."""
    _check_member(team, me)
    if me["profile_id"] not in editors(team):
        raise PermissionError("only the IGL or a backup IGL sets the team's focus")
    metric = body.get("metric")
    if metric not in FOCUS_METRICS:
        raise TeamRoomError("pick what to work on")
    try:
        target = max(1, min(100, int(body.get("target"))))
    except (TypeError, ValueError):
        raise TeamRoomError("set a target (a percentage)") from None
    since = _day(body.get("since")) if body.get("since") else date.today()
    if since == date.min:
        raise TeamRoomError("from when?")
    until = _day(body.get("until")) if body.get("until") else None
    if until == date.min or (until and until < since):
        until = None
    f = Path(folder) / player_dir(me["profile_id"], me.get("name")) / FOCUS
    data = _read(f, {})
    items = [x for x in data.get("focus") or [] if isinstance(x, dict)]
    fid = str(body.get("id") or "") or "pf-" + secrets.token_hex(4)
    x = {"id": fid, "metric": metric, "target": target,
         "title": _text(body.get("title"), TITLE_MAX) or FOCUS_METRICS[metric][0],
         "note": _text(body.get("note"), TEXT_MAX), "since": since.isoformat(),
         "until": until.isoformat() if until else None, "set_by": me.get("name"), "updated": _now(), "removed": False}
    data["focus"] = [y for y in items if y.get("id") != fid] + [x]
    _write(f, data)
    return x


def remove_focus(folder: Path, team: dict | None, me: dict, focus_id: str) -> bool:
    _check_member(team, me)
    if me["profile_id"] not in editors(team):
        raise PermissionError("only the IGL or a backup IGL changes the team's focus")
    cur = next((x for x in focus(folder, team, with_removed=True) if x["id"] == focus_id), None)
    if cur is None:
        return False
    f = Path(folder) / player_dir(me["profile_id"], me.get("name")) / FOCUS
    data = _read(f, {})
    items = [x for x in data.get("focus") or [] if isinstance(x, dict) and x.get("id") != focus_id]
    data["focus"] = items + [{**cur, "removed": True, "updated": _now()}]
    _write(f, data)
    return True


def focus(folder: Path | None, team: dict | None, with_removed: bool = False) -> list[dict]:
    """The squad's focus: the IGL's and backups' entries, the newest change of each winning."""
    best: dict = {}
    for pid, d in _dirs(folder, team, editors(team)):
        for x in _read(d / FOCUS, {}).get("focus") or []:
            if isinstance(x, dict) and x.get("id") and x.get("metric") in FOCUS_METRICS:
                if x["id"] not in best or str(x.get("updated")) > str(best[x["id"]].get("updated")):
                    best[x["id"]] = x
    out = [x for x in best.values() if with_removed or not x.get("removed")]
    return sorted(out, key=lambda x: x.get("since") or "", reverse=True)
