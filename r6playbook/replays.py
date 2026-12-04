"""Siege's own Match Replays (.rec): who won each round, the operators, the team, for every match
played, recorded or not.

The game writes one folder per match into its MatchReplay folder (Match-<date>_<time>-<PID>),
one file per round (...-R01.rec), each when its round ends. Each file starts with a plain
key/value header (after the magic "dissect"): map and mode ids, the team names ("YOUR TEAM" /
"ENEMY TEAM"), the score before the round (startingteamscore0/1) and after it (teamscore0/1),
the player who recorded it, and every player with the operator they played that round.

Rules (see memory: match replays):
- Read only. The game keeps the last 12 matches and deletes the oldest itself; the app never
  touches its folder. What the app needs is saved in its own files (out/replays/<match>.json).
- Only finished matches: a folder is read once Siege is closed or no round has been added to it
  for IDLE_S, never while its match is being played.
- Your teammates are kept by name (a team view over time); enemies only as operators.

    r6playbook replays                # import finished matches into out/replays/
"""
from __future__ import annotations

import json
import os
import re
import struct
import time
from datetime import datetime
from pathlib import Path

from . import dissect

from .paths import data as _data
STORE = _data("replays")
IDLE_S = 10 * 60                 # a match folder untouched this long has finished
HEADER_BYTES = 400_000           # the header is a few KB at the start of each file
PLAYER_KEYS = {"playerid", "profileid", "playername", "team", "heroname", "alliance",
               "roleimage", "rolename", "roleportrait"}

# worldid -> map (redraskal/r6-dissect dissect/header.go, plus the ImAAhmad fork for Y11 ids).
# A reworked map gets a new id; the name stays. Ids not listed are learned from scans (learned_maps).
MAP_IDS = {
    837214085: "Clubhouse", 1378191338: "Kafe Dostoyevsky", 1460220617: "Kanal", 1767965020: "Yacht",
    2609218856: "Presidential Plane", 2609221242: "Consulate", 2697268122: "Bartlett University",
    42090092951: "Coastline", 53627213396: "Tower", 88107330328: "Villa", 126196841359: "Fortress",
    127951053400: "Hereford Base", 199824623654: "Theme Park", 231702797556: "Oregon", 237873412352: "House",
    259816839773: "Chalet", 276279025182: "Skyscraper", 305979357167: "Border", 329867321446: "Favela",
    355496559878: "Bank", 362605108559: "Outback", 365284490964: "Emerald Plains", 270063334510: "Stadium Bravo",
    378595635123: "Nighthaven Labs", 379218689149: "Consulate", 388073319671: "Lair", 405306299908: "Stadium",
    413779563590: "Bank", 407987100456: "Border", 407558616688: "Chalet", 407193663917: "Clubhouse",
    413845419788: "Kafe Dostoyevsky", 417890697769: "Lair", 418119057546: "Nighthaven Labs",
    418126004176: "Consulate", 398899676157: "Fortress", 434715462383: "Oregon", 409325881472: "Villa",
    419965653950: "Calypso Casino", 436375283234: "Coastline", 441825219764: "Outback",
    # Y11S4 map versions (named by the user on the first new-season matches)
    446546313105: "House", 447442858240: "Nighthaven Labs", 430788891316: "Theme Park", 441408792952: "Kanal",
    423767322185: "Skyscraper",
}
MATCH_TYPES = {1: "Quick Match", 2: "Ranked", 3: "Custom game", 4: "Custom game", 7: "Unranked",
               8: "Standard", 9: "Unranked", 22: "Ranked Solo/Duo"}        # 7: Unranked in Y11 (confirmed by the user), not in r6-dissect
# The queue: each playlist has its own id (playlistcategory), next to the match type. Y11S3 ids
# below (from the user's replays). Y11S4 splits Ranked into Solo/Duo and Flex: those come as new
# types or new playlists; a match from one the app doesn't know gets a provisional name, and the
# user names it once on the match page (learned in _queues.json, like new map ids).
PLAYLISTS = {245225348570: "Ranked", 416350367764: "Unranked", 414625537378: "Quick Match",
             459529061869: "Ranked Solo/Duo"}           # Y11S4: Solo/Duo is type 22 with its own playlist
QUEUE_NAMES = ("Ranked Solo/Duo", "Ranked Flex", "Ranked", "Unranked", "Quick Match", "Arcade", "Other")
NEW_QUEUE = "New queue"
GAME_MODES = {327933806: "Bomb", 1983085217: "Secure Area", 2838806006: "Hostage", 400168582901: "Bomb"}
CUSTOM = {3, 4}                                     # custom games and practice aren't kept


