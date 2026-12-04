"""The Python oracle for test/parity/matches.test.ts: the match list (Service.matches) on the real data."""
import json, sys
sys.path.insert(0, sys.argv[1])
from r6playbook.app.service import Service
sys.stdout.reconfigure(encoding="utf-8")
print(json.dumps(Service().matches(), ensure_ascii=False, default=str))
