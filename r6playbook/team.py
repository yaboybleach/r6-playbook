"""The team view (r6playbook.app Team tab): the squad's matches, weak points, lineups and players.

Data. Every player's app writes a snapshot of their stats (r6playbook.snapshot) into a shared team
folder (Google Drive): <team folder>/<player>/snapshot.json. This module reads all of them,
plus your own match reports. A match report names everyone on your team with the operator they
played each round, the round's site, first blood, kills and plant, so the squad's matches are
known from anyone's reports, even teammates who don't run the app yet. Their fights and tips
(what the app scans from a recording) come only from their own snapshot.

The roster lives in <team folder>/team.json, written only by the IGL's or the backup IGL's
app: members (by Ubisoft profile id), main or secondary, the IGL and the backups. This is a
convention between the squad's apps: anyone with edit access to the Drive folder could still
change the file by hand.

A squad match: one where at least SQUAD_MIN roster members were on your team. Copies of one
match from different players are joined by the game's own match id (the report's "id"), or
by map, start time (within JOIN_S) and players when the id differs.

Weak points use the tips' care (r6playbook.tips.compare): a situation's lost rounds against the
squad's other rounds of the same side, shrunk toward the squad's rate, shown only with at least
MIN_N rounds on each side, a gap of MIN_GAP after shrinking and SURE certainty. Fewer rounds:
"watching".
"""
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from . import profile as prof
from .tips import compare

TEAM_FILE = "team.json"
SQUAD_MIN = 2
JOIN_S = 300
MIN_N = 5
MIN_GAP = 0.10
SURE = 0.8
WATCH_N = 3
KEY_ROLES = {"attack": ("hard_breach", "intel", "support", "fragger", "soft_breach"),
             "defense": ("anchor", "roamer", "intel", "anti_gadget", "trapper")}


# ---- files ----------------------------------------------------------------------------------

