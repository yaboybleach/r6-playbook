"""The Python oracle for test/parity/scan.test.ts: compute_match on every scan's saved frames, with
its match report's intel, as the app's re-scoring does (no callouts: the Overwolf app has no voice).
One JSON line per match."""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from r6playbook.app.service import Service, _json
from r6playbook.cli import load_frames
from r6playbook.callouts import available_maps
from r6playbook.pipeline import compute_match
sys.stdout.reconfigure(encoding="utf-8")
ROW_KEYS = ("video_s", "round", "phase", "side", "callout", "room_stable", "clock_est", "enemies_stable", "enemies_alive", "team_alive",
            "health_stable", "ammo_1_stable", "secondary_stable", "secondary_row")
s = Service()
rows_h = s._history_matches()
linked, _ = s._links(rows_h)
only = sys.argv[2:]
for m in rows_h:
    f = Path(m["prefix"] + "_frames.csv")
    if not f.exists() or (only and str(m["id"]) not in only):
        continue
    rep = linked.get(m["id"])
    meta = _json(Path(m["prefix"] + "_meta.json"))
    mp = meta.get("map") if meta.get("map") in available_maps() else None
    rows = load_frames(f)
    r = compute_match(rows, mp, None, None, None, log=lambda *a: None, replay=(rep or {}).get("intel"))
    out = {k: r[k] for k in ("map_name", "events", "fights", "plays", "items", "rounds", "totals", "replay_fixes")}
    out["enemies"] = {str(k): v for k, v in r["enemies"].items()}
    out["sites"] = {str(k): list(v) for k, v in r["sites"].items()}
    out["lineups"] = {str(k): v for k, v in r["lineups"].items()}
    out["loadouts"] = {str(k): [lo.operator, lo.gadget] for k, lo in r["loadouts"].items()}
    out["rows"] = [{k: x.get(k) for k in ROW_KEYS} for x in r["rows"]]
    print(json.dumps({"id": m["id"], "prefix": m["prefix"], "map": mp, "replay": bool(rep), "out": out}, ensure_ascii=False, default=str))
