"""The playbook: plays you pick from and add to, call before a round, and the record of how each
one went, so the app can tell you which plays to call where.

- Plays: starter plays (r6playbook/data/starter_plays.json, generic, any map) and your own. Each has a
  side (attack / defense / any), a map and site ("" = any), a kind (the strategy kinds of
  r6playbook.strategy), a short summary, steps, and voice names. Kept in out/playbook.json.
- Calls: a click in the app's Playbook tab stores the play and the time (out/play_calls.json).
  The call belongs to the round being played or about to start: the first round that ends after
  it, from Siege's own match replay (each round's .rec file is written as the round ends). So a
  call is judged once the match report is read, recorded or not.
- Voice is the backup: in a round with no click, saying a play's name with a call ("let's run
  Fast Hit") in prep or the first ROUND_START_S of the round counts (from the mic transcript of a
  recorded match). A click always wins over voice.
- Score per round (weighted): won = 1; on attack, a lost round where you planted = PLANT_CREDIT;
  otherwise 0.
- Recommendations: a play's record on a map and side (and site) against your usual score there,
  shrunk toward it (PRIOR rounds' worth), so a couple of lucky rounds can't make a pick. A play is
  "recommended" after MIN_USES rounds when it's clearly better (SURE), "avoid" when clearly worse.

Nothing leaves this PC.
"""
from __future__ import annotations

import json
import math
import re
import secrets
import threading
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STARTERS = Path(__file__).resolve().parent / "data" / "starter_plays.json"
TERMS = Path(__file__).resolve().parent / "data" / "strategy_terms.json"
from .paths import data as _data
STORE = _data("playbook.json")
CALLS = _data("play_calls.json")

SIDES = ("attack", "defense", "any")
KINDS = ("site / hit", "setup / hold", "tempo", "rotate / retake", "plant / defuse", "utility", "role",
         "together / numbers", "pick / ban")
PLANT_CREDIT = 0.5       # a lost attack round with the bomb planted
PRE_MATCH_S = 15 * 60    # a click this long before a match's first round counts for round 1
ROUND_START_S = 30       # voice: prep, or this long into the round
MIN_USES = 5             # rounds before a play is judged
PRIOR = 4                # shrinking: worth this many rounds at your usual score
SURE = 0.75              # how sure a play really is better (or worse) than usual
MIN_GAP = 0.05           # and by at least this much, after shrinking
LIMITS = {"name": 60, "summary": 400, "step": 160, "steps": 8, "alias": 40, "aliases": 6, "site": 80}

_lock = threading.Lock()


class PlaybookError(ValueError):
    pass


# ---- plays --------------------------------------------------------------------------------

