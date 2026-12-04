"""The Python oracle for test/parity/coach.test.ts: the Playbook tab (maps x sides, with a site),
Profile, Tips, call tips, caller slots, team play threads, the team view, and difflib ratios."""
import json, sys
sys.path.insert(0, sys.argv[1])
from difflib import SequenceMatcher
from r6playbook import team, replays, profile
from r6playbook.app.service import Service
sys.stdout.reconfigure(encoding="utf-8")
s = Service()
out = {"playbook": [], "profile": s.profile(), "tips": s.tips(), "call_tips": s.call_tips(), "slots": s.caller_slots()}
first = s.playbook()
out["playbook"].append({"args": [None, None, None], "page": first})
for m in first["maps"][:6]:
    for side in ("attack", "defense"):
        page = s.playbook(m, side)
        out["playbook"].append({"args": [m, side, None], "page": page})
        if page["sites"]:
            out["playbook"].append({"args": [m, side, page["sites"][0]], "page": s.playbook(m, side, page["sites"][0])})
team_plays = [p["id"] for p in first["all"] if str(p["id"]).startswith("t-")]
out["threads"] = {pid: s.team_play_thread(pid) for pid in team_plays[:5]}
out["team"] = team.view(s.team_folder(), replays.stored(s.replay_store), profile.load(s.profile_path).get("name"))
words = ["kids dorms", "dorms main hall", "tellers office", "archives", "game room", "cctv", "lobby", "a", "", "aaaa" * 60, "ab" * 120]
out["ratios"] = [[a, b, SequenceMatcher(None, a, b).ratio()] for a in words for b in words]
print(json.dumps(out, ensure_ascii=False, default=str))
