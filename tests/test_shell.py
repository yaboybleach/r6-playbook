"""The link to the desktop shell (r6playbook.app.shell): events, quit, the given token."""
import json
import subprocess
import sys
import threading
import time

from r6playbook.app.server import make_server
from r6playbook.app.shell import Shell, watch_parent
from tests.test_app import _req, service, wait_for  # noqa: F401  (the service fixture)


def test_events_come_out_in_order_and_take_waits():
    sh = Shell()
    t0 = time.monotonic()
    assert sh.take(0.2) == [] and time.monotonic() - t0 >= 0.15
    sh.emit("show")
    sh.emit("notify", title="Match saved", text="x.mp4")
    assert sh.take(1) == [{"kind": "show"}, {"kind": "notify", "title": "Match saved", "text": "x.mp4"}]
    threading.Timer(0.1, lambda: sh.emit("caller")).start()
    assert sh.take(5) == [{"kind": "caller"}]          # a long poll ends as soon as one comes


def test_the_shell_gives_the_token_and_reaches_events_and_quit(service):  # noqa: F811
    srv = make_server(service, port=0, token="shell-token-1234567890")
    port = srv.server_address[1]
    try:
        assert srv.token == "shell-token-1234567890"
        assert _req(port, "/api/shell/events", {"wait": 0}, token=srv.token)[0] == 404   # not headless
        service.shell = Shell()
        quit_calls = []
        service.quit_fn = lambda: quit_calls.append(1)
        service.shell.emit("show")
        assert _req(port, "/api/shell/events", {"wait": 0})[0] == 403                   # no token
        code, body = _req(port, "/api/shell/events", {"wait": 0}, token=srv.token)
        assert code == 200 and json.loads(body)["events"] == [{"kind": "show"}]
        code, body = _req(port, "/api/shell/quit", {}, token=srv.token)
        assert code == 200 and wait_for(lambda: quit_calls == [1])
    finally:
        srv.shutdown()


def test_a_short_token_is_replaced(service):  # noqa: F811
    srv = make_server(service, port=0, token="short")
    try:
        assert srv.token != "short" and len(srv.token) >= 16
    finally:
        srv.shutdown()


def test_watch_parent_fires_when_the_process_ends():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.5)"])
    gone = threading.Event()
    watch_parent(p.pid, gone.set)
    assert gone.wait(10)
    p.wait()


def test_the_shell_hands_over_a_recording(service, tmp_path):  # noqa: F811
    srv = make_server(service, port=0, token="shell-token-1234567890")
    port = srv.server_address[1]
    try:
        videos = tmp_path / "videos"
        (videos / "Overwolf").mkdir(parents=True)
        service.settings["replays"] = str(videos)
        service.settings["auto_scan"] = False           # (no scan started in a test)
        ok = videos / "Overwolf" / "R6Playbook_12-03-2026_20-06-51.mp4"
        ok.write_bytes(b"x")
        outside = tmp_path / "elsewhere.mp4"
        outside.write_bytes(b"x")
        post = lambda v: _req(port, "/api/recording/new", {"video": str(v)}, token=srv.token)  # noqa: E731
        assert post(outside)[0] == 400                                        # not in the recordings folder
        assert post(videos / "Overwolf" / "missing.mp4")[0] == 400
        assert post(ok.with_suffix(".json"))[0] == 400
        assert _req(port, "/api/recording/new", {"video": str(ok)})[0] == 403  # no token
        code, body = post(ok)
        assert code == 200 and json.loads(body) == {"queued": False}
        assert service.info["last_saved"]["name"] == ok.name
    finally:
        srv.shutdown()