def _read(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def starters() -> list[dict]:
    return [{**p, "map": p.get("map", ""), "site": p.get("site", ""), "origin": "starter", "hidden": False}
            for p in _read(STARTERS, {"plays": []})["plays"]]


def load(store: Path = STORE) -> list[dict]:
    """Every play, starters first. Starter plays you haven't got yet (added in a later version)
    join your playbook; ones you edited or hid stay as you left them."""
    with _lock:
        data = _read(store, None)
        if data is None:
            data = {"version": 1, "plays": []}
        have = {p["id"] for p in data["plays"]}
        new = [p for p in starters() if p["id"] not in have and p["id"] not in data.get("removed", [])]
        if new or not Path(store).exists():
            data["plays"] = new + data["plays"]
            _write(store, data)
        return data["plays"]


def _clean_text(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def clean_play(p: dict, maps: list[str] | None = None) -> dict:
    """A play as stored, or PlaybookError for one that can't be saved."""
    from .callouts import MAP_NAMES
    name = _clean_text(p.get("name"), LIMITS["name"])
    if not name:
        raise PlaybookError("a play needs a name")
    side = p.get("side") or "any"
    if side not in SIDES:
        raise PlaybookError("side must be attack, defense or any")
    mp = _clean_text(p.get("map"), 40)
    if mp and mp not in (maps or MAP_NAMES):
        raise PlaybookError(f"unknown map: {mp}")
    kind = p.get("kind") or "site / hit"
    if kind not in KINDS:
        raise PlaybookError(f"unknown kind: {kind}")
    steps = p.get("steps") or []
    if isinstance(steps, str):
        steps = steps.splitlines()
    aliases = p.get("aliases") or []
    if isinstance(aliases, str):
        aliases = aliases.split(",")
    return {"id": str(p.get("id") or ""), "name": name, "side": side, "map": mp,
            "site": _clean_text(p.get("site"), LIMITS["site"]) if mp else "",
            "kind": kind, "summary": _clean_text(p.get("summary"), LIMITS["summary"]),
            "steps": [s for s in (_clean_text(x, LIMITS["step"]) for x in steps) if s][:LIMITS["steps"]],
            "aliases": [a for a in (_clean_text(x, LIMITS["alias"]).lower() for x in aliases) if a][:LIMITS["aliases"]],
            "operators": [o for o in (_clean_text(x, 24) for x in (p.get("operators") or [])) if o][:8],
            "source": _clean_source(p.get("source")),
            "hidden": bool(p.get("hidden"))}


def _clean_source(s) -> dict | None:
    """Where a play came from (r6playbook.inbox): a guide's title and link."""
    if not isinstance(s, dict):
        return None
    url = str(s.get("url") or "").strip()
    url = url if re.match(r"^https?://\S+$", url) and len(url) <= 500 else None
    title = _clean_text(s.get("title"), 120) or None
    return {"title": title, "url": url} if (title or url) else None


def save(play: dict, store: Path = STORE) -> dict:
    """Add a play (no id) or change one. A starter you change stays a starter (by id)."""
    load(store)
    p = clean_play(play)
    with _lock:
        data = _read(store, {"version": 1, "plays": []})
        old = next((x for x in data["plays"] if x["id"] == p["id"]), None) if p["id"] else None
        if p["id"] and old is None:
            raise PlaybookError("no such play")
        if old is None:
            p["id"] = "p-" + secrets.token_hex(4)
            p["origin"] = "mine"
            p["created"] = datetime.now().isoformat(timespec="seconds")
            data["plays"].append(p)
        else:
            keep = {k for k in ("operators", "source") if k not in play}      # an older editor didn't send them
            old.update({k: v for k, v in p.items() if k != "id" and k not in keep})
            p = old
        _write(store, data)
        return p


def remove(play_id: str, store: Path = STORE) -> bool:
    """Delete one of your plays (its calls stay in the record, under its name). Starters are
    hidden instead, so they don't come back on the next update."""
    load(store)
    with _lock:
        data = _read(store, {"version": 1, "plays": []})
        p = next((x for x in data["plays"] if x["id"] == play_id), None)
        if p is None:
            return False
        if p.get("origin") == "starter":
            p["hidden"] = True
        else:
            p["removed"] = True
            data["plays"] = [x for x in data["plays"] if x["id"] != play_id]
            data.setdefault("removed_names", {})[play_id] = p["name"]
        _write(store, data)
        return True


FOLDERS = ("favorites", "basic", "imported", "all")


def folder(play: dict) -> str:
    """Where a play is filed in the Playbook tab: "basic" (the starter plays that come with the
    app), "imported" (from the play inbox: it keeps its guide as its source), else "mine" or
    "team" (shown under All). Favorites are separate: any play can be starred."""
    if play.get("origin") == "starter":
        return "basic"
    if play.get("source"):
        return "imported"
    return "team" if play.get("origin") == "team" else "mine"


def favorites(store: Path = STORE) -> list[str]:
    """The ids of your starred plays (yours, starters and team plays alike), on this PC only."""
    return list(_read(store, {}).get("favorites") or [])


def set_favorite(play_id: str, on: bool, store: Path = STORE) -> list[str]:
    """Star (on) or unstar a play. Returns the favourites."""
    load(store)
    play_id = str(play_id or "")
    if not play_id:
        raise PlaybookError("which play?")
    with _lock:
        data = _read(store, {"version": 1, "plays": []})
        fav = [x for x in data.get("favorites") or [] if x != play_id]
        if on:
            fav.append(play_id)
        data["favorites"] = fav
        _write(store, data)
        return fav


def set_favorites(ids: list[str], store: Path = STORE) -> list[str]:
    """The starred plays in this order (slot n of the play caller is the n-th that fits the side)."""
    load(store)
    with _lock:
        data = _read(store, {"version": 1, "plays": []})
        data["favorites"] = list(dict.fromkeys(str(i) for i in ids if i))
        _write(store, data)
        return data["favorites"]


def removed_names(store: Path = STORE) -> dict:
    return _read(store, {}).get("removed_names", {})


def fits(play: dict, map_name: str | None, side: str | None) -> bool:
    """A play you could call on this map and side."""
    return ((not play.get("map") or not map_name or play["map"] == map_name)
            and (play.get("side") in ("any", None) or not side or play["side"] == side))


# ---- calls --------------------------------------------------------------------------------

def calls(path: Path = CALLS) -> list[dict]:
    return _read(path, {"calls": []})["calls"]


CALL_SOURCES = ("click", "phone", "hotkey", "tray")


def call(play_id: str, map_name: str = "", side: str = "", site: str = "", t: float | None = None,
         path: Path = CALLS, store: Path = STORE, extra: list[dict] | None = None, source: str = "click") -> dict:
    """A click (in the app, or "phone": from a paired phone): this play for the round being
    played or about to start. extra: other plays you can call (the team's, r6playbook.teamplay)."""
    import time
    if not any(p["id"] == play_id for p in load(store) + list(extra or [])):
        raise PlaybookError("no such play")
    c = {"id": "c-" + secrets.token_hex(5), "play_id": play_id, "t": round(float(t or time.time()), 2),
         "map": _clean_text(map_name, 40), "side": side if side in SIDES else "",
         "site": _clean_text(site, LIMITS["site"]), "source": source if source in CALL_SOURCES else "click"}
    with _lock:
        data = _read(path, {"calls": []})
        data["calls"].append(c)
        _write(path, data)
    return c


def uncall(call_id: str, path: Path = CALLS) -> bool:
    with _lock:
        data = _read(path, {"calls": []})
        n = len(data["calls"])
        data["calls"] = [c for c in data["calls"] if c["id"] != call_id]
        if len(data["calls"]) == n:
            return False
        _write(path, data)
        return True


# ---- rounds from the match replays --------------------------------------------------------

def _round_no(name: str) -> int | None:
    m = re.search(r"-R(\d+)\.rec$", name)
    return int(m[1]) if m else None


def round_windows(rep: dict) -> list[tuple[int, float, float]]:
    """(round, from, to) in epoch seconds: a round runs from the end of the one before (the match
    start, less PRE_MATCH_S, for the first) to the moment its replay file was written."""
    ends = sorted((n, float(t)) for n, t in ((_round_no(k), v) for k, v in (rep.get("files") or {}).items())
                  if n is not None)
    # rounds known from Siege's game events (r6playbook.gep_match): their end time is in the intel
    have = {n for n, _ in ends}
    ends = sorted(ends + [(int(x["round"]), float(x["end_epoch"])) for x in ((rep.get("intel") or {}).get("rounds") or [])
                          if x.get("end_epoch") and int(x["round"]) not in have])
    try:
        start = datetime.fromisoformat(rep["started"]).timestamp() - PRE_MATCH_S
    except (KeyError, TypeError, ValueError):
        start = (ends[0][1] - 600 - PRE_MATCH_S) if ends else 0
    out, prev = [], start
    for n, t in ends:
        out.append((n, prev, t))
        prev = t
    return out


def score(side: str | None, won: bool | None, planted: bool) -> float | None:
    if won is None:
        return None
    if won:
        return 1.0
    return PLANT_CREDIT if side == "attack" and planted else 0.0


def rounds_of(rep: dict) -> list[dict]:
    """Each round of a replay: {match, map, started, round, side, site, won, planted, score}."""
    intel = {x.get("round"): x for x in ((rep.get("intel") or {}).get("rounds") or [])}
    out = []
    for r in rep.get("rounds") or []:
        x = intel.get(r.get("round")) or {}
        won = x.get("won") if x.get("won") is not None else r.get("won")
        side = r.get("side") or x.get("role")
        planted = bool(x.get("plant"))
        out.append({"match": rep.get("key"), "map": rep.get("map") or "", "started": rep.get("started"),
                    "match_type": rep.get("match_type"), "round": r.get("round"), "side": side,
                    "site": x.get("site") or "", "won": won, "planted": planted,
                    "score": score(side, won, planted)})
    return out


def link(clicks: list[dict], reps: list[dict]) -> dict:
    """{(match key, round): the click that counts}: the last click in each round's window."""
    wins = [(rep["key"], n, a, b) for rep in reps for n, a, b in round_windows(rep)]
    out = {}
    for c in sorted(clicks, key=lambda c: c["t"]):
        for key, n, a, b in wins:
            if a < c["t"] <= b:
                out[(key, n)] = c
                break
    return out


def pending(clicks: list[dict], reps: list[dict]) -> list[dict]:
    """Clicks that don't belong to a stored match yet (its match report isn't read until it ends)."""
    wins = [(a, b) for rep in reps for _, a, b in round_windows(rep)]
    return [c for c in clicks if not any(a < c["t"] <= b for a, b in wins)]


# ---- voice ----------------------------------------------------------------------------------

def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9' ]", " ", (s or "").lower().replace("’", "'")).split())


def voice_names(play: dict) -> list[str]:
    """The names a play can be called by out loud: its name, and voice names of two words or
    more, or one long word ("crossfire"); short everyday words ("rotate") would catch talk."""
    out = [_norm(play["name"])]
    for a in play.get("aliases") or []:
        a = _norm(a)
        if " " in a or len(a) >= 8:
            out.append(a)
    return [n for n in dict.fromkeys(out) if len(n) >= 4]


CALL_WORDS = r"(?:let'?s|lets|we(?:'re| are)? (?:gonna|going to|should|can|will)|we'll|gonna|run|do|call|play|go|try)"


def voice_play(text: str, plays: list[dict]) -> dict | None:
    """The play a phrase calls, or None: the play's name said anywhere, or a voice name right
    after a call ("let's do split push"). The longest name wins."""
    t = _norm(text)
    best = None
    for p in plays:
        for i, n in enumerate(voice_names(p)):
            name = re.escape(n)
            rx = rf"(?<![a-z0-9]){name}(?![a-z0-9])" if i == 0 else \
                 rf"\b{CALL_WORDS}\s+(?:(?:a|an|the|our|that|with|it)\s+)?{name}(?![a-z0-9])"
            if re.search(rx, t) and (best is None or len(n) > best[0]):
                best = (len(n), p)
    return best[1] if best else None


def voice_calls(said: list[dict], plays: list[dict], map_name: str | None, sides: dict) -> dict:
    """{round: call} from a recorded match's mic phrases (<prefix>_said.csv: round, phase,
    clock_s, video_s, text): the first play called in prep or the start of the round, of the
    plays that fit the round's map and side."""
    out = {}
    for p in sorted(said, key=lambda p: float(p.get("video_s") or 0)):
        try:
            rnd = int(p.get("round"))
        except (TypeError, ValueError):
            continue
        if rnd in out:
            continue
        clock = p.get("clock_s")
        early = p.get("phase") in ("prep", "ban") or (p.get("phase") == "action" and clock not in (None, "")
                                              and float(clock) >= 180 - ROUND_START_S)
        if not early:
            continue
        got = voice_play(p.get("text") or "", [x for x in plays if fits(x, map_name, sides.get(rnd))])
        if got:
            out[rnd] = {"id": None, "play_id": got["id"], "source": "voice", "text": (p.get("text") or "").strip(),
                        "video_s": float(p.get("video_s") or 0)}
    return out


# ---- sites --------------------------------------------------------------------------------

def _rooms(site: str) -> list[str]:
    """'2F Kids' Dorms, 2F Dorms Main Hall' -> ['kids dorms', 'dorms main hall']."""
    parts = re.split(r"\s*[,/]\s*", site or "")
    return sorted(_norm(re.sub(r"^\s*(?:B|1F|2F|3F|EXT)\s+", "", p, flags=re.I)).replace("'", "") for p in parts if p.strip())


def same_site(a: str, b: str) -> bool:
    """Two names of a bomb site agree (the game's '1F Tellers' Office, 1F Archives' and a
    shorter 'Tellers / Archives')."""
    ra, rb = _rooms(a), _rooms(b)
    if not ra or not rb or len(ra) != len(rb):
        return False
    return all(max(SequenceMatcher(None, x, y).ratio() for y in rb) >= 0.8
               or any(x in y or y in x for y in rb) for x in ra)


def sites(map_name: str, reps: list[dict] = ()) -> list[str]:
    """A map's bomb sites as the game names them: from your match replays first, then the
    research list ('2F Kids' Dorms, 2F Dorms Main Hall')."""
    out = []
    for rep in reps:
        if rep.get("map") == map_name:
            for x in (rep.get("intel") or {}).get("rounds") or []:
                s = x.get("site")
                if s and not any(same_site(s, o) for o in out):
                    out.append(s)
    terms = _read(TERMS, {}).get("sites", {}).get((map_name or "").lower(), [])
    for s in terms:
        fl = s.get("floor") or ""
        name = ", ".join(f"{fl} {r.strip()}".strip() for r in s["site"].split("/"))
        if not any(same_site(name, o) for o in out):
            out.append(name)
    floor = {"B": 0, "1F": 1, "2F": 2, "3F": 3}
    return sorted(out, key=lambda s: (floor.get(s.split(" ")[0], 9), s))


# ---- the record and recommendations -------------------------------------------------------

def uses(plays: list[dict], clicks: list[dict], reps: list[dict], voice: dict | None = None,
         names: dict | None = None) -> list[dict]:
    """Every round a play was called in, with how it went. voice: {(match key, round): call}
    from recorded matches, used where there's no click."""
    by_id = {p["id"]: p for p in plays}
    clicked = link(clicks, reps)
    out = []
    for rep in reps:
        for r in rounds_of(rep):
            k = (rep["key"], r["round"])
            c = clicked.get(k) or (voice or {}).get(k)
            if c is None:
                continue
            p = by_id.get(c["play_id"])
            out.append({**r, "play_id": c["play_id"], "play": p["name"] if p else (names or {}).get(c["play_id"], "(deleted play)"),
                        "source": c.get("source", "click"), "call_id": c.get("id"), "t": c.get("t"),
                        "text": c.get("text", "")})
    return out


def _beta_sure(total: float, n: int, base: float) -> float:
    """How likely the play's real score is above base (beta posterior, normal approximation)."""
    a, b = total + 1, n - total + 1
    mean = a / (a + b)
    sd = math.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))
    z = (mean - base) / sd if sd else 0.0
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def record(rows: list[dict], base: float) -> dict:
    """n rounds, their score, the shrunk rate, and a verdict against base."""
    scored = [r for r in rows if r.get("score") is not None]
    n, total = len(scored), sum(r["score"] for r in scored)
    won = sum(1 for r in scored if r["won"])
    shrunk = (total + PRIOR * base) / (n + PRIOR)
    sure = _beta_sure(total, n, base) if n else 0.5
    if n == 0:
        verdict = "new"
    elif n < MIN_USES:
        verdict = "trying"
    elif shrunk - base >= MIN_GAP and sure >= SURE:
        verdict = "recommended"
    elif base - shrunk >= MIN_GAP and 1 - sure >= SURE:
        verdict = "avoid"
    else:
        verdict = "even"
    return {"n": n, "won": won, "score": round(total, 2), "rate": round(total / n, 3) if n else None,
            "shrunk": round(shrunk, 3), "sure": round(sure, 2), "verdict": verdict,
            "needed": max(0, MIN_USES - n)}


