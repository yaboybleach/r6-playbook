"""tools/gep_log.py: reading the desktop shell's game event logs."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import gep_log  # noqa: E402


def write(tmp_path, recs):
    p = tmp_path / "2026-12-03_20-00-00.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\nnot json\n", encoding="utf-8")
    return p


def test_summary_and_timeline(tmp_path, capsys):
    p = write(tmp_path, [
        {"ms": 0, "type": "note", "key": "features", "value": ["match_info", "roster"]},
        {"ms": 1000, "type": "event", "feature": "match_info", "key": "match_start", "value": ""},
        {"ms": 2000, "type": "info", "feature": "roster", "category": "roster", "key": "roster_0", "value": "{}"},
        {"ms": 3000, "type": "info", "feature": "match_info", "category": "match_info", "key": "map_id", "value": "12"},
        {"ms": 65000, "type": "event", "feature": "match_info", "key": "match_end", "value": ""},
    ])
    recs = gep_log.read(p)
    assert len(recs) == 5 and "not JSON" in capsys.readouterr().err
    s = "\n".join(gep_log.summary(recs))
    assert "5 lines over 0:01:05" in s and "features: match_info, roster" in s
    t = gep_log.timeline(recs)
    assert any("match_start" in x for x in t) and any("map_id: 12" in x for x in t)
    assert not any("roster_0" in x for x in t)                     # roster lines only with --all
    assert any("roster_0" in x for x in gep_log.timeline(recs, everything=True))
    assert gep_log.newest(tmp_path) == p