def load_snapshots(folder: Path | None) -> list[dict]:
    """Every player's snapshot in the team folder (unreadable or half-written ones skipped)."""
    out = []
    if not folder or not Path(folder).is_dir():
        return out
    for f in sorted(Path(folder).glob("*/snapshot.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("app") in ("r6playbook", "r6hud"):      # "r6hud": snapshots from before the rename
            d["_folder"] = f.parent.name
            out.append(d)
    return out


def load_team(folder: Path | None) -> dict | None:
    if not folder:
        return None
    try:
        return clean_team(json.loads((Path(folder) / TEAM_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def clean_team(t: dict) -> dict:
    members, seen = [], set()
    for m in t.get("members") or []:
        pid = str(m.get("profile_id") or "").strip()
        if not pid or pid in seen:
            continue
        seen.add(pid)
        members.append({"profile_id": pid, "name": str(m.get("name") or "?")[:40], "main": bool(m.get("main", True))})
    ids = {m["profile_id"] for m in members}
    igl = t.get("igl") if t.get("igl") in ids else None
    backups = [b for b in t.get("backups") or [] if b in ids and b != igl][:2]
    return {"name": str(t.get("name") or "Our squad")[:40], "members": members, "igl": igl, "backups": backups,
            "updated": t.get("updated"), "updated_by": t.get("updated_by")}


def can_edit(team: dict | None, me: str | None) -> bool:
    """The roster and the team playbook: the IGL and the backups (anyone while there's no roster)."""
    if team is None or not team.get("igl"):
        return True
    return bool(me) and (me == team["igl"] or me in team.get("backups", []))


def save_team(folder: Path, team: dict, me: str | None) -> dict:
    if not can_edit(load_team(folder), me):
        raise PermissionError("only the IGL or a backup IGL can change the team")
    t = clean_team(team)
    t["updated"], t["updated_by"] = datetime.now().isoformat(timespec="seconds"), me
    Path(folder).mkdir(parents=True, exist_ok=True)
    tmp = Path(folder) / (TEAM_FILE + ".part")
    tmp.write_text(json.dumps(t, indent=1), encoding="utf-8")
    os.replace(tmp, Path(folder) / TEAM_FILE)
    return t


# ---- matches --------------------------------------------------------------------------------

def me_of(reps: list[dict]) -> dict | None:
    """{"profile_id", "name"} of whoever's reports these are."""
    for r in sorted(reps, key=lambda r: r.get("started") or "", reverse=True):
        m = next((p for p in r.get("team") or [] if p.get("me")), None)
        if m and m.get("profile_id"):
            return {"profile_id": m["profile_id"], "name": m.get("name")}
    return None


def _ids(rep: dict) -> frozenset:
    return frozenset(p.get("profile_id") for p in rep.get("team") or [] if p.get("profile_id"))


def join(copies: list[tuple[str, dict]]) -> list[dict]:
    """[(owner name, report)] from several players -> one entry per match:
    {"id", "map", "started", "rep" (the fullest copy), "copies": {owner: report}}."""
    out: list[dict] = []
    by_id: dict = {}
    for owner, r in sorted(copies, key=lambda c: c[1].get("started") or ""):
        m = by_id.get(r.get("id")) if r.get("id") else None
        if m is None:
            t = _ts(r)
            m = next((x for x in out if x["map"] == r.get("map") and abs(_ts(x["rep"]) - t) <= JOIN_S
                      and len(_ids(x["rep"]) & _ids(r)) >= 2), None)
        if m is None:
            m = {"id": r.get("id") or r.get("key"), "map": r.get("map"), "started": r.get("started"), "rep": r, "copies": {}}
            out.append(m)
            if r.get("id"):
                by_id[r["id"]] = m
        m["copies"][owner] = r
        if len((r.get("intel") or {}).get("rounds") or []) > len((m["rep"].get("intel") or {}).get("rounds") or []):
            m["rep"] = r
    return out


def _ts(r: dict) -> float:
    try:
        return datetime.fromisoformat(r.get("started")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def rounds_of(match: dict, roster: set) -> list[dict]:
    """The match's rounds from the fullest copy: side, won, site, plant, first blood, the squad
    members there, everyone's operator and the lineup's roles."""
    rep = match["rep"]
    me = next((p for p in rep.get("team") or [] if p.get("me")), {})
    intel = {x.get("round"): x for x in (rep.get("intel") or {}).get("rounds") or []}
    t = prof.table()
    out = []
    for r in rep.get("rounds") or []:
        n, side = r.get("round"), r.get("side")
        ops = {p.get("profile_id"): (p.get("name"), (p.get("operators") or {}).get(str(n)))
               for p in rep.get("team") or []}
        x = intel.get(n) or {}
        fb = x.get("first_blood") or {}
        roles = Counter()
        for op in r.get("team_operators") or []:
            for role in set(prof.op_roles(op, side, t)):
                roles[role] += 1
        fb_name = fb.get("target") if fb.get("by_team") == "them" else fb.get("by")
        if fb_name == "You":
            fb_name = me.get("name")
        fb_pid = next((pid for pid, (nm, _) in ops.items() if nm and nm == fb_name), None)
        out.append({"match": match["id"], "started": match.get("started"), "map": match["map"], "round": n,
                    "side": side, "won": r.get("won"),
                    "site": x.get("site"), "planted": bool(x.get("plant")), "defused": bool(x.get("defuse")),
                    "first_blood": fb.get("by_team"), "first_pid": fb_pid,
                    "squad": sorted(pid for pid in ops if pid in roster),
                    "ops": {pid: o for pid, (nm, o) in ops.items() if o}, "names": {pid: nm for pid, (nm, o) in ops.items()},
                    "roles": dict(roles)})
    return out


# ---- weak points ----------------------------------------------------------------------------

def _judge(title, evidence, advice, kind, a, b, extra=None) -> dict | None:
    """a: rounds in the situation, b: the other rounds (same side). Lost rounds are bad."""
    a = [r for r in a if r["won"] is not None]
    b = [r for r in b if r["won"] is not None]
    if len(a) < WATCH_N or not b:
        return None
    a_bad, b_bad = sum(not r["won"] for r in a), sum(not r["won"] for r in b)
    ra, rb = a_bad / len(a), b_bad / len(b)
    ma, mb, sure = compare(a_bad, len(a), b_bad, len(b))
    if ma - mb <= 0 or ra - rb < MIN_GAP / 2:
        return None
    status = "weak" if len(a) >= MIN_N and len(b) >= MIN_N and ma - mb >= MIN_GAP and sure >= SURE else "watching"
    won_a, won_b = len(a) - a_bad, len(b) - b_bad
    return {"kind": kind, "title": title, "status": status, "n": len(a), "sure": round(sure, 2),
            "rate": round(won_a / len(a), 3), "base": round(won_b / len(b), 3),
            "evidence": evidence.format(won=won_a, n=len(a), rate=_pct(won_a / len(a)), bwon=won_b, bn=len(b),
                                        brate=_pct(won_b / len(b))),
            "advice": advice, "weight": round(len(a) * (ma - mb) * sure, 2), **(extra or {})}


def _pct(x: float) -> str:
    return f"{round(100 * x)}%"


ROLE_ADVICE = {
    "hard_breach": "Agree who brings a hard breacher before the operator pick, and protect them to the wall.",
    "intel": "Bring an intel operator, or plan who drones and when so the push has fresh info.",
    "support": "Bring someone to clear utility and trade the entry.",
    "fragger": "Name an entry for the round so the first fight is taken by the player ready for it.",
    "soft_breach": "Bring a soft breacher to open lines of sight and floors.",
    "anchor": "Keep at least one player on site to the end of the round.",
    "roamer": "Play one roamer to slow the attack and buy time.",
    "anti_gadget": "Bring an anti-gadget operator (Mute, Kaid, Bandit, Wamai...) to stop the breach.",
    "trapper": "Bring traps for the entries attackers use.",
}


def weak_points(rounds: list[dict]) -> list[dict]:
    """Maps and sides, sites, and missing roles where the squad loses clearly more rounds."""
    out = []
    for side in ("attack", "defense"):
        sr = [r for r in rounds if r["side"] == side]
        for m in sorted({r["map"] for r in sr if r["map"]}):
            a = [r for r in sr if r["map"] == m]
            b = [r for r in sr if r["map"] != m]
            w = _judge(f"{m} on {side}", f"Won {{won}} of {{n}} {side} rounds on {m} ({{rate}}). "
                       f"{side.title()} on other maps: {{bwon}} of {{bn}} ({{brate}}).",
                       f"Review the {m} {side} rounds together and pick plays for it in the Playbook.",
                       "map", a, b, {"map": m, "side": side})
            if w:
                out.append(w)
        sites = Counter((r["map"], r["site"]) for r in sr if r["site"])
        for (m, site), _ in sites.items():
            a = [r for r in sr if r["map"] == m and r["site"] == site]
            b = [r for r in sr if r["map"] == m and r["site"] and r["site"] != site]
            w = _judge(f"{site} on {m} ({side})", f"Won {{won}} of {{n}} {side} rounds on this site ({{rate}}). "
                       f"Other {m} sites: {{bwon}} of {{bn}} ({{brate}}).",
                       "Set a plan for this site in the Playbook and check what keeps going wrong in the replays.",
                       "site", a, b, {"map": m, "side": side, "site": site})
            if w:
                out.append(w)
        for role in KEY_ROLES[side]:
            name = prof.role_name(side, role) or role
            a = [r for r in sr if not r["roles"].get(role)]
            b = [r for r in sr if r["roles"].get(role)]
            art = "an" if name[0].lower() in "aeiou" else "a"
            w = _judge(f"No {name.lower()} on {side}", f"Without {art} {name.lower()} the team won {{won}} of {{n}} "
                       f"{side} rounds ({{rate}}). With one: {{bwon}} of {{bn}} ({{brate}}).",
                       ROLE_ADVICE.get(role, ""), "role", a, b, {"side": side, "role": role,
                                                                  "missing_share": round(len(a) / max(1, len(sr)), 3)})
            if w:
                out.append(w)
    return sorted(out, key=lambda w: (w["status"] != "weak", -w["weight"]))


def patterns(rounds: list[dict]) -> dict:
    """Numbers for the round patterns card."""
    def rate(rs):
        rs = [r for r in rs if r["won"] is not None]
        return {"won": sum(bool(r["won"]) for r in rs), "n": len(rs)}
    fb = [r for r in rounds if r["first_blood"] in ("us", "them")]
    atk = [r for r in rounds if r["side"] == "attack"]
    dfn = [r for r in rounds if r["side"] == "defense"]
    return {"first_blood_ours": {"won": sum(r["first_blood"] == "us" for r in fb), "n": len(fb)},
            "after_first_blood": rate([r for r in fb if r["first_blood"] == "us"]),
            "after_first_death": rate([r for r in fb if r["first_blood"] == "them"]),
            "plants": {"won": sum(r["planted"] for r in atk), "n": len(atk)},
            "after_plant": rate([r for r in atk if r["planted"]]),
            "retakes": rate([r for r in dfn if r["planted"]]),
            "attack": rate(atk), "defense": rate(dfn)}


# ---- players, lineups, habits ---------------------------------------------------------------

def lineups(matches: list[dict], rounds: list[dict], names: dict) -> list[dict]:
    by = defaultdict(list)
    for r in rounds:
        by[tuple(r["squad"])].append(r)
    res = {m["id"]: m for m in matches}
    out = []
    for key, rs in by.items():
        ms = {r["match"] for r in rs}
        won = [res[m]["rep"].get("won") for m in ms]
        out.append({"players": [names.get(p, "?") for p in key], "ids": list(key), "matches": len(ms),
                    "match_won": sum(w is True for w in won), "match_lost": sum(w is False for w in won),
                    "rounds": len(rs), "rounds_won": sum(bool(r["won"]) for r in rs)})
    return sorted(out, key=lambda x: -x["rounds"])


def player_stats(pid: str, rounds: list[dict], snap: dict | None, name: str | None = None) -> dict:
    mine = [r for r in rounds if pid in r["squad"]]
    ops = {s: Counter(r["ops"].get(pid) for r in mine if r["side"] == s and r["ops"].get(pid)) for s in ("attack", "defense")}
    fake = {s: {"rounds": [{"side": s, "my_operator": o} for o, k in ops[s].items() for _ in range(k)]} for s in ops}
    detected = prof.detect([fake["attack"], fake["defense"]])
    roles = ((snap or {}).get("profile") or {}).get("names") or {s: prof.role_name(s, detected[s]["role"]) for s in ("attack", "defense")}
    opened = [r for r in mine if r["first_pid"] == pid]
    return {"profile_id": pid, "name": (snap or {}).get("player") or name, "rounds": len(mine),
            "won": sum(bool(r["won"]) for r in mine), "roles": roles,
            "team_role": (((snap or {}).get("profile") or {}).get("effective") or {}).get("team"),
            "operators": {s: [{"name": o, "rounds": k} for o, k in ops[s].most_common(5)] for s in ops},
            "first_kills": sum(r["first_blood"] == "us" for r in opened),
            "first_deaths": sum(r["first_blood"] == "them" for r in opened),
            "snapshot": (snap or {}).get("made"),
            "tips": [{"title": t.get("title"), "evidence": t.get("evidence"), "role": t.get("role")}
                     for t in ((snap or {}).get("tips") or {}).get("tips") or []]}


def shared_habits(snaps: dict) -> list[dict]:
    """Tip kinds (r6playbook.tips) shown for two or more players: {snapshot owner pid: snapshot}."""
    from . import tips as tipmod
    have = defaultdict(list)
    for pid, s in snaps.items():
        fights = s.get("fights") or []
        if not fights:
            continue
        eff = ((s.get("profile") or {}).get("effective")) or None
        for t in tipmod.find_tips(fights, eff):
            if t.status == "tip" and not t.id.startswith(("room:", "off_role:")):
                have[t.id].append({"player": s.get("player"), "rate": round(t.rate, 3), "base": round(t.base, 3),
                                   "n": t.n, "title": t.title})
    out = [{"id": k, "title": v[0]["title"], "players": v} for k, v in have.items() if len(v) >= 2]
    return sorted(out, key=lambda x: -len(x["players"]))


# ---- the view -------------------------------------------------------------------------------

def gather(folder: Path | None, own_reps: list[dict], my_name: str | None = None) -> dict:
    """The squad's matches and rounds, as the Team tab, the weekly report and the practice
    focus all read them: {"squad", "rounds", "names", "team", "me", "roster", ...}."""
    v = view(folder, own_reps, my_name, _raw=True)
    return v


def candidates(seen: Counter, names: dict, known: set, latest: dict | None, me: dict | None) -> list[dict]:
    """Players the Roster window offers.
    - Known players (you, the roster, players who joined the team folder) come with their count of
      matches together.
    - Anyone else only appears if they were on your team in your latest match, under the name they
      had there, with no count and nothing linking them to other matches (Siege's no-backtracking
      rule)."""
    my_id = (me or {}).get("profile_id")
    out = [{"profile_id": p, "name": names.get(p, "?"), "matches": seen.get(p, 0), "me": p == my_id, "known": True}
           for p in sorted(known, key=lambda p: -seen.get(p, 0)) if p]
    for p in ((latest or {}).get("rep") or {}).get("team") or []:
        pid = p.get("profile_id")
        if pid and pid not in known:
            out.append({"profile_id": pid, "name": p.get("name") or "?", "matches": None, "me": False, "known": False})
    return out[:20]


def view(folder: Path | None, own_reps: list[dict], my_name: str | None = None, _raw: bool = False) -> dict:
    """Everything the Team tab shows. Names: a player's own name on the team (their snapshot,
    or my_name for you), else the roster's, else the in-game name of the latest match (which
    streamer mode changes every match)."""
    snaps = load_snapshots(folder)
    team = load_team(folder)
    me = me_of(own_reps)
    if me and my_name:
        me = {**me, "name": my_name}
    copies = [("me", r) for r in own_reps]
    snap_by_pid = {}
    for s in snaps:
        owner = me_of(s.get("replays") or [])
        if owner:
            snap_by_pid[owner["profile_id"]] = s
            if me and owner["profile_id"] == me["profile_id"]:
                continue                      # your own snapshot: your reports are read directly
        copies += [(s.get("player") or s["_folder"], r) for r in s.get("replays") or []]
    matches = join(copies)
    # who you play with. Siege's privacy rules (custom names, private mode): a player is followed
    # across matches only if they're you, on the roster, or shared their stats in the team folder
    # (they joined). Anyone else is only ever shown as they were named in one match.
    seen = Counter()
    names = {}
    for m in matches:
        for p in m["rep"].get("team") or []:
            if p.get("profile_id"):
                seen[p["profile_id"]] += 1
                names[p["profile_id"]] = p.get("name") or names.get(p["profile_id"], "?")
    latest = max(matches, key=lambda m: m["rep"].get("started") or "", default=None)
    if team and team["members"]:
        roster = {m["profile_id"] for m in team["members"]}
        # Siege's rules: a player shows by their in-game name (a custom name too); the roster's name
        # only for someone who isn't in any match yet
        for m in team["members"]:
            if m.get("name") and m["name"] != "?":
                names.setdefault(m["profile_id"], m["name"])
    else:
        roster = set(snap_by_pid) | ({me["profile_id"]} if me else set())
    for pid, s in snap_by_pid.items():
        if s.get("player"):
            names.setdefault(pid, s["player"])
    if me and my_name:
        names[me["profile_id"]] = my_name
    squad = [m for m in matches if len(_ids(m["rep"]) & roster) >= min(SQUAD_MIN, max(1, len(roster)))]
    rounds = [r for m in squad for r in rounds_of(m, roster)]
    if _raw:
        return {"squad": squad, "rounds": rounds, "names": names, "team": team, "me": me, "roster": roster}
    results = [m["rep"].get("won") for m in squad]
    members = (team or {}).get("members") or [{"profile_id": p, "name": names.get(p, "?"), "main": True} for p in roster]
    players = []
    for m in members:
        st = player_stats(m["profile_id"], rounds, snap_by_pid.get(m["profile_id"]), names.get(m["profile_id"]))
        st["name"] = names.get(m["profile_id"]) or st["name"]
        st.update({"main": m["main"], "igl": bool(team and team.get("igl") == m["profile_id"]),
                   "backup": bool(team and m["profile_id"] in team.get("backups", [])),
                   "me": bool(me and me["profile_id"] == m["profile_id"]), "has_app": m["profile_id"] in snap_by_pid})
        st["name"] = st["name"] or m["name"]
        players.append(st)
    players.sort(key=lambda p: (not p["igl"], not p["backup"], not p["main"], -p["rounds"]))
    maps = defaultdict(lambda: {"attack": [0, 0], "defense": [0, 0]})
    for r in rounds:
        if r["won"] is not None and r["side"] in ("attack", "defense"):
            maps[r["map"]][r["side"]][0] += bool(r["won"])
            maps[r["map"]][r["side"]][1] += 1
    return {
        "folder": str(folder) if folder else None, "folder_ok": bool(folder and Path(folder).is_dir()),
        "team": team, "me": me, "can_edit": can_edit(team, (me or {}).get("profile_id")),
        "snapshots": [{"player": s.get("player"), "made": s.get("made"), "folder": s["_folder"]} for s in snaps],
        "record": {"matches": len(squad), "won": sum(w is True for w in results), "lost": sum(w is False for w in results),
                   "rounds": len([r for r in rounds if r["won"] is not None]), "rounds_won": sum(bool(r["won"]) for r in rounds)},
        "weak": weak_points(rounds),
        "patterns": patterns(rounds),
        "maps": sorted(({"map": k or "Unknown", "attack": v["attack"], "defense": v["defense"]} for k, v in maps.items()),
                       key=lambda x: -(x["attack"][1] + x["defense"][1])),
        "lineups": lineups(squad, rounds, names)[:8],
        "players": players,
        "habits": shared_habits({p: s for p, s in snap_by_pid.items() if p in roster}),
        "candidates": candidates(seen, names, roster | set(snap_by_pid) | ({me["profile_id"]} if me else set()),
                                 latest, me),
    }