def baseline(reps: list[dict], map_name: str | None, side: str | None) -> dict:
    """Your usual score per round (every round, called or not) on this map and side; all maps
    when the map has fewer than MIN_USES * 2 rounds."""
    def pick(m):
        return [r for rep in reps for r in rounds_of(rep) if r["score"] is not None
                and (not m or r["map"] == m) and (not side or r["side"] == side)]
    rows, where = pick(map_name), map_name or "all maps"
    if len(rows) < MIN_USES * 2:
        rows, where = pick(None), "all maps"
    rate = sum(r["score"] for r in rows) / len(rows) if rows else 0.5
    return {"rate": round(rate, 3), "rounds": len(rows), "where": where}


def board(plays: list[dict], all_uses: list[dict], reps: list[dict], map_name: str | None,
          side: str | None, site: str | None = None) -> dict:
    """The Playbook tab's view of a map and side: each play that fits with its record here, on
    this site, and on all maps; and the calls to make, best first."""
    base = baseline(reps, map_name, side)
    b = base["rate"]
    out = []
    for p in plays:
        if p.get("hidden") or not fits(p, map_name, side):
            continue
        mine = [u for u in all_uses if u["play_id"] == p["id"] and (not side or u["side"] == side)]
        here = [u for u in mine if not map_name or u["map"] == map_name]
        on_site = [u for u in here if site and same_site(u["site"], site)]
        by_site = {}
        for u in here:
            if u["site"]:
                key = next((k for k in by_site if same_site(k, u["site"])), u["site"])
                by_site.setdefault(key, []).append(u)
        out.append({**p, "here": record(here, b), "all": record(mine, b),
                    "on_site": record(on_site, b) if site else None,
                    "sites": sorted(({"site": k, **record(v, b)} for k, v in by_site.items()),
                                    key=lambda s: -s["shrunk"])})
    picks = []
    for p in out:
        if p["here"]["verdict"] == "recommended":
            picks.append({"play_id": p["id"], "name": p["name"], "site": "", **p["here"]})
        for s in p["sites"]:
            if s["verdict"] == "recommended" and (not site or same_site(s["site"], site)):
                picks.append({"play_id": p["id"], "name": p["name"], **s})
    picks.sort(key=lambda x: (-(x["shrunk"] - b) * x["sure"], -x["n"]))
    tried = sum(p["here"]["n"] for p in out)
    return {"map": map_name or "", "side": side or "", "site": site or "", "base": base, "plays": out,
            "picks": picks[:3], "called_here": tried, "min_uses": MIN_USES}
