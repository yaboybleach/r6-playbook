"""The Python oracle for test/parity/detail.test.ts: every match page (Service.match_detail and
replay_detail) in every callouts mode."""
import json, sys
sys.path.insert(0, sys.argv[1])
from r6playbook.app.service import Service
sys.stdout.reconfigure(encoding="utf-8")
s = Service()
out = []
for m in s.matches():
    for mode in ("full", "minimal", "off"):
        if isinstance(m["id"], int):
            d = s.match_detail(m["id"], mode)
        else:
            d = s.replay_detail(m["id"][1:], mode)
        out.append({"id": m["id"], "mode": mode, "page": d})
print(json.dumps(out, ensure_ascii=False, default=str))
