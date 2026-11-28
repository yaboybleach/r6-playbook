"""Copy the phrase labels out of Label Studio (its local database, read only) into
datasets/phrases/labels.json: one row per phrase with your type, who, place and fixed words.

    python tools/labelling/phrase_labels.py [--project Phrases]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path

DB = Path(os.environ.get("LOCALAPPDATA", "")) / "label-studio" / "label-studio" / "label_studio.sqlite3"


def labels(db: Path, project: str) -> list[dict]:
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        pid = con.execute("select id from project where title = ? order by id desc", (project,)).fetchone()
        if not pid:
            raise SystemExit(f"no Label Studio project called {project!r}")
        rows = con.execute("""select t.id, t.data, a.result from task t
                              join task_completion a on a.task_id = t.id and a.was_cancelled = 0
                              where t.project_id = ? order by t.id, a.updated_at""", (pid[0],)).fetchall()
    finally:
        con.close()
    out = {}
    for tid, data, result in rows:                 # the latest answer per task wins
        d = json.loads(data)
        row = {"recording": d.get("recording"), "video_s": d.get("video_s"), "text": d.get("text"),
               "where": d.get("where"), "type": None, "who": None, "place": "", "fixed": ""}
        for r in json.loads(result or "[]"):
            v = r.get("value", {})
            if r.get("from_name") in ("type", "who") and v.get("choices"):
                row[r["from_name"]] = v["choices"][0]
            elif r.get("from_name") in ("place", "fixed") and v.get("text"):
                row[r["from_name"]] = " ".join(v["text"]).strip()
        out[tid] = row
    return list(out.values())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="Phrases")
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--out", default="datasets/phrases/labels.json")
    a = ap.parse_args(argv)
    rows = labels(Path(a.db), a.project)
    Path(a.out).write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(rows)} labelled phrases -> {a.out}")


if __name__ == "__main__":
    main()
