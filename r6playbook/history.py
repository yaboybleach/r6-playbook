"""Match history: every analysed match's fights in one local SQLite file, so tips can compare
you with yourself across matches (r6playbook.tips).

    ingest(db, prefix)      # after analyze: adds or replaces that match
    fights(db)              # every fight of every match, as dicts

A match is identified by its output prefix, so re-analysing a recording replaces it instead
of counting it twice. A recording split into matches (_m1, _m2) is stored as its parts.
Nothing leaves this PC.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from pathlib import Path

DB = Path("out/history.db")

SCHEMA = """
create table if not exists matches (
    id integer primary key,
    prefix text unique,
    video text,
    map text,
    played text,           -- date from the recording name (YYYY-MM-DD) when it has one
    added text default (datetime('now'))
);
create table if not exists fights (
    match_id integer references matches(id) on delete cascade,
    n integer,
    data text              -- the fight's row from <prefix>_fights.csv, as JSON
);
create table if not exists rounds (
    match_id integer references matches(id) on delete cascade,
    n integer,             -- the round number
    data text              -- the round's row from <prefix>_rounds.csv (outcome from the match report,
                           -- strategy calls made in it), as JSON
);
create table if not exists tip_log (
    run text,              -- when tips were worked out
    tip text,              -- tip id
    matches integer,       -- how many matches the history held
    n integer,             -- fights in the situation
    rate real,             -- how often it went wrong there
    base real              -- and otherwise
);
"""


PROJECT = Path(__file__).resolve().parents[1]


def _key(prefix) -> str:
    """Matches are stored by absolute prefix, so the same match can't be added twice under two
    spellings (relative paths resolve from the project folder)."""
    p = Path(str(prefix))
    return str(p if p.is_absolute() else (PROJECT / p).resolve())


def connect(db: Path | str = DB, check_same_thread: bool = True) -> sqlite3.Connection:
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), check_same_thread=check_same_thread)
    con.execute("pragma foreign_keys = on")
    con.executescript(SCHEMA)
    with con:                                   # older rows stored a relative prefix
        for mid, prefix in con.execute("select id, prefix from matches").fetchall():
            k = _key(prefix)
            if k != prefix:
                if con.execute("select 1 from matches where prefix = ?", (k,)).fetchone():
                    con.execute("delete from matches where id = ?", (mid,))
                else:
                    con.execute("update matches set prefix = ? where id = ?", (k, mid))
    return con


def _same_scan(con: sqlite3.Connection, prefix: str) -> list[tuple[int, str]]:
    """Stored matches from a scan with this file name in any folder (a copied or moved data
    folder): a scan's name is its recording's date, time and map, so it names one match."""
    name = Path(prefix).name.lower()
    return [(mid, p) for mid, p in con.execute("select id, prefix from matches").fetchall()
            if Path(p).name.lower() == name]


def _stored(con: sqlite3.Connection, prefix: str):
    """(id, stored prefix, added) of this scan's row: by its path, else by its file name. A row
    whose scan files are gone (the folder moved) is moved to this prefix."""
    k = _key(prefix)
    row = con.execute("select id, prefix, added from matches where prefix = ?", (k,)).fetchone()
    if row:
        return row
    for mid, old in _same_scan(con, k):
        if not Path(old + "_fights.csv").exists():
            with con:
                con.execute("update matches set prefix = ? where id = ?", (k, mid))
        return con.execute("select id, prefix, added from matches where id = ?", (mid,)).fetchone()
    return None


def played_on(video: str) -> str | None:
    stem = Path(video or "").stem
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})_\d{2}-\d{2}", stem)        # renamed after its scan
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}"
    m = re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})", stem)
    return f"{m[3]}-{int(m[1]):02d}-{int(m[2]):02d}" if m else None


def forget(con: sqlite3.Connection, prefix: str) -> int:
    """Remove a match (and the _m1, _m2 parts of a split recording) from the history."""
    k = _key(prefix)
    with con:
        cur = con.execute("delete from matches where prefix = ? or prefix like ?", (k, k + "_m%"))
    return cur.rowcount


def ingest(con: sqlite3.Connection, prefix: str) -> int:
    """Add (or replace) one analysed match. Returns how many fights it has."""
    prefix = _key(prefix)
    meta_f = Path(prefix + "_meta.json")
    meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
    rows = list(csv.DictReader(open(prefix + "_fights.csv", encoding="utf-8")))
    with con:
        con.execute("delete from matches where prefix = ?", (prefix,))
        for mid, _ in _same_scan(con, prefix):          # the same scan stored from another folder
            con.execute("delete from matches where id = ?", (mid,))
        cur = con.execute("insert into matches (prefix, video, map, played) values (?, ?, ?, ?)",
                          (prefix, meta.get("video"), meta.get("map"), played_on(meta.get("video"))))
        mid = cur.lastrowid
        con.executemany("insert into fights (match_id, n, data) values (?, ?, ?)",
                        [(mid, i, json.dumps(r)) for i, r in enumerate(rows)])
        rf = Path(prefix + "_rounds.csv")
        rounds_ = list(csv.DictReader(open(rf, encoding="utf-8"))) if rf.exists() and rf.stat().st_size else []
        con.executemany("insert into rounds (match_id, n, data) values (?, ?, ?)",
                        [(mid, int(r["round"]) if str(r.get("round", "")).isdigit() else i, json.dumps(r))
                         for i, r in enumerate(rounds_)])
    return len(rows)


def analysed(folders) -> list[str]:
    """Match prefixes in output folders: <prefix>_fights.csv, the parts of a split recording
    instead of the whole, no live sessions."""
    out = []
    for folder in folders:
        for f in sorted(Path(folder).glob("*_fights.csv")):
            prefix = str(f)[:-len("_fights.csv")]
            if Path(prefix + "_m1_fights.csv").exists() or Path(prefix).name.startswith("live"):
                continue
            out.append(prefix)
    return out


def fights(con: sqlite3.Connection) -> list[dict]:
    """Every stored fight, with its match's prefix, map and date added (keys starting with '_')."""
    out = []
    for prefix, video, map_name, played, data in con.execute(
            "select m.prefix, m.video, m.map, m.played, f.data from fights f join matches m on m.id = f.match_id "
            "order by m.played, m.prefix, f.n"):
        r = json.loads(data)
        r.update({"_match": prefix, "_video": video, "_map": map_name or "unknown", "_played": played})
        out.append(r)
    return out


