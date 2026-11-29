"""The live page's data and server (r6playbook.live), from hand-made frame rows: no screen or video."""
import json
import urllib.request

from r6playbook.live import LiveSession, serve, view_state
from r6playbook.pipeline import compute_match
from tests.test_fights import attack_round as _round


def attack_round():
    """test_fights' round with the room as raw OCR text too (the full analysis reads rooms from it)."""
    return [{**r, "callout_raw": r.get("callout") or ""} for r in _round()]


def test_view_state_from_a_match():
    m = compute_match(attack_round(), "outback", log=lambda *_: None)
    s = view_state(m)
    assert s["now"]["round"] == 1 and s["now"]["side"] == "attack" and s["now"]["map"] == "Outback"
    assert len(s["plays"]) == 1 and s["plays"][0]["stages"]["utility"] == 2 and s["plays"][0]["room"] == "1F Kitchen"
    assert any(e["text"] == "you died (killed by enemyguy)" for e in s["recent"])
    assert s["rounds"][0]["round"] == 1 and s["match_total"] == s["rounds"][0]["total"]


class _Src:
    label, fps = "test", 2.0

    def __iter__(self):
        return iter(())


def test_the_page_serves_the_state(tmp_path):
    session = LiveSession(_Src(), out=str(tmp_path / "t"), log=lambda *_: None)
    session.rows = attack_round()
    session.analyse()
    srv = serve(session, "127.0.0.1", 0)
    try:
        port = srv.server_address[1]
        state = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/state").read())
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode()
    finally:
        srv.shutdown()
    assert state["now"]["side"] == "attack" and state["status"]["source"] == "test"
    assert "r6playbook live" in page


def test_menus_before_the_hud_dont_stop_the_session(tmp_path, monkeypatch):
    import numpy as np
    from r6playbook import live
    monkeypatch.setattr(live, "LAST_LAYOUT", tmp_path / "layout.txt")
    menu = np.full((720, 1280, 3), 40, np.uint8)            # no HUD: fits no layout

    class Menus(_Src):
        def __iter__(self):
            return iter([(i * 0.5, menu) for i in range(30)])
    session = LiveSession(Menus(), out=str(tmp_path / "t"), log=lambda *_: None)
    session.run()
    assert session.layout is None and "error" not in session.state
    assert session.state["status"]["phase"] in ("waiting for the in-game HUD", "finished")


def test_fights_are_read_faster():
    from r6playbook.live import ScreenSource, fight_signal
    assert fight_signal({"ammo_1": 30, "health": 100}, {"ammo_1": 27, "health": 100})
    assert fight_signal({"health": 100}, {"health": 60})
    assert fight_signal(None, {"popups": "Kill"})
    assert not fight_signal({"ammo_1": 27}, {"ammo_1": 30})          # a reload isn't a fight
    s = ScreenSource(2.0)
    s.boost(10.0)
    assert s.boost_until == 16.0


def test_parallel_scan_parts_sit_on_the_sampling_grid(monkeypatch):
    from r6playbook import reader
    seen = []

    class FakePool:
        def __init__(self, n):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def map(self, fn, parts):
            seen.extend(parts)
            return [[{"video_s": p[2]}] for p in parts]
    import concurrent.futures
    monkeypatch.setattr(concurrent.futures, "ProcessPoolExecutor", FakePool)
    rows = reader.scan_parallel("v.mp4", 2.0, 0.0, 100.0, "3x2_stretched", True, False, 4)
    starts = [p[2] for p in seen]
    assert len(seen) == 4 and starts[0] == 0.0 and all(abs(s * 2 - round(s * 2)) < 1e-9 for s in starts)
    assert all(seen[i][3] < seen[i + 1][2] for i in range(3))            # no overlap
    assert [r["video_s"] for r in rows] == sorted(starts)
