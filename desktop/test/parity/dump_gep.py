"""The Python oracle for test/parity/gep.test.ts: every match in the real game event logs, as records."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from r6playbook import gep_match as g
logs = Path(os.environ["LOCALAPPDATA"]) / "R6 Playbook" / "gep"
out = {}
for f in sorted(logs.glob("*.jsonl")):
    recs = g.read_log(f)
    out[f.name] = [g.to_record(m, f, g._recordings(recs), None) for m in g.matches(recs) if m.rounds]
sys.stdout.reconfigure(encoding="utf-8")
print(json.dumps(out, ensure_ascii=False))