# ---- reading ---------------------------------------------------------------------------

def header(path: Path) -> tuple[dict, list[dict]]:
    """(match fields, players) from one round file. A field seen twice (gmsetting) keeps the first."""
    with open(path, "rb") as f:
        data = f.read(HEADER_BYTES)
    if not data.startswith(b"dissect"):
        raise ValueError(f"{path.name}: not a replay file")
    i = data.find(b"playerid")
    if i < 8:
        raise ValueError(f"{path.name}: no header")
    i -= 8
    fields: dict = {}
    players: list[dict] = []
    while i + 16 < len(data):
        (kl,) = struct.unpack_from("<Q", data, i)
        if not 1 <= kl <= 64:
            break
        key = data[i + 8:i + 8 + kl]
        if not key.replace(b"_", b"").isalnum():
            break
        j = i + 8 + kl
        (vl,) = struct.unpack_from("<Q", data, j)
        if vl > 100_000 or j + 8 + vl > len(data):
            break
        k, v = key.decode(), data[j + 8:j + 8 + vl].decode("utf-8", "replace")
        i = j + 8 + vl
        if k == "playerid":
            players.append({k: v})
        elif k in PLAYER_KEYS and players and k not in players[-1]:
            players[-1][k] = v
        else:
            fields.setdefault(k, v)
    return fields, players


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


DECIDED_TYPES = {1, 2, 7}        # Quick Match: first to 3 (3-2 ends it); Ranked, Unranked: first
                                 # to 4, at 3-3 overtime to 5 (both from the user's own replays)


def decided(fields: dict) -> bool | None:
    """From one round's header: is the match over after this round? None when the mode's
    rules aren't known here (custom games and the rest) or the scores can't be read. A type
    the app doesn't know yet (a new queue) follows its rounds per match: 6 like Ranked, 4 like
    Quick Match."""
    mtype, rpm = _int(fields.get("matchtype")), _int(fields.get("roundspermatch"))
    if mtype in CUSTOM:
        return None
    rule = "quick" if mtype == 1 else "ranked" if mtype in DECIDED_TYPES else \
        {6: "ranked", 4: "quick"}.get(rpm) if mtype is not None else None
    if rule is None:
        return None
    a, b = _int(fields.get("teamscore0")), _int(fields.get("teamscore1"))
    if a is None or b is None:
        return None
    hi, lo = max(a, b), min(a, b)
    if rule == "quick":
        return hi >= 3
    return hi >= 5 or (hi >= 4 and lo <= 2)


def season_of(version: str | None) -> str | None:
    """'Y11S3_Alpha04' -> 'Y11S3'."""
    import re
    m = re.match(r"(Y\d+S\d+)", str(version or ""))
    return m.group(1) if m else None


def queue_key(mtype: int | None, playlist: int | None) -> str:
    return f"p{playlist}" if playlist else f"t{mtype}"


SPLIT_SEASON = (11, 4)            # Y11S4: Ranked split into Solo/Duo and Flex
OLD_RANKED = 245225348570         # from Y11S4 it's Ranked Flex (type 2, the old playlist id kept)


def _season_tuple(season: str | None):
    import re
    m = re.match(r"Y(\d+)S(\d+)", str(season or ""))
    return (int(m.group(1)), int(m.group(2))) if m else None


def queue_of(mtype: int | None, playlist: int | None, learned: dict | None = None,
             season: str | None = None) -> tuple[str, bool]:
    """(the queue's name, whether it's known). Named by you > the playlist > the match type.
    From the split season on, the old Ranked playlist is Ranked Flex (seen on the first Y11S4
    matches); Solo/Duo has its own type (22) and playlist."""
    st = _season_tuple(season)
    if playlist in PLAYLISTS and st and st < SPLIT_SEASON:   # before the split the ids meant what they say:
        return PLAYLISTS[playlist], True                    # a name learned since doesn't relabel them
    named = (learned or {}).get(queue_key(mtype, playlist))
    if named:
        return named, True
    if playlist == OLD_RANKED and st and st >= SPLIT_SEASON:
        return "Ranked Flex", True
    if playlist in PLAYLISTS:
        return PLAYLISTS[playlist], True
    if playlist is None and mtype in MATCH_TYPES:
        return MATCH_TYPES[mtype], True                       # a file without a playlist id
    if mtype == 2:
        return f"Ranked ({NEW_QUEUE.lower()})", False         # Solo/Duo or Flex: named once by you
    if mtype in MATCH_TYPES and mtype not in (1, 7):
        return MATCH_TYPES[mtype], True
    return f"{NEW_QUEUE} (type {mtype})", False


