"""Match history: every analysed match's fights in one local SQLite file, so tips can compare
you with yourself across matches (r6hud.tips).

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
create table if not exists tip_log (
    run text,              -- when tips were worked out
    tip text,              -- tip id
    matches integer,       -- how many matches the history held
    n integer,             -- fights in the situation
    rate real,             -- how often it went wrong there
    base real              -- and otherwise
);
"""


def connect(db: Path | str = DB) -> sqlite3.Connection:
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db))
    con.execute("pragma foreign_keys = on")
    con.executescript(SCHEMA)
    return con


def played_on(video: str) -> str | None:
    m = re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})", Path(video or "").stem)
    return f"{m[3]}-{int(m[1]):02d}-{int(m[2]):02d}" if m else None


def ingest(con: sqlite3.Connection, prefix: str) -> int:
    """Add (or replace) one analysed match. Returns how many fights it has."""
    prefix = str(prefix)
    meta_f = Path(prefix + "_meta.json")
    meta = json.loads(meta_f.read_text(encoding="utf-8")) if meta_f.exists() else {}
    rows = list(csv.DictReader(open(prefix + "_fights.csv", encoding="utf-8")))
    with con:
        con.execute("delete from matches where prefix = ?", (prefix,))
        cur = con.execute("insert into matches (prefix, video, map, played) values (?, ?, ?, ?)",
                          (prefix, meta.get("video"), meta.get("map"), played_on(meta.get("video"))))
        mid = cur.lastrowid
        con.executemany("insert into fights (match_id, n, data) values (?, ?, ?)",
                        [(mid, i, json.dumps(r)) for i, r in enumerate(rows)])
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


def match_count(con: sqlite3.Connection) -> int:
    return con.execute("select count(*) from matches").fetchone()[0]
