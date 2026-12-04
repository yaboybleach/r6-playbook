"""The Python oracle for test/parity/team.test.ts: the Team tab (no snapshot refresh), weekly
reports, film room, focus, messages, team folder view, layouts, overlay views and the snapshot."""
import json, sys
sys.path.insert(0, sys.argv[1])
from r6playbook import snapshot
from r6playbook.app.service import Service
sys.stdout.reconfigure(encoding="utf-8")
s = Service()
out = {"team": s.team_view(refresh=False), "film": s.team_film(), "focus": s.team_focus(), "messages": s.messages_view(),
       "teamfolder": s.teamfolder_view(), "layouts": s.layouts_view(), "weeks": []}
w = s.team_week()
out["weeks"].append({"start": None, "page": w})
for start in w["weeks"][:4] + ["2026-01-07", "bad"]:
    out["weeks"].append({"start": start, "page": s.team_week(start)})
out["overlay"] = [{"args": [m, side], "page": s.overlay_view(m, side)} for m in (None, "BANK", "KAFE DOSTOYEVSKY", "CLUBHOUSE", "NIGHTHAVEN LABS")
                  for side in ("attack", "defense", None)]
snap = snapshot.build(s)
snap.pop("made", None)
out["snapshot"] = snap
print(json.dumps(out, ensure_ascii=False, default=str))
