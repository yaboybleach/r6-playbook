"""The Python oracle for the report pages: each match's report through say() in every callouts mode, as hashes."""
import hashlib, json, sys
sys.path.insert(0, sys.argv[1])
from r6playbook.app import service as svc
from r6playbook.app.service import Service
s = Service()
out = {}
for m in s.matches():
    if not isinstance(m["id"], int) or not m["report"]:
        continue
    f = s.match_file(m["id"], "report")
    text = f.read_text(encoding="utf-8")
    out[m["id"]] = {mode: hashlib.sha256(svc.say(text, mode, escaped=True).encode("utf-8")).hexdigest()
                    for mode in ("full", "minimal", "off")}
print(json.dumps(out))
