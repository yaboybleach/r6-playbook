"""The Python oracle for test/parity/boards.test.ts: board_get for every play on a few maps, the
blueprint library, blueprint name matching, and board cleaning."""
import json, sys
sys.path.insert(0, sys.argv[1])
from r6playbook import boards
from r6playbook.app.service import Service
sys.stdout.reconfigure(encoding="utf-8")
s = Service()
plays = [p["id"] for p in s.playbook()["all"]][:40]
names = ["Bank 2F.png", "bank_basement.jpg", "Bank/1st floor.png", "Kafe - Roof.webp", "R6S_Maps_CalypsoCasino_1F.png",
         "r6-maps-oregon-blueprint-4.jpg", "r6-maps-oregon-blueprint-1.jpg", "r6-maps-oregon-blueprint-5.jpg", "__MACOSX/._bank.png",
         "clubhouse 3rd floor.png", "nighthaven-labs-b.png", "Villa/garage.png", "random.png", "Theme Park ground floor.jpg", "chalet-bsmt.jpg"]
board = {"floors": [{"id": "f1", "name": "  1F  ", "image": "x.jpg", "w": "1920"}, {"id": "bad id!"}, {"id": "f1"}],
         "steps": [{"id": "s1", "title": "Prep", "text": "  go  "}],
         "items": [{"kind": "path", "floor": "f1", "pts": [[0.123456, 2], [-1, "0.5"]], "step": "s1", "label": " a  b ", "id": "p1"},
                   {"kind": "path", "floor": "f1", "pts": [[0.1, 0.1]]}, {"kind": "op", "floor": "f9", "pts": [[0, 0]]},
                   {"kind": "drone", "floor": "f1", "pts": [["x", 1], [0.3, 0.7]], "id": "d1"}]}
out = {"gets": [], "view": s.blueprints_view(), "match": s.blueprints_match(names),
       "clean": boards.clean(board, "p-1", "Bank")}
for m in ("Bank", "Clubhouse", None):
    for pid in plays:
        try:
            out["gets"].append({"args": [pid, m], "page": s.board_get(pid, m)})
        except boards.BoardError as e:
            out["gets"].append({"args": [pid, m], "error": str(e)})
print(json.dumps(out, ensure_ascii=False, default=str))