def test_keys_and_buttons_drive_the_shells_recorder(service):  # noqa: F811
    srv = make_server(service, port=0, token="shell-token-1234567890")
    port = srv.server_address[1]
    try:
        service.shell, service.shell_records = Shell(), True
        state = lambda **b: _req(port, "/api/shell/recorder", b, token=srv.token)  # noqa: E731
        assert service.mark_match("toggle") == "off"                  # Siege isn't running
        assert state(siege=True, in_match=False)[0] == 200
        st = json.loads(_req(port, "/api/status")[1])["recorder"]
        assert st["state"] == "recording" and st["in_match"] is False and st["recorder"] == "overwolf"
        assert service.mark_match("toggle") == "start"
        assert service.record_toggle() == "on"
        from datetime import datetime, timedelta, timezone
        utc = (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat().replace("+00:00", "Z")
        state(siege=True, in_match=True, started=utc)                 # the shell's clock: UTC
        st = json.loads(_req(port, "/api/status")[1])["recorder"]
        assert st["in_match"] is True and 85 <= st["elapsed_s"] <= 100   # shown in local time
        assert service.mark_match("toggle") == "end"
        assert service.record_toggle() == "off"
        service.stop_recorder(wait=120)                               # quitting: the shell finishes it itself
        kinds = [(e["kind"], e.get("what")) for e in service.shell.take(0)]
        assert kinds == [("record", "start"), ("record", "start"), ("record", "end"), ("record", "end")]
        assert service.state == "off"                                 # this app's own recorder never ran
        state(siege=False)
        assert json.loads(_req(port, "/api/status")[1])["recorder"]["state"] == "waiting"
    finally:
        srv.shutdown()


def test_settings_privacy_manage_reaches_the_shell(service):  # noqa: F811
    srv = make_server(service, port=0, token="shell-token-1234567890")
    port = srv.server_address[1]
    try:
        assert json.loads(_req(port, "/api/status")[1])["shell"] is False   # the section stays hidden
        assert _req(port, "/api/shell/privacy", {}, token=srv.token)[0] == 404
        service.shell = Shell()
        assert json.loads(_req(port, "/api/status")[1])["shell"] is True
        assert _req(port, "/api/shell/privacy", {})[0] == 403                # no token
        assert _req(port, "/api/shell/privacy", {}, token=srv.token)[0] == 200
        assert service.shell.take(0) == [{"kind": "privacy"}]
    finally:
        srv.shutdown()


def test_the_overwolf_app_has_no_phone_access(service):  # noqa: F811
    srv = make_server(service, port=0, token="shell-token-1234567890")
    port = srv.server_address[1]
    try:
        assert json.loads(_req(port, "/api/status")[1])["edition"] == "desktop"
        service.shell = Shell()
        assert json.loads(_req(port, "/api/status")[1])["edition"] == "overwolf"
        assert _req(port, "/api/phone/pair", {}, token=srv.token)[0] == 404
        applied = []
        service.phone.apply = lambda *a: applied.append(a)
        assert service.save_settings({"phone": True})["phone"] is False and applied == []
    finally:
        srv.shutdown()


def test_the_tour_pauses_the_shells_ad_rail(service):  # noqa: F811
    srv = make_server(service, port=0, token="shell-token-1234567890")
    port = srv.server_address[1]
    try:
        code, body = _req(port, "/api/shell/ui", {"tour": True}, token=srv.token)
        assert code == 200 and json.loads(body) == {"shell": False}     # the desktop app: nothing to do
        service.shell = Shell()
        _req(port, "/api/shell/ui", {"tour": True}, token=srv.token)
        _req(port, "/api/shell/ui", {"tour": False}, token=srv.token)
        assert service.shell.take(0) == [{"kind": "tour", "on": True}, {"kind": "tour", "on": False}]
    finally:
        srv.shutdown()


def test_the_in_game_playbook(service, monkeypatch):  # noqa: F811
    plays = {"plays": [
        {"id": "a", "name": "Fast Hit", "side": "attack", "map": "", "fav": True, "kind": "hit", "summary": "go", "here": {"verdict": "new", "n": 0}},
        {"id": "b", "name": "Kafe 2F", "side": "attack", "map": "Kafe Dostoyevsky", "fav": True, "kind": "hit", "summary": "", "here": {"verdict": "recommended", "n": 9}},
        {"id": "c", "name": "Other map", "side": "attack", "map": "Bank", "fav": True, "kind": "hit", "summary": "", "here": {}},
        {"id": "d", "name": "Not starred", "side": "attack", "map": "", "fav": False, "kind": "hit", "summary": "", "here": {}},
        {"id": "e", "name": "Hidden", "side": "attack", "map": "", "fav": True, "hidden": True, "kind": "hit", "summary": "", "here": {}},
        {"id": "f", "name": "Defense one", "side": "defense", "map": "", "fav": True, "kind": "hold", "summary": "", "here": {}}]}
    seen = {}
    monkeypatch.setattr(service, "playbook", lambda m, s, site: seen.update(map=m, side=s) or plays)
    monkeypatch.setattr(service, "caller_slots", lambda: {"attack": [{"id": "a", "n": 1}, {"id": "b", "n": 2}], "defense": []})
    v = service.overlay_view("KAFE DOSTOYEVSKY", "attack")
    assert seen == {"map": "Kafe Dostoyevsky", "side": "attack"} and v["map"] == "Kafe Dostoyevsky"
    assert [(p["name"], p["slot"]) for p in v["plays"]] == [("Kafe 2F", 2), ("Fast Hit", 1)]   # works here first
    assert service.overlay_view(None, "sideways")["side"] == "attack"
    assert service.save_settings({"overlay": False})["overlay"] is False