def is_ranked(queue: str | None) -> bool:
    """Ranked, Ranked Solo/Duo, Ranked Flex, a new ranked queue..."""
    return str(queue or "").strip().lower().startswith("ranked")


def learned_queues(store: Path = STORE) -> dict:
    try:
        d = json.loads((store / "_queues.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def learn_queue(key: str, name: str, store: Path = STORE) -> None:
    """Name a queue the app didn't know (a key from queue_key)."""
    import re
    if not re.fullmatch(r"[pt]\d{1,15}|tNone", key or ""):
        raise ValueError("no such queue")
    name = " ".join(str(name or "").split())[:30]
    if not name:
        raise ValueError("give the queue a name")
    d = learned_queues(store)
    d[key] = name
    store.mkdir(parents=True, exist_ok=True)
    (store / "_queues.json").write_text(json.dumps(d, indent=1), encoding="utf-8")


def _side(ops: list[str]) -> str | None:
    from .operators import load
    d = load()
    att = {v["name"].upper() for v in d["attackers"].values()} | {k.upper() for k in d["attackers"]}
    dfn = {v["name"].upper() for v in d["defenders"].values()} | {k.upper() for k in d["defenders"]}
    a, b = sum(o in att for o in ops), sum(o in dfn for o in ops)
    return "attack" if a > b else "defense" if b > a else None


def started_at(folder: Path, first_round: dict) -> datetime:
    """When the match's first round started: the header's datetime, else the folder name."""
    for raw, fmt in ((first_round.get("datetime"), "%Y-%m-%d-%H-%M-%S"),
                     (re.sub(r"^Match-|-\d+$", "", folder.name), "%Y-%m-%d_%H-%M-%S")):
        try:
            return datetime.strptime(raw or "", fmt)
        except ValueError:
            continue
    return datetime.fromtimestamp(folder.stat().st_mtime)


def read_match(folder: Path, learned: dict | None = None) -> dict | None:
    """One match folder -> what the app keeps of it (see the module doc), or None for a custom game
    or a folder without readable rounds."""
    files = sorted(folder.glob("*.rec"), key=lambda f: _int(re.search(r"-R(\d+)\.rec$", f.name)[1], 0)
                   if re.search(r"-R(\d+)\.rec$", f.name) else 0)
    rounds, me, people = [], None, {}
    first = last = None
    for f in files:
        try:
            h, players = header(f)
        except (OSError, ValueError):
            continue
        first = first or h
        last = h
        ours = next((t for t in ("0", "1") if (h.get(f"teamname{t}") or "").upper() == "YOUR TEAM"), None)
        if ours is None:
            continue
        theirs = "1" if ours == "0" else "0"
        me = me or h.get("recordingprofileid")
        our_ops = [p.get("rolename", "").upper() for p in players if p.get("team") == ours]
        their_ops = [p.get("rolename", "").upper() for p in players if p.get("team") == theirs]
        b = (_int(h.get(f"startingteamscore{ours}"), 0), _int(h.get(f"startingteamscore{theirs}"), 0))
        a = (_int(h.get(f"teamscore{ours}")), _int(h.get(f"teamscore{theirs}")))
        won = None
        if a[0] is not None and a[1] is not None:
            won = True if a[0] > b[0] else False if a[1] > b[1] else None
        mine = next((p for p in players if p.get("profileid") == me), {})
        rounds.append({"round": _int(h.get("roundnumber"), len(rounds)) + 1,
                       "score_before": list(b), "score_after": list(a) if None not in a else None,
                       "won": won, "side": _side(our_ops), "my_operator": (mine.get("rolename") or "").title() or None,
                       "team_operators": [o.title() for o in our_ops if o],
                       "enemy_operators": [o.title() for o in their_ops if o]})
        for p in players:                       # your team, kept by name; enemies are never stored
            if p.get("team") != ours or not p.get("profileid"):
                continue
            e = people.setdefault(p["profileid"], {"name": p.get("playername") or "?", "profile_id": p["profileid"],
                                                   "me": p["profileid"] == me, "operators": {}})
            e["operators"][str(rounds[-1]["round"])] = (p.get("rolename") or "").title()
    if not first or not rounds:
        return None
    mtype = _int(first.get("matchtype"))
    if mtype in CUSTOM:
        return None
    world = _int(first.get("worldid"))
    playlist = _int(first.get("playlistcategory"))
    queue, known = queue_of(mtype, playlist, season=season_of(first.get("version")))
    fin = rounds[-1]["score_after"] or rounds[-1]["score_before"]
    done_won = None
    if rounds[-1]["score_after"]:
        done_won = fin[0] > fin[1] if fin[0] != fin[1] else None
    return {"key": folder.name, "id": first.get("id") or folder.name,
            "started": started_at(folder, first).isoformat(timespec="seconds"),
            "version": first.get("version"), "map_id": world,
            "map": MAP_IDS.get(world) or (learned or {}).get(str(world)),
            "match_type": queue, "queue_known": known, "match_type_id": mtype, "playlist": playlist,
            "queue_key": queue_key(mtype, playlist), "rounds_per_match": _int(first.get("roundspermatch")),
            "season": season_of(first.get("version")),
            "mode": GAME_MODES.get(_int(first.get("gamemodeid")), "?"),
            "rounds": rounds, "final": fin, "won": done_won,
            "team": sorted(people.values(), key=lambda p: (not p["me"], p["name"].lower())),
            "files": {f.name: f.stat().st_mtime for f in files}}


# ---- finding the folder ----------------------------------------------------------------

def _ubisoft_installs() -> list[Path]:
    """Where Ubisoft Connect installed its games (the launcher's registry keys), so a Siege
    installed outside the default folder is found too."""
    out = []
    try:
        import winreg
    except ImportError:
        return out
    for base in (r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs", r"SOFTWARE\Ubisoft\Launcher\Installs"):
        try:
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base)
        except OSError:
            continue
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(k, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(k, sub) as g:
                    d, _ = winreg.QueryValueEx(g, "InstallDir")
                if d and "rainbow" in d.lower():
                    out.append(Path(d))
            except OSError:
                continue
    return out


def folder_kind(folder: Path | None) -> str | None:
    """'Steam', 'Ubisoft Connect' or 'other' (for diagnostics: never the path itself)."""
    s = str(folder or "").lower()
    return None if not folder else "Steam" if "steamapps" in s else "Ubisoft Connect" if "ubisoft" in s else "other"


def find_folder(chosen: str | Path | None = None) -> Path | None:
    """The MatchReplay folder with the newest match: the one chosen in Settings, Steam libraries
    (libraryfolders.vdf), Ubisoft Connect's installs (from its registry keys) and its default."""
    if chosen and Path(chosen).is_dir():
        return Path(chosen)
    cands = []
    steam_roots = [Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam",
                   Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Steam"]
    for root in steam_roots:
        vdf = root / "steamapps" / "libraryfolders.vdf"
        libs = [root]
        try:
            libs += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(errors="ignore"))]
        except OSError:
            pass
        cands += [lib / "steamapps" / "common" / "Tom Clancy's Rainbow Six Siege" / "MatchReplay" for lib in libs]
    for pf in (os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), os.environ.get("ProgramFiles", r"C:\Program Files")):
        cands.append(Path(pf) / "Ubisoft" / "Ubisoft Game Launcher" / "games" / "Tom Clancy's Rainbow Six Siege" / "MatchReplay")
    cands += [d / "MatchReplay" for d in _ubisoft_installs()]
    found = []
    for c in dict.fromkeys(cands):
        try:
            if c.is_dir():
                found.append((max((m.stat().st_mtime for m in c.iterdir()), default=0), c))
        except OSError:
            continue
    return max(found)[1] if found else None


# ---- importing into the app's own store -------------------------------------------------

def finished(folder: Path, game_running: bool, now: float | None = None) -> bool:
    """A match is read only when it's over: Siege is closed, or no round was added for IDLE_S."""
    if not game_running:
        return True
    newest = max((f.stat().st_mtime for f in folder.glob("*.rec")), default=0)
    return (now or time.time()) - newest >= IDLE_S


def learned_maps(store: Path = STORE) -> dict:
    try:
        return json.loads((store / "_maps.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def learn_map(map_id: int, name: str, store: Path = STORE) -> None:
    """A map id the lists don't know, named by a scanned recording of the same match."""
    d = learned_maps(store)
    if d.get(str(map_id)) != name:
        d[str(map_id)] = name
        store.mkdir(parents=True, exist_ok=True)
        (store / "_maps.json").write_text(json.dumps(d, indent=1), encoding="utf-8")


def import_all(folder: Path | None, game_running: bool, store: Path = STORE, log=print) -> list[dict]:
    """Read every finished match that's new or changed into store/<match>.json. Returns them."""
    if folder is None or not folder.is_dir():
        return []
    store.mkdir(parents=True, exist_ok=True)
    learned = learned_maps(store)
    out = []
    for m in sorted(p for p in folder.iterdir() if p.is_dir() and p.name.startswith("Match-")):
        dest = store / f"{m.name}.json"
        try:
            files = {f.name: f.stat().st_mtime for f in m.glob("*.rec")}
            if not files or not finished(m, game_running):
                continue
            old = json.loads(dest.read_text(encoding="utf-8")) if dest.exists() else None
            if old is not None and old.get("files") == files and ("intel" in old or not dissect.available()):
                continue
            got = read_match(m, learned)
        except (OSError, ValueError) as e:
            log(f"replay {m.name}: {e}")
            continue
        if got is None:
            continue
        got["intel"] = decode_intel(m, log)
        dest.write_text(json.dumps(got, indent=1), encoding="utf-8")
        out.append(got)
    return out


def decode_intel(folder: Path, log=print) -> dict | None:
    """Round intel (r6playbook.dissect) for a finished match; None when the decoder isn't built or
    can't read it (kept as None, so it isn't tried again until the folder changes)."""
    if not dissect.available():
        return None
    raw = dissect.decode(folder)
    intel = dissect.match_intel(raw) if raw else None
    if intel is None:
        log(f"replay {folder.name}: the round intel couldn't be decoded")
    return intel


def stored(store: Path = STORE) -> list[dict]:
    """Every match the app has kept, oldest first (they outlive the game's own 12)."""
    out = []
    learned = learned_maps(store)
    queues = learned_queues(store)
    for f in sorted(store.glob("Match-*.json")):
        try:
            m = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not m.get("map") and learned.get(str(m.get("map_id"))):
            m["map"] = learned[str(m["map_id"])]
        m.setdefault("season", season_of(m.get("version")))
        if m.get("queue_key"):
            pl, st = m.get("playlist"), _season_tuple(m["season"])
            if pl in PLAYLISTS and st and st < SPLIT_SEASON:          # the old season's ids: as they were
                m["match_type"], m["queue_known"] = PLAYLISTS[pl], True
            elif queues.get(m["queue_key"]):                          # a queue you named after the match
                m["match_type"], m["queue_known"] = queues[m["queue_key"]], True
            elif m.get("queue_known") is False and m.get("match_type_id") is not None:
                m["match_type"], m["queue_known"] = queue_of(m["match_type_id"], pl, None, m["season"])
        m.setdefault("queue_known", True)
        out.append(m)
    return sorted(_one_per_match(out), key=lambda m: m["started"])


def _one_per_match(recs: list[dict], within_s: float = 180) -> list[dict]:
    """A match from Siege's game events (r6playbook.gep_match, "source": "gep") gives way to the
    replay file of the same match (same map, started within 3 min): the replay file is the fuller
    record. Only when there's no replay file does the game events' record stand."""
    files = [m for m in recs if m.get("source") != "gep"]
    out = list(files)
    for g in (m for m in recs if m.get("source") == "gep"):
        t = datetime.fromisoformat(g["started"])
        f = next((f for f in files if f.get("map") == g.get("map")
                  and abs((datetime.fromisoformat(f["started"]) - t).total_seconds()) <= within_s), None)
        if f is None:
            out.append(g)
        else:
            _fill_rounds(f, g)
    return out


def ref(m: dict) -> str:
    """What a scan was scored with: the record's key, plus the game events' record its missing
    rounds came from (so a scan is re-scored when that changes)."""
    return m["key"] + (f"+{m['filled_from']}" if m.get("filled_from") else "")


def load(path: Path) -> dict:
    """One stored record as the app sees it (r6playbook.replays.stored: rounds filled in)."""
    path = Path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    for m in stored(path.parent):
        if m.get("key") == raw.get("key"):
            return m
    return raw


def _fill_rounds(f: dict, g: dict) -> None:
    """Rounds the replay file doesn't have (a match joined in progress starts its files later),
    taken from the game events' record of the same match."""
    have = {x["round"] for x in f.get("rounds") or []}
    extra = [x for x in g.get("rounds") or [] if x["round"] not in have]
    if not extra:
        return
    f["rounds"] = sorted((f.get("rounds") or []) + extra, key=lambda x: x["round"])
    if f.get("intel") and g.get("intel"):
        got = {x["round"] for x in f["intel"].get("rounds") or []}
        f["intel"]["rounds"] = sorted((f["intel"].get("rounds") or [])
                                      + [x for x in g["intel"].get("rounds") or [] if x["round"] not in got],
                                      key=lambda x: x["round"])
    f["filled_from"] = g["key"]
