"""A Label Studio project as an export file (the JSON "Export" button makes), read straight from
Label Studio's local database, read only. Saves clicking Export after every labelling session.

    python tools/labelling/ls_db_export.py Players --out datasets/players/export.json
    python tools/labelling/ls_to_yolo_det.py datasets/players/export.json --out datasets/players_yolo
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from pathlib import Path

DB = Path(os.environ.get("LOCALAPPDATA", "")) / "label-studio" / "label-studio" / "label_studio.sqlite3"


def export(project: str, db: Path = DB) -> list[dict]:
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        pid = con.execute("select id from project where title = ? order by id desc", (project,)).fetchone()
        if not pid:
            raise SystemExit(f"no Label Studio project called {project!r}")
        tasks = {tid: {"id": tid, "data": json.loads(d), "annotations": []}
                 for tid, d in con.execute("select id, data from task where project_id = ?", (pid[0],))}
        for tid, result, cancelled, created, updated in con.execute(
                "select a.task_id, a.result, a.was_cancelled, a.created_at, a.updated_at from task_completion a "
                "join task t on t.id = a.task_id where t.project_id = ?", (pid[0],)):
            tasks[tid]["annotations"].append({"result": json.loads(result or "[]"), "was_cancelled": bool(cancelled),
                                              "created_at": created, "updated_at": updated})
    finally:
        con.close()
    return list(tasks.values())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--out", required=True)
    ap.add_argument("--db", default=str(DB))
    a = ap.parse_args(argv)
    tasks = export(a.project, Path(a.db))
    Path(a.out).write_text(json.dumps(tasks, ensure_ascii=False), encoding="utf-8")
    print(f"{len(tasks)} tasks, {sum(1 for t in tasks if t['annotations'])} answered -> {a.out}")


if __name__ == "__main__":
    main()
