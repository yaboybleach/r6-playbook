"""The app's service and local server (r6hud.app), headless: a stand-in recorder, no window,
no tray, no capture."""
import json
import threading
import time
from datetime import datetime
import urllib.error
import urllib.request

import pytest

from r6hud.app import service as svc
from r6hud.app.server import make_server


def fake_record(root, stop, on_state, log, after, **kw):
    """Stands in for r6hud.recorder.record: waits, 'records', saves when stopped."""
    on_state("waiting", {})
    log("waiting for Rainbow Six Siege")
    on_state("recording", {"folder": str(root / "session_x"), "started": datetime.now().isoformat(timespec="seconds"), "monitor": "DISPLAY1"})
    stop.wait(5)
    on_state("finishing", {})
    path = root / "r6hud_test.mp4"
    on_state("saved", {"path": str(path)})
    after(path)
    on_state("stopped", {})


@pytest.fixture
def service(tmp_path):
    s = svc.Service(settings_path=tmp_path / "settings.json", record_fn=fake_record)
    s.settings["replays"] = str(tmp_path / "replays")
    s.settings["auto_scan"] = False
    return s


def wait_for(cond, t=3.0):
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_recorder_start_stop_and_saved_file(service):
    assert service.start_recorder() is True
    assert wait_for(lambda: service.state == "recording")
    assert service.start_recorder() is False            # already on
    st = service.status()
    assert st["recorder"]["state"] == "recording" and st["recorder"]["elapsed_s"] >= 0
    service.stop_recorder(wait=3)
    assert service.state == "off"
    assert service.saved and service.saved[-1].endswith("r6hud_test.mp4")
    assert any("waiting" in line for line in service.status()["log"])


def test_saved_recordings_are_scanned_when_auto_scan_is_on(service, tmp_path):
    calls = []
    service._scan_cmd = lambda video, out: calls.append((video, out)) or ["cmd", "/c", "exit", "0"]
    service.settings["auto_scan"] = True
    service.start_recorder()
    assert wait_for(lambda: service.state == "recording")
    service.stop_recorder(wait=3)
    assert calls and calls[0][0].endswith("r6hud_test.mp4")


def test_settings_are_cleaned_and_saved(service, tmp_path):
    s = service.save_settings({"fps": 45, "quality": 99, "monitor": "2", "mic": "  ", "watch": 0, "evil": 1})
    assert s["fps"] == 60 and s["quality"] == 35 and s["monitor"] == 2 and s["mic"] is None and s["watch"] is False
    assert "evil" not in s
    assert json.loads((tmp_path / "settings.json").read_text())["monitor"] == 2
    assert svc.load_settings(tmp_path / "settings.json")["quality"] == 35


def _req(port, path, body=None, token=None, host=None):
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=None if body is None else json.dumps(body).encode(),
                               method="GET" if body is None else "POST")
    if token:
        r.add_header("X-R6HUD-Token", token)
    if host:
        r.add_header("Host", host)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@pytest.fixture
def server(service):
    srv = make_server(service, port=0, tips_fn=lambda: {"matches": 0, "fights": 0, "tips": [], "watching": []},
                      devices_fn=lambda: {"mics": [], "monitors": []})
    yield srv, srv.server_address[1]
    service.stop_recorder(wait=3)
    srv.shutdown()


def test_page_carries_the_token_and_the_api_answers(server):
    srv, port = server
    code, html = _req(port, "/")
    assert code == 200 and srv.token.encode() in html and b"__TOKEN__" not in html
    code, body = _req(port, "/api/status")
    assert code == 200 and json.loads(body)["recorder"]["state"] == "off"
    assert _req(port, "/api/tips")[0] == 200


def test_changes_need_the_token_and_this_pc_as_host(server, service):
    srv, port = server
    assert _req(port, "/api/recorder/start", {})[0] == 403                       # no token
    assert _req(port, "/api/recorder/start", {}, token="wrong")[0] == 403
    assert _req(port, "/api/status", host="evil.example")[0] == 403              # DNS rebinding
    assert service.state == "off"
    code, body = _req(port, "/api/recorder/start", {"now": True}, token=srv.token)
    assert code == 200 and json.loads(body)["started"] is True
    assert wait_for(lambda: service.state == "recording")
    assert _req(port, "/api/recorder/stop", {}, token=srv.token)[0] == 200
    assert wait_for(lambda: service.state == "off")
