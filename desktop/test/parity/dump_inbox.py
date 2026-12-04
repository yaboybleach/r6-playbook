"""The Python oracle for test/parity/inbox.test.ts (no API calls: Claude is a stand-in)."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from r6playbook import inbox
sys.stdout.reconfigure(encoding="utf-8")
cases = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
out = {"transcripts": [], "pages": [inbox.page_text(p) for p in cases["pages"]], "prompt": inbox._prompt("TEXT", "Title", "Bank", True),
       "schema": inbox.schema(), "drafts": [inbox.clean_draft(p, {"title": "t", "url": None}) for p in cases["plays"]], "runs": []}
for t in cases["transcripts"]:
    segs = inbox.parse_transcript(t)
    out["transcripts"].append({"segs": segs, "text": inbox.transcript_text(segs) if segs else None})
def fake(text, title, map_hint, video=False):
    return {"plays": cases["plays"], "skipped": "x", "usage": {"input": 1, "output": 2, "cost": 0.1}, "model": "m", "_got": [text, title, map_hint, video]}
for text, url in [(cases["transcripts"][0], "https://youtu.be/abcdefghijk"), ("word " * 60, None), ("short", None)]:
    store = Path(tempfile.mkdtemp()) / "inbox.json"
    it = inbox.start(store, "", url)
    inbox.youtube_title = lambda vid: "A video (Chan)"
    r = inbox.run(store, it["id"], text, url, "Bank", ask=fake)
    for k in ("id", "created"):
        r.pop(k, None)
    out["runs"].append(r)
print(json.dumps(out, ensure_ascii=False))
