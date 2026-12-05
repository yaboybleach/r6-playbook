"""The Python oracle for test/parity/service.test.ts. Arguments: the repo, a JSON file of cases, and a
work folder (replays/, recorded/, history.db, app_settings.json) that this side changes.

Prints: settings cleaned, hotkeys, key sounds, scan progress and ETAs, message notes, team folder
names, and a scans scenario on the work folder (the list, unscanned, rename, history sync, delete)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
sys.stdout.reconfigure(encoding="utf-8")
from r6playbook import progress, teamfolder  # noqa: E402
from r6playbook.app import hotkeys, service as svc, sounds  # noqa: E402

cases = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
work = Path(sys.argv[3])
out = {}


def attempt(fn):
    try:
        return {"ok": fn()}
    except Exception as e:                      # noqa: BLE001
        return {"error": type(e).__name__}


old = dict(svc.DEFAULTS, replays="REPLAYS")
out["settings"] = [attempt(lambda c=c: {**svc._clean_settings(c, old), "callouts": "off"}) for c in cases["settings"]]
out["hotkeys_clean"] = [hotkeys.clean(c) for c in cases["hotkeys"]]
out["hotkeys_normal"] = [attempt(lambda c=c: hotkeys.normal(c)) for c in cases["combos"]]
out["sounds"] = {f"{k}_{v}": [int(max(-1.0, min(1.0, x)) * 32767) for x in sounds.samples(k, v)]
                 for k in ("on", "off", "error") for v in (1, 35, 100)}
out["remaining"] = [progress.remaining(*c) for c in cases["remaining"]]
out["overall"] = [progress.overall(str(work / f)) for f in cases["progress_files"]]
out["scan_rate"] = [progress.scan_rate(work / "recorded", jobs=j) for j in (None, 1, 2)]
out["notes"] = [list(svc.message_note(m)) for m in cases["notes"]]
out["safe_names"] = [teamfolder.safe_name(n) for n in cases["names"]]

s = svc.Service(settings_path=work / "app_settings.json", scans_dir=work / "recorded", db=work / "history.db",
                replay_store=work / "replays_store", playbook_dir=work, profile_path=work / "profile.json")
s._game_running = lambda: False
s.scan_jobs = lambda: 1
rel = lambda p: str(Path(p).relative_to(work)).replace("\\", "/") if p else p  # noqa: E731
sc = {"list": s.scan_list(), "unscanned": [rel(v) for v in s.unscanned()]}
sc["renamed"] = [rel(s.rename_scanned(str(work / "replays" / n))) for n in cases["rename"]]
sc["synced"] = s.sync_history()
sc["synced_again"] = s.sync_history()
from r6playbook import history  # noqa: E402
con = history.connect(work / "history.db")
sc["history"] = sorted([rel(m["prefix"]), rel(m["video"]), m["map"], m["played"]] for m in history.matches(con))
con.close()
sc["deleted"] = s.delete_scans(cases["delete"])
sc["list_after"] = s.scan_list()
sc["files"] = sorted(rel(f) for f in work.rglob("*") if f.is_file() and f.suffix != ".db" and "-journal" not in f.name
                     and f.name not in ("recorder.log", "recorder.1.log"))
out["scans"] = sc
print(json.dumps(out, ensure_ascii=False, default=str))
