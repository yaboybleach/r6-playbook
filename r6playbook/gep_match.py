"""Matches from Siege's game events (Overwolf GEP), as the desktop shell logs them (desktop/src/gep.ts).

Each finished match in a log becomes a record in the shape r6playbook.replays keeps for Siege's
replay files (rounds, who won, sides, operators, your team, round intel with the kill feed), so the
match pages, the stats and the scan's corrections (r6playbook.dissect.correct_events) work as they do
for replay files. Records are marked "source": "gep" and stored in the same folder as
Match-<start>-gep.json. Where Siege's replay file for the same match is there too, it wins
(r6playbook.replays.stored), being the fuller of the two.

What the events showed in the first logged matches (docs/plan_ow_electron.md, phase 2):
- your kills and deaths: count the `kill` and `death` events (they equal the scoreboard). The kill
  feed (match_info/kill_feed) misses entries and credits some of your kills to a teammate, so it's
  used for the names and headshots around those events and for other players' kills;
- the roster shows the operator being picked as NONE and its role follows the pick: a round's
  values are the last ones before roundEnd;
- in the lobby Siege still reports the last match's score and map: only what comes between
  match_start and match_end counts.

The same rules as the replay files: your teammates by name, enemies only as their operator
("Enemy Thorn"); other players' ids and stats aren't kept.

Times: each intel event has `epoch` (s) and, when a recording of the match is known (the shell's
recording-start note and the video's .json), `video_s`: its time in that video.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path

from .paths import data as _data

SOURCE = "gep"
QUEUES = {"RANKED_SOLO_DUO": "Ranked Solo/Duo", "RANKED_FLEX": "Ranked Flex", "RANKED": "Ranked",
          "UNRANKED": "Unranked", "QUICK MATCH": "Quick Match", "QUICK_MATCH": "Quick Match",
          "STANDARD": "Standard", "ARCADE": "Arcade"}
MODES = {"BOMB": "Bomb", "HOSTAGE": "Hostage", "SECURE_AREA": "Secure Area", "SECURE AREA": "Secure Area"}
NEAR_S = 2.0                    # a kill/death event and its kill feed line arrive within this


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().upper()


def _key(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", _ascii(s))


_OPS: dict | None = None


def operator_name(raw: str | None) -> str | None:
    """'JAGER' -> 'Jäger' (operators.json), else title case. None for no pick (NONE, empty)."""
    global _OPS
    if not raw or raw.upper() in ("NONE", "UNKNOWN"):
        return None
    if _OPS is None:
        from .operators import load
        d = load()
        _OPS = {}
        for side in ("attackers", "defenders"):
            for k, v in d.get(side, {}).items():
                _OPS[_key(k)] = v["name"]
                _OPS[_key(v["name"])] = v["name"]
    return _OPS.get(_key(raw)) or raw.replace("_", " ").title()


def map_name(raw: str | None) -> str | None:
    """'OUTBACK' -> 'Outback', 'NIGHTHAVEN_LABS' -> 'Nighthaven Labs' (the names the app uses)."""
    if not raw:
        return None
    from .replays import MAP_IDS
    names = sorted(set(MAP_IDS.values()), key=len)
    k = _key(raw)
    for n in names:
        if _key(n) == k:
            return n
    for n in names:                         # 'KAFE' -> 'Kafe Dostoyevsky'
        if _key(n).startswith(k) or k.startswith(_key(n)):
            return n
    return raw.replace("_", " ").title()


def _parse(v):
    if isinstance(v, str) and v[:1] in "{[":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _epoch(t: str) -> float:
    return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()


def _local(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch)


def read_log(path: Path) -> list[dict]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def _recordings(recs: list[dict]) -> list[tuple[float, str]]:
    """(start epoch s, video path) of the recordings the shell started during this log."""
    out = []
    for r in recs:
        if r.get("type") == "note" and r.get("key") == "recording-start" and isinstance(r.get("value"), dict):
            v = r["value"]
            base = v.get("file")
            if not base:
                continue
            start = (v.get("epoch") or 0) / 1000
            # the recording's notes: in <data>/recordings (the shell's recorder), or beside the
            # video (recordings made before 2026-12-04)
            side = _data("recordings") / (Path(base).name + ".json")
            if not side.exists():
                side = Path(base + ".json")
            if side.exists():           # the recorder's own start time is the exact one
                try:
                    start = (json.loads(side.read_text(encoding="utf-8")).get("start_epoch") or start * 1000) / 1000
                except (OSError, ValueError):
                    pass
            out.append((start, base + ".mp4"))
    return out


class _Match:
    def __init__(self, start: float):
        self.start = start
        self.end: float | None = None
        self.mode: dict = {}
        self.map: str | None = None
        self.match_id: str | None = None
        self.roster: dict[str, dict] = {}
        self.rounds: list[dict] = []
        self.feed: list[dict] = []          # (epoch, attacker, victim, headshot)
        self.mine: list[dict] = []          # kill / death events of the local player
        self.objective: list[dict] = []     # plant / defuse
        self.score: dict | None = None
        self.outcome: str | None = None

    def local(self) -> dict | None:
        return next((p for p in self.roster.values() if p.get("is_local")), None)

    def round_at(self, epoch: float) -> dict | None:
        for r in reversed(self.rounds):
            if r["start"] <= epoch:
                return r
        return None


def _new_round(at: float, number: int | None, rounds: list[dict]) -> dict:
    """A round, numbered by Siege (match/number) when that's ahead of the count, so a round the
    log missed (events switched on late) leaves a gap instead of shifting every round after it."""
    last = rounds[-1]["n"] if rounds else 0
    n = number if number and number > last else last + 1
    return {"n": n, "start": at, "end": None, "outcome": None, "score": None, "snap": {}}


def matches(recs: list[dict]) -> list[_Match]:
    """The finished matches in a log (match_start ... match_end)."""
    out, m = [], None
    number = None                           # Siege's own round number (match/number)
    pre_round = None                        # a roundStart just before match_start (the catch-up
                                            # burst when events are switched on mid-load)
    pending: dict = {}                      # match info sent while the next match loads
    for r in recs:
        t, k, v = r.get("type"), r.get("key"), _parse(r.get("value"))
        try:
            at = _epoch(r["t"])
        except (KeyError, ValueError):
            continue
        if t == "info" and k == "number" and isinstance(v, (int, str)) and str(v).isdigit():
            number = int(v)
        if t == "event" and k == "match_start":
            m = _Match(at)
            m.mode = pending.get("game_mode") or {}
            m.map = pending.get("map_id")
            m.match_id = pending.get("match_id")
            pending = {}
            if pre_round is not None and at - pre_round[0] <= 5:
                m.rounds.append(_new_round(pre_round[0], pre_round[1], m.rounds))
            pre_round = None
            continue
        if m is None and t == "event" and k == "roundStart":
            pre_round = (at, number)
            continue
        if m is None:
            # lobby: Siege repeats the last match's values; what comes after "loading" is the next one's
            if t == "info" and k == "phase":
                pending = {} if v == "loading" else pending
                pending["_loading"] = v == "loading" or pending.get("_loading", False)
            elif t == "info" and pending.get("_loading") and k in ("game_mode", "map_id", "match_id") and v:
                pending[k] = v
            continue
        if t == "event":
            if k == "match_end":
                m.end = at
                out.append(m)
                m = None
            elif k == "roundStart":
                m.rounds.append(_new_round(at, number, m.rounds))
            elif k == "roundOutcome" and m.rounds:
                m.rounds[-1]["outcome"] = v
            elif k == "roundEnd" and m.rounds:
                m.rounds[-1]["end"] = at
                m.rounds[-1]["snap"] = {pk: dict(p) for pk, p in m.roster.items()}
            elif k == "matchOutcome":
                m.outcome = v
            elif k == "kill_feed" and isinstance(v, dict):
                m.feed.append({"epoch": at, "attacker": v.get("attacker"), "victim": v.get("victim"),
                               "headshot": bool(v.get("headshot"))})
            elif k in ("kill", "death"):
                m.mine.append({"epoch": at, "type": k})
            elif r.get("feature") == "defuser":
                kind = "plant" if "plant" in str(k).lower() else "defuse" if re.search(r"disa|defus", str(k), re.I) else None
                if kind:
                    m.objective.append({"epoch": at, "type": kind})
        elif t == "info":
            if k == "game_mode" and isinstance(v, dict) and v.get("mode_name"):
                m.mode = v
            elif k == "map_id" and v:
                m.map = v
            elif k == "match_id" and v:
                m.match_id = v
            elif k == "score" and isinstance(v, dict):
                m.score = v
                if m.rounds:                # it comes with the round's end, a moment before or after
                    last = m.rounds[-1]
                    if last["end"] is None or at - last["end"] <= 3:
                        last["score"] = v
            elif str(k).startswith("roster_"):
                if isinstance(v, dict) and v.get("player"):
                    m.roster[k] = v
                elif v in ({}, "{}", None, ""):
                    pass                    # a slot emptied (the end screen): keep who was there
    return out


def _who(m: _Match, snap: dict) -> dict[str, dict]:
    """name -> {"team": "us"/"them", "op", "me", "label"} for one round (the replay files' labels)."""
    me = m.local() or {}
    ours = me.get("team")
    out = {}
    for p in snap.values():
        name = p.get("player")
        if not name:
            continue
        us = p.get("team") == ours
        mine = bool(p.get("is_local"))
        op = operator_name(p.get("operator"))
        out[name] = {"team": "us" if us else "them", "op": op or "?", "me": mine,
                     "label": "You" if mine else name if us else f"Enemy {op}" if op else "Enemy"}
    return out


def _person(who: dict, name: str | None) -> tuple[str, str | None]:
    w = who.get(name or "")
    return ("Someone", None) if w is None else (w["label"], w["team"])


def _victim_key(name: str | None) -> str | None:
    """Who died, for "a player dies once a round": the player, not the label (two enemies can both
    be just "Enemy")."""
    return name or None


def _side(role: str | None) -> str | None:
    return {"attacker": "attack", "defender": "defense"}.get((role or "").lower())


def to_record(m: _Match, log_path: Path | None = None, recordings: list[tuple[float, str]] = (),
              season: str | None = None) -> dict:
    me = m.local() or {}
    my_name = me.get("player")
    ours_blue = (me.get("team") or "Blue").lower() == "blue"      # the events' score: you are "blue"
    video = None
    for start, path in sorted(recordings):
        if start <= m.start + 30:           # started by match_start itself: a few seconds after it
            video = (start, path)

    def vs(epoch: float) -> float | None:
        return None if video is None else round(epoch - video[0], 2)

    def score_pair(s: dict | None) -> list[int] | None:
        if not isinstance(s, dict):
            return None
        try:
            b, o = int(s.get("blue")), int(s.get("orange"))
        except (TypeError, ValueError):
            return None
        return [b, o] if ours_blue else [o, b]

    rounds, intel_rounds, team = [], [], {}
    before = [0, 0]
    for r in m.rounds:
        n = r["n"]
        snap = r["snap"] or m.roster
        who = _who(m, snap)
        loc = next((p for p in snap.values() if p.get("is_local")), {})
        after = score_pair(r["score"])
        won = {"victory": True, "defeat": False}.get(str(r["outcome"]).lower())
        side = _side(loc.get("role"))
        our_ops = [w["op"] for w in who.values() if w["team"] == "us" and w["op"] != "?"]
        their_ops = [w["op"] for w in who.values() if w["team"] == "them" and w["op"] != "?"]
        rounds.append({"round": n, "score_before": list(before), "score_after": after, "won": won, "side": side,
                       "my_operator": operator_name(loc.get("operator")),
                       "team_operators": our_ops, "enemy_operators": their_ops})
        if after:
            before = after
        for p in snap.values():                 # your team, kept by name; enemies are never stored
            if p.get("team") != me.get("team") or not p.get("player"):
                continue
            e = team.setdefault(p["player"], {"name": p["player"], "profile_id": p.get("player_id"),
                                              "me": bool(p.get("is_local")), "operators": {}})
            op = operator_name(p.get("operator"))
            if op:
                e["operators"][str(n)] = op

        # the round's events
        end = r["end"] or m.end or r["start"]
        in_round = lambda x: r["start"] <= x["epoch"] <= end + 1  # noqa: E731
        feed = [f for f in m.feed if in_round(f)]
        used = set()
        events = []

        def near(kind_ok, epoch):
            best = None
            for i, f in enumerate(feed):
                if i in used or not kind_ok(f) or abs(f["epoch"] - epoch) > NEAR_S:
                    continue
                if best is None or abs(f["epoch"] - epoch) < abs(feed[best]["epoch"] - epoch):
                    best = i
            return best

        for x in (y for y in m.mine if in_round(y)):
            if x["type"] == "kill":
                i = near(lambda f: f["victim"] != my_name, x["epoch"])
                f = feed[i] if i is not None else None
                if i is not None:
                    used.add(i)
                target, tteam = _person(who, f["victim"]) if f else ("Someone", "them")
                events.append({"_victim": _victim_key(f["victim"]) if f else None,
                               "epoch": x["epoch"], "type": "kill", "by": "You", "by_team": "us",
                               "target": target, "target_team": tteam or "them",
                               "headshot": bool(f and f["headshot"])})   # the line matched to your kill
            else:
                i = near(lambda f: f["victim"] == my_name, x["epoch"])
                f = feed[i] if i is not None else None
                if i is not None:
                    used.add(i)
                by, bteam = _person(who, f["attacker"]) if f else (None, None)
                events.append({"_victim": my_name, "epoch": x["epoch"], "type": "kill" if f else "death",
                               "by": by, "by_team": bteam,
                               "target": "You", "target_team": "us",
                               "headshot": bool(f and f["headshot"]) if f else None})
        for i, f in enumerate(feed):            # everyone else's kills
            if i in used or f["attacker"] == my_name or f["victim"] == my_name:
                continue
            by, bteam = _person(who, f["attacker"])
            target, tteam = _person(who, f["victim"])
            events.append({"_victim": _victim_key(f["victim"]), "epoch": f["epoch"], "type": "kill", "by": by,
                           "by_team": bteam, "target": target,
                           "target_team": tteam, "headshot": f["headshot"]})
        for o in (y for y in m.objective if in_round(y)):
            events.append({"_victim": None, "epoch": o["epoch"], "type": o["type"], "by": None, "by_team": None, "target": None,
                           "target_team": None, "headshot": None})
        events.sort(key=lambda e: e["epoch"])
        dead, kept = set(), []
        for e in events:                        # a player dies once a round
            v = e.pop("_victim")
            if e["type"] in ("kill", "death") and v:
                if v in dead:
                    continue
                dead.add(v)
            e.update({"t": None, "clock": None, "video_s": vs(e["epoch"]), "epoch": round(e["epoch"], 3),
                      "by_me": e["by"] == "You", "on_me": e["target"] == "You"})
            kept.append(e)
        kills = [e for e in kept if e["type"] == "kill"]
        first = kills[0] if kills else None
        intel_rounds.append({
            "round": n, "site": None, "role": (loc.get("role") or "").lower() or None, "won": won,
            "win_condition": None,
            "first_blood": None if first is None else {"by": first["by"], "by_team": first["by_team"],
                                                       "target": first["target"], "t": None,
                                                       "video_s": first["video_s"]},
            "me": {"kills": sum(e["by_me"] for e in kills),
                   "died": any(e["on_me"] for e in kept if e["type"] in ("kill", "death")),
                   "headshots": sum(e["by_me"] and bool(e["headshot"]) for e in kills),
                   "score": None, "assists": None},
            "plant": next((e for e in kept if e["type"] == "plant"), None),
            "defuse": next((e for e in kept if e["type"] == "defuse"), None),
            "events": kept, "start_epoch": round(r["start"], 3), "end_epoch": round(end, 3)})

    final = score_pair(m.score) or (rounds[-1]["score_after"] if rounds else None) or [0, 0]
    won = {"victory": True, "defeat": False}.get(str(m.outcome).lower())
    if won is None and final[0] != final[1]:
        won = final[0] > final[1]
    team_stats = [{"name": "You" if p.get("is_local") else p["player"], "me": bool(p.get("is_local")),
                   "kills": p.get("kills"), "deaths": p.get("deaths"), "assists": p.get("assists"),
                   "headshots": None, "headshotPercentage": None, "dbnos": None}
                  for p in m.roster.values() if p.get("team") == me.get("team") and p.get("player")]
    playlist = (m.mode.get("playlist") or "").strip()
    queue = QUEUES.get(playlist.upper())
    started = _local(m.start)
    return {"key": f"Match-{started.strftime('%Y-%m-%d_%H-%M-%S')}-{SOURCE}", "id": m.match_id,
            "source": SOURCE, "started": started.isoformat(timespec="seconds"),
            "ended": _local(m.end or m.start).isoformat(timespec="seconds"),
            "version": None, "map_id": None, "map": map_name(m.map),
            "match_type": queue or (playlist.title() or "New queue"), "queue_known": queue is not None,
            "match_type_id": None, "playlist": playlist or None, "queue_key": f"{SOURCE}:{playlist}",
            "rounds_per_match": None, "season": season,
            "mode": MODES.get((m.mode.get("mode_name") or "").upper(), (m.mode.get("mode_name") or "?").title()),
            "rounds": rounds, "final": final, "won": won,
            "team": sorted(team.values(), key=lambda p: (not p["me"], p["name"].lower())),
            "intel": {"rounds": intel_rounds, "team_stats": team_stats, "version": None},
            "game_events": str(log_path) if log_path else None,
            "video": video[1] if video else None}


def import_logs(folder: Path | None = None, store: Path | None = None, log=print) -> list[dict]:
    """Every finished match in the shell's game event logs -> the replay store (new or changed
    ones only). Returns the records written."""
    from . import replays
    folder = Path(folder) if folder else _data("gep")
    store = Path(store) if store else replays.STORE
    if not folder.exists():
        return []
    known = [m for m in replays.stored(store) if m.get("source") != SOURCE]
    season = known[-1].get("season") if known else None
    out = []
    for f in sorted(folder.glob("*.jsonl")):
        try:
            recs = read_log(f)
        except OSError:
            continue
        recordings = _recordings(recs)
        for m in matches(recs):
            if not m.rounds:
                continue
            rec = to_record(m, f, recordings, season)
            path = store / f"{rec['key']}.json"
            text = json.dumps(rec, indent=1)
            try:
                if path.exists() and path.read_text(encoding="utf-8") == text:
                    continue
                store.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            except OSError as e:
                log(f"game events: couldn't save {path.name}: {e}")
                continue
            out.append(rec)
    if out:
        log(f"game events: {len(out)} match{'es' if len(out) != 1 else ''} from Siege's events")
    return out