def rounds(con: sqlite3.Connection) -> list[dict]:
    """Every stored round (for round-level tips), with its match's prefix, map and date added."""
    out = []
    for prefix, map_name, played, data in con.execute(
            "select m.prefix, m.map, m.played, r.data from rounds r join matches m on m.id = r.match_id "
            "order by m.played, m.prefix, r.n"):
        r = json.loads(data)
        r.update({"_match": prefix, "_map": map_name or "unknown", "_played": played})
        out.append(r)
    return out


def match_count(con: sqlite3.Connection) -> int:
    return con.execute("select count(*) from matches").fetchone()[0]


def matches(con: sqlite3.Connection) -> list[dict]:
    """Every stored match, newest first: id, prefix, video, map, played, added (UTC), fights."""
    rows = con.execute("select m.id, m.prefix, m.video, m.map, m.played, m.added, count(f.n) from matches m "
                       "left join fights f on f.match_id = m.id group by m.id "
                       "order by coalesce(m.played, '') desc, m.added desc, m.id desc").fetchall()
    return [{"id": i, "prefix": p, "video": v, "map": m, "played": d, "added": a, "fights": n}
            for i, p, v, m, d, a, n in rows]


def match(con: sqlite3.Connection, match_id: int) -> dict | None:
    return next((m for m in matches(con) if m["id"] == int(match_id)), None)


def stale(con: sqlite3.Connection, prefix: str) -> bool:
    """True when this match isn't stored, or its fights file changed after it was stored. A scan
    already stored from another folder (same file name) counts as stored."""
    from datetime import datetime, timezone
    row = _stored(con, prefix)
    if row is None:
        return True
    f = Path(str(prefix) + "_fights.csv")
    if not f.exists():
        return False
    changed = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).replace(tzinfo=None)
    return (changed - datetime.fromisoformat(row[2])).total_seconds() > 1   # added is whole seconds

