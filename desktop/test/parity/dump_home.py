"""The Python oracle for test/parity/home.test.ts: Home (each callouts mode), History (each scope,
each queue, the newest season) and Scrims."""
import json, sys
sys.path.insert(0, sys.argv[1])
from r6playbook.app.service import Service
sys.stdout.reconfigure(encoding="utf-8")
s = Service()
out = {"home": {m: s.home(m) for m in ("full", "minimal", "off")}, "history": [], "scrims": s.scrims_view()}
base = s.match_history("all")
for scope in ("ranked", "scrims", "all", "bogus"):
    out["history"].append({"args": [scope, None, None], "page": s.match_history(scope)})
for q in base["queues"]:
    out["history"].append({"args": ["all", q, None], "page": s.match_history("all", q)})
for se in base["seasons"][:2]:
    out["history"].append({"args": ["ranked", None, se], "page": s.match_history("ranked", None, se)})
print(json.dumps(out, ensure_ascii=False, default=str))
