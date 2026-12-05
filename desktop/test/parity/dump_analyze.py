"""The Python oracle for test/parity/analyze.test.ts: analyze_rows on copies of some scans (no
callouts), written into argv[2]/<n>/; prints {n: prefix} of what it wrote."""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from r6playbook.app.service import Service, _json
from r6playbook.cli import analyze_rows, load_frames
from r6playbook.callouts import available_maps
sys.stdout.reconfigure(encoding="utf-8")
out_dir, ids = Path(sys.argv[2]), sys.argv[3:]
s = Service()
rows_h = s._history_matches()
linked, _ = s._links(rows_h)
done = {}
for m in rows_h:
    if str(m["id"]) not in ids:
        continue
    d = out_dir / str(m["id"])
    d.mkdir(parents=True, exist_ok=True)
    name = Path(m["prefix"]).name
    for suf in ("_frames.csv", "_meta.json"):
        if Path(m["prefix"] + suf).exists():
            shutil.copy(m["prefix"] + suf, d / (name + suf))
    prefix = str(d / name)
    meta = _json(Path(prefix + "_meta.json"))
    mp = meta.get("map") if meta.get("map") in available_maps() else None
    import io, contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        analyze_rows(load_frames(Path(prefix + "_frames.csv")), prefix, mp, None, None, video=None, callouts=None,
                     replay=linked.get(m["id"]), callouts_on=False)
    done[m["id"]] = prefix
print(json.dumps(done))
