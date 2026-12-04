"""The app's service and local server (r6playbook.app), headless: a stand-in recorder, no window,
no tray, no capture."""
import json
import threading
import time
from datetime import datetime
import urllib.error
import urllib.request
import sys
from pathlib import Path

import pytest

from r6playbook.app import service as svc
from r6playbook.app.server import make_server


def fake_record(root, stop, on_state, log, after, **kw):
    """Stands in for r6playbook.recorder.record: waits, 'records', saves when stopped."""
    on_state("waiting", {})
    log("waiting for Rainbow Six Siege")
    on_state("recording", {"folder": str(root / "session_x"), "started": datetime.now().isoformat(timespec="seconds"), "monitor": "DISPLAY1"})
    stop.wait(5)
    on_state("finishing", {})
    path = root / "r6playbook_test.mp4"
    on_state("saved", {"path": str(path)})
    after(path)
    on_state("stopped", {})


@pytest.fixture
def service(tmp_path):
    s = svc.Service(settings_path=tmp_path / "settings.json", record_fn=fake_record,
                    scans_dir=tmp_path / "recorded", db=tmp_path / "history.db",
                    replay_store=tmp_path / "replay_store")                            # nothing in the real out/
    s.settings["replays"] = str(tmp_path / "replays")
    s.settings["auto_scan"] = False
    s._game_running = lambda: False                     # as if Siege were closed (scans wait for that)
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
    assert service.saved and service.saved[-1].endswith("r6playbook_test.mp4")
    assert any("waiting" in line for line in service.status()["log"])


def test_saved_recordings_are_scanned_when_auto_scan_is_on(service, tmp_path):
    calls = []
    service._scan_cmd = lambda video, out: calls.append((video, out)) or ["cmd", "/c", "exit", "0"]
    service.settings["auto_scan"] = True
    service.start_recorder()
    assert wait_for(lambda: service.state == "recording")
    service.stop_recorder(wait=3)
    assert wait_for(lambda: calls)                       # queued, then run (Siege "closed")
    assert calls[0][0].endswith("r6playbook_test.mp4")
    assert calls[0][1].startswith(str(tmp_path / "recorded"))
    assert not (svc.ROOT / "out" / "recorded" / "r6playbook_test_scan.log").exists()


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
        r.add_header("X-R6PLAYBOOK-Token", token)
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


def fake_scan(folder, name, video, map_name="house", total=12):
    """What r6playbook scan writes for one match."""
    folder.mkdir(parents=True, exist_ok=True)
    pre = folder / name
    (folder / (name + "_meta.json")).write_text(json.dumps({"video": str(video), "map": map_name, "rounds": 2, "total": total}))
    (folder / (name + "_fights.csv")).write_text("round,side,outcome,start_s\n1,defense,won,100\n2,attack,died,300\n")
    (folder / (name + "_rounds.csv")).write_text("round,side,fights,scored,total\n1,defense,1,1,5\n2,attack,1,1,7\n")
    (folder / (name + "_plays.csv")).write_text("play,round,side,fight,start_s,fight_start_s,clock,room,outcome,score,reasons\n"
                                              "1,1,defense,1,85,100,170,Lobby,won,3,engagement +3\n")
    (folder / (name + "_items.csv")).write_text("round,video_s,clock,item,gadget,score,reasons\n")
    (folder / (name + "_report.html")).write_text("<html>report</html>")
    return pre


def test_scans_show_up_in_matches_once(service, tmp_path):
    video = tmp_path / "r6playbook_11-27-2026_20-02-16.mp4"
    video.write_bytes(b"0123456789" * 100)
    fake_scan(service.scans_dir, video.stem, video)
    assert service.sync_history() == 1
    assert service.sync_history() == 0                         # already there, unchanged
    [m] = service.matches()
    assert (m["map"], m["played"], m["rounds"], m["score"], m["fights"], m["video"], m["report"]) == \
        ("House", "2026-11-27", 2, 12, 2, True, True)
    assert m["sides"] == "1 defense, 1 attack"
    d = service.match_detail(m["id"])
    assert d["plays"][0]["start_s"] == 100 and d["plays"][0]["score"] == 3
    assert [r["total"] for r in d["rounds"]] == [5, 7]
    assert service.match_file(m["id"], "video") == video
    assert service.match_file(999, "video") is None


def test_a_finished_scan_is_added_to_matches(service, tmp_path):
    video = tmp_path / "r6playbook_11-27-2026_21-00-00.mp4"
    video.write_bytes(b"x")
    service._scan_cmd = lambda v, out: ["cmd", "/c", "exit", "0"]
    fake_scan(service.scans_dir, video.stem, video)            # as if the scan had written it
    service.scan(str(video))
    assert wait_for(lambda: len(service.matches()) == 1, 10)


def test_match_api_report_and_video_with_ranges(server, service, tmp_path):
    srv, port = server
    video = tmp_path / "r6playbook_11-27-2026_20-02-16.mp4"
    video.write_bytes(bytes(range(256)) * 4)
    fake_scan(service.scans_dir, video.stem, video)
    code, body = _req(port, "/api/matches/refresh", {}, token=srv.token)
    assert code == 200 and json.loads(body)["added"] == 1
    mid = json.loads(_req(port, "/api/matches")[1])[0]["id"]
    assert json.loads(_req(port, f"/api/match/{mid}")[1])["map"] == "House"
    assert _req(port, f"/report/{mid}")[1] == b"<html>report</html>"
    r = urllib.request.Request(f"http://127.0.0.1:{port}/video/{mid}", headers={"Range": "bytes=10-19"})
    with urllib.request.urlopen(r, timeout=5) as resp:
        assert resp.status == 206 and resp.headers["Content-Range"] == "bytes 10-19/1024"
        assert resp.read() == bytes(range(10, 20))
    assert _req(port, "/video/999")[0] == 404
    assert _req(port, "/api/match/999")[0] == 404


def test_scans_wait_while_siege_is_open(service, tmp_path):
    calls = []
    service._scan_cmd = lambda video, out: calls.append(video) or ["cmd", "/c", "exit", "0"]
    playing = [True]
    service._game_running = lambda: playing[0]
    svc.SCAN_POLL_S, old = 0.05, svc.SCAN_POLL_S
    try:
        service.queue_scan(str(tmp_path / "m1.mp4"))
        time.sleep(0.3)
        assert calls == [] and service.status()["scans"][-1]["queued"]
        playing[0] = False                               # Siege closed
        assert wait_for(lambda: calls == [str(tmp_path / "m1.mp4")])
    finally:
        svc.SCAN_POLL_S = old


def test_match_state_is_shown_while_recording(service):
    service._set("recording", {"mode": "match", "started": "2026-11-27T21:00:00"})
    service._on_state("match", {"in_match": True, "since": "2026-11-27T21:05:00"})
    r = service.status()["recorder"]
    assert r["state"] == "recording" and r["in_match"] is True and r["match_since"] == "2026-11-27T21:05:00"
    service._on_state("saved", {"path": "C:/x/r6playbook_a.mp4"})
    assert service.status()["recorder"]["state"] == "recording" and service.saved == ["C:/x/r6playbook_a.mp4"]
    assert service.save_settings({"mode": "bogus"})["mode"] == "match"
    assert service.save_settings({"mode": "session"})["mode"] == "session"


def test_stopped_scans_are_not_failed_and_resume_next_time(service, tmp_path):
    import subprocess
    import sys
    replays = tmp_path / "replays"
    replays.mkdir()
    for name in ("done", "stopped", "failed"):
        (replays / f"r6playbook_{name}.mp4").write_bytes(b"x")
    service.scans_dir.mkdir(parents=True)
    (service.scans_dir / "r6playbook_done_fights.csv").write_text("round\n")
    (service.scans_dir / "r6playbook_failed_scan.failed").write_text("exit code 1\n")
    assert [Path(v).name for v in service.unscanned()] == ["r6playbook_stopped.mp4"]
    # a scan that would run for a minute: stopping it kills it and doesn't mark it failed
    service._scan_cmd = lambda video, out: [sys.executable, "-c", "import time; time.sleep(60)"]
    job = service.scan(str(replays / "r6playbook_stopped.mp4"))
    assert service.stop_scans() == 1
    assert wait_for(lambda: job["proc"].poll() is not None, 10)
    assert wait_for(lambda: any("scan stopped" in line for line in service.status()["log"]), 5)
    assert not (service.scans_dir / "r6playbook_stopped_scan.failed").exists()
    service.settings["auto_scan"] = True
    service._game_running = lambda: True                  # Siege open: queued, not started
    assert service.resume_scans() == 1 and service.waiting_scans == [str(replays / "r6playbook_stopped.mp4")]
    service.stop_scans()


def test_processes_the_app_starts_end_with_it(tmp_path):
    """A stand-in app process confines itself, starts a long-running child, then dies without
    cleaning up: Windows must end the child with it."""
    import subprocess
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows job objects")
    pid_file = tmp_path / "child.pid"
    code = ("import subprocess, sys, os;"
            "from r6playbook.app.confine import confine_children;"
            "assert confine_children();"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)']);"
            f"open(r'{pid_file}', 'w').write(str(p.pid));"
            "os._exit(0)")                                  # no cleanup at all
    subprocess.run([sys.executable, "-c", code], cwd=str(svc.ROOT), timeout=60, check=True)
    child = int(pid_file.read_text())

    def alive(pid):
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    assert wait_for(lambda: not alive(child), 10), "the child outlived the app"


def _replays(service, tmp_path, names):
    folder = tmp_path / "replays"
    folder.mkdir(exist_ok=True)
    service.settings["replays"] = str(folder)
    service.scans_dir.mkdir(parents=True, exist_ok=True)
    for i, n in enumerate(names):
        f = folder / f"{n}.mp4"
        f.write_bytes(b"x" * 10)
        import os
        os.utime(f, (1_800_000_000 + i, 1_800_000_000 + i))      # later names are newer
    return folder


def test_scan_list_shows_each_recordings_status(service, tmp_path):
    import sys
    folder = _replays(service, tmp_path, ["a_done", "b_failed", "c_new", "d_running", "e_queued"])
    (service.scans_dir / "a_done_fights.csv").write_text("round\n")
    (service.scans_dir / "b_failed_scan.failed").write_text("x")
    (service.scans_dir / "b_failed_scan.log").write_text("reading\nRuntimeError: could not recognise the HUD layout\n")
    service._game_running = lambda: True                 # Siege open: queued scans wait
    service._scan_cmd = lambda video, out: [sys.executable, "-c", "import time; time.sleep(60)"]
    service.scan(str(folder / "d_running.mp4"))
    (service.scans_dir / "d_running_progress.json").write_text('{"stage": "reading", "done": 0, "total": 0}')
    (service.scans_dir / "d_running_progress.json.p0").write_text('{"stage": "reading", "done": 50, "total": 100}')
    service.queue_scan(str(folder / "e_queued.mp4"))
    d = service.scan_list()
    st = {r["name"]: r for r in d["recordings"]}
    assert [r["name"] for r in d["recordings"]][0] == "e_queued.mp4"            # newest first
    assert st["a_done.mp4"]["status"] == "scanned"
    assert st["b_failed.mp4"]["status"] == "failed" and "HUD layout" in st["b_failed.mp4"]["why"]
    assert st["c_new.mp4"]["status"] == "not scanned"
    assert st["d_running.mp4"]["status"] == "scanning" and st["d_running.mp4"]["progress"]["percent"] == 34 and "eta_s" in st["d_running.mp4"]
    assert st["e_queued.mp4"]["status"] == "queued" and d["held"] is True and st["e_queued.mp4"]["eta_s"] >= st["d_running.mp4"]["eta_s"]
    service.stop_scans()


def test_chosen_recordings_are_queued_and_can_be_cancelled(service, tmp_path):
    folder = _replays(service, tmp_path, ["a", "b", "c"])
    (service.scans_dir / "b_scan.failed").write_text("x")
    service._game_running = lambda: True
    assert service.queue_names(["a.mp4", "b.mp4", "../../secret.mp4", "nope.mp4", "a.mp4"]) == 2
    assert [Path(v).name for v in service.waiting_scans] == ["a.mp4", "b.mp4"]
    assert not (service.scans_dir / "b_scan.failed").exists()           # retried on request
    assert service.cancel_scan("a.mp4") is True
    assert [Path(v).name for v in service.waiting_scans] == ["b.mp4"]
    assert (service.scans_dir / "a_scan.skip").exists()
    assert "a.mp4" not in [Path(v).name for v in service.unscanned()]   # not picked up again on its own
    assert service.queue_names(["a.mp4"]) == 1 and not (service.scans_dir / "a_scan.skip").exists()
    assert service.cancel_scan(r"..\..\x.mp4") is False
    service.stop_scans()


def test_cancelling_a_running_scan_stops_it(service, tmp_path):
    import sys
    folder = _replays(service, tmp_path, ["a"])
    service._scan_cmd = lambda video, out: [sys.executable, "-c", "import time; time.sleep(60)"]
    job = service.scan(str(folder / "a.mp4"))
    assert service.cancel_scan("a.mp4") is True
    assert wait_for(lambda: job["proc"].poll() is not None, 10)
    assert wait_for(lambda: any("scan cancelled" in line for line in service.status()["log"]), 5)
    assert service.scan_list()["recordings"][0]["status"] == "not scanned"


def test_scans_api(server, service, tmp_path):
    srv, port = server
    _replays(service, tmp_path, ["a"])
    service._game_running = lambda: True
    assert json.loads(_req(port, "/api/scans")[1])["recordings"][0]["status"] == "not scanned"
    assert _req(port, "/api/scans/queue", {"names": ["a.mp4"]})[0] == 403              # needs the token
    code, body = _req(port, "/api/scans/queue", {"names": ["a.mp4"]}, token=srv.token)
    assert json.loads(body)["queued"] == 1
    assert json.loads(_req(port, "/api/scans")[1])["recordings"][0]["status"] == "queued"
    code, body = _req(port, "/api/scans/cancel", {"name": "a.mp4"}, token=srv.token)
    assert json.loads(body)["cancelled"] is True


def test_progress_files_add_up(tmp_path):
    from r6playbook import progress
    path = str(tmp_path / "x_progress.json")
    p = progress.Progress(path, "starting")
    assert progress.overall(path)["percent"] == 0
    p.set("reading")
    a, b = progress.Progress(progress.part_path(path, 0), "reading", 100), progress.Progress(progress.part_path(path, 1), "reading", 100)
    a.done = 100; a._flush()
    b.done = 50; b._flush()
    o = progress.overall(path)
    assert o["stage"] == "reading the HUD" and o["percent"] == round(100 * (0.03 + 0.62 * 0.75))
    p.set("listening")
    assert progress.overall(path)["stage"] == "listening for callouts"
    p.set("analysis")
    assert progress.overall(path)["percent"] == 98
    progress.clear(path)
    assert progress.overall(path) is None and not list(tmp_path.glob("x_progress*"))


def test_scan_listens_for_callouts(tmp_path, monkeypatch):
    """The scan's listening step writes <out>_callouts.csv; a failure there keeps the scan going."""
    from r6playbook import audio, cli
    rows = [{"video_s": 0.0}, {"video_s": 1.0}]
    monkeypatch.setattr(cli, "listen_parts", lambda rows, m=None: [(0.0, 2.0, None)])
    seen = {}

    def fake_listen(video, parts, model, device, phrases_out=None):
        seen["args"] = (video, parts)
        phrases_out.append({"video_s": 1.0, "end_s": 1.5, "text": "Let's hit B", "words": 3, "conf": 0.9})
        return [{"video_s": 1.0, "source": "team", "kind": "call", "value": "Ash · Bar"}]
    monkeypatch.setattr(audio, "listen", fake_listen)
    calls = cli.scan_listen("v.mp4", rows, None, tmp_path / "x")
    assert len(calls) == 1 and seen["args"] == ("v.mp4", [(0.0, 2.0, None)])
    assert (tmp_path / "x_callouts.csv").exists()
    assert "Let's hit B" in (tmp_path / "x_phrases.csv").read_text(encoding="utf-8")      # every mic phrase kept

    def broken(*a, **k):
        raise RuntimeError("no audio")
    monkeypatch.setattr(audio, "listen", broken)
    assert cli.scan_listen("v.mp4", rows, None, tmp_path / "y") is None
    assert not (tmp_path / "y_callouts.csv").exists()


def test_home_shows_the_last_match_and_its_session(server, service, tmp_path):
    srv, port = server
    assert json.loads(_req(port, "/api/home")[1]) == {"match": None}
    for stamp, m, total in (("11-27-2026_16-00-00", "oregon", 4), ("11-27-2026_20-02-16", "calypsocasino", 30),
                            ("11-27-2026_20-40-00", "house", 12)):
        video = tmp_path / f"r6playbook_{stamp}.mp4"
        video.write_bytes(b"x")
        fake_scan(service.scans_dir, video.stem, video, m, total)
    last = service.scans_dir / "r6playbook_11-27-2026_20-40-00"
    Path(str(last) + "_plays.csv").write_text(
        "play,round,side,start_s,clock,room,outcome,score,reasons\n"
        "1,1,defense,100,152,2F Office,won,10,engagement +6: 2 clean kill(s): no damage taken within 2 s; initiative +1: shot first\n"
        "2,2,attack,300,68,1F Lobby,died,-4,info +1: a teammate called out ash; engagement -3: died without returning fire (no shots); initiative -1: caught: took damage before firing\n")
    Path(str(last) + "_items.csv").write_text('round,video_s,score,reasons\n1,90,3,"""Ash in Lobby pushing"" at 1:15: operator ash (missing health)"\n')
    Path(str(last) + "_callouts.csv").write_text("video_s,source,kind,operators,locations,actions,health,text\n"
                                                "90,mic,call,ash,Lobby,pushing,,Ash in Lobby pushing\n95,team,call,,,,,\n")
    service.sync_history()
    h = json.loads(_req(port, "/api/home")[1])
    m = h["match"]
    assert (m["map"], m["score"], m["at"]) == ("House", 12, "2026-11-27T20:40")
    assert [s["map"] for s in h["session"]] == ["Calypso Casino", "House"]        # 16:00 is over 3 h before
    assert [r["best"] for r in h["rounds"]] == [False, True]
    titles = [(x["title"], x["sub"]) for x in h["moments"]]
    assert titles[0] == ("Double kill in 2F Office", "R1 · 2:32 · 2 clean kills, shot first")
    assert ("Your call", "R1 · 1:15 · “Ash in Lobby pushing”") in titles
    assert titles[-1] == ("Died in 1F Lobby", "R2 · 1:08 · died without returning fire, took damage before firing")
    assert m["best"]["t"] == 100
    assert h["calls"] == {"heard": True, "mine": 1, "team": 1, "complete": 1,
                          "quotes": [{"text": "Ash in Lobby pushing", "t": 90, "parts": ["operators", "locations", "actions"]}]}
    assert _req(port, f"/thumb/{m['id']}/12.0")[0] == 404          # not a real video: no picture, no error
    assert _req(port, f"/thumb/{m['id']}/abc")[0] == 400


def test_every_mic_phrase_is_kept_whole():
    from r6playbook.audio import mic_phrases
    w = lambda t, word, p=0.9: {"t": t, "end": t + 0.3, "word": word, "p": p}
    words = [w(10.0, " Let's"), w(10.4, " hit"), w(10.8, " B."), w(20.0, " Default"), w(20.4, " and"), w(20.8, " wait")]
    got = mic_phrases(words)
    assert [p["text"] for p in got] == ["Let's hit B.", "Default and wait"]
    assert got[0]["video_s"] == 10.0 and got[0]["end_s"] == 11.1 and got[1]["words"] == 3


def test_replays_join_matches_and_unrecorded_ones_are_limited(server, service, tmp_path, monkeypatch):
    from r6playbook import dissect
    from tests.test_replays import make_match
    monkeypatch.setattr(dissect, "available", lambda: False)                # synthetic headers: no decoder
    srv, port = server
    src = tmp_path / "MatchReplay"
    make_match(src / "Match-2026-11-27_20-02-00-1", [(0, 0), (1, 0), (2, 0), (3, 0)], world=999000000001,
               when="2026-11-27-20-04-57")                                  # recorded below; map unknown to the lists
    make_match(src / "Match-2026-11-27_21-34-00-1", [(0, 0), (0, 1), (1, 1), (1, 2)], world=413779563590,
               when="2026-11-27-21-35-32")                                  # not recorded
    service.settings["replay_folder"] = str(src)
    video = tmp_path / "r6playbook_11-27-2026_20-02-16.mp4"
    video.write_bytes(b"x")
    fake_scan(service.scans_dir, video.stem, video, "house", 30)
    service.sync_history()
    assert service.sync_replays() == 2                                      # Siege "closed" in the fixture
    ms = json.loads(_req(port, "/api/matches")[1])
    assert [m["map"] for m in ms] == ["Bank", "House"]                      # newest first
    bank, house = ms
    assert bank["limited"] and bank["id"] == "rMatch-2026-11-27_21-34-00-1" and bank["result"]["won"] is False
    assert not house["limited"] and house["result"] == {"won": True, "final": [3, 0], "match_type": "Ranked", "season": "Y11S3", "queue_known": True}
    d = json.loads(_req(port, "/api/match/" + bank["id"])[1])
    assert d["limited"] and [r["won"] for r in d["replay"]] == [False, True, False] and d["team"][0]["me"]
    assert _req(port, "/api/match/rMatch-../../etc")[0] == 404
    assert bank["stats"]["sides"] and not bank["stats"]["intel"]           # no round intel: results only
    assert d["stats"]["line"]["rounds"] == 3 and d["stats"]["team"][0]["me"]
    hist = json.loads(_req(port, "/api/history")[1])
    assert [m["map"] for m in hist["matches"]] == ["Bank", "House"] and hist["missing_intel"] == 2
    assert hist["trends"]["windows"][-1]["wins"] == 1
    h = json.loads(_req(port, "/api/home")[1])
    assert h["match"]["limited"] and h["match"]["map"] == "Bank"            # the last match wasn't recorded
    assert [x["map"] for x in h["session"]] == ["House", "Bank"] and h["session"][0]["score"] == 30
    from r6playbook import replays
    assert replays.learned_maps(service.replay_store) == {"999000000001": "House"}


def test_outplayed_recordings_are_named_by_their_end():
    m = {"prefix": "out/batch/Rainbow 6 Siege_11-21-2026_6-16-45-988",
         "video": "E:/x/Outplayed/Rainbow 6 Siege_11-21-2026_6-16-45-988.mp4"}
    assert svc.ends_named(m) and svc.played_at(m) == datetime(2026, 11, 21, 6, 16, 45)
    assert not svc.ends_named({"prefix": "out/recorded/r6playbook_11-27-2026_22-31-57", "video": "replays/r6playbook_11-27-2026_22-31-57.mp4"})


def test_window_settings_choose_the_monitor_and_how_it_opens(service, monkeypatch):
    from r6playbook.app import main
    s = service.save_settings({"window_start": "sideways", "window_monitor": "2"})
    assert s["window_start"] == "normal" and s["window_monitor"] == 2
    assert service.save_settings({"window_start": "tray", "window_monitor": ""})["window_monitor"] is None
    assert main.window_options({"window_start": "minimized", "window_monitor": 2}, tray=True) == \
        {"monitor": 2, "minimized": True, "hidden": False}
    assert main.window_options({"window_start": "tray"}, tray=True)["hidden"] is True
    assert main.window_options({"window_start": "tray"}, tray=False) == \
        {"monitor": None, "minimized": True, "hidden": False}           # no tray icon: never hidden for good


def test_window_screen_matches_the_recorders_monitor_numbers(monkeypatch):
    import types
    import webview
    from r6playbook.app import main
    from r6playbook.capture import displays
    O = lambda l, t, p: types.SimpleNamespace(left=l, top=t, primary=p)
    S = lambda x, y: types.SimpleNamespace(x=x, y=y)
    monkeypatch.setattr(displays, "outputs", lambda: [O(1920, 0, False), O(0, 0, True), O(0, 1080, False)])
    monkeypatch.setattr(webview, "screens", [S(0, 0), S(1920, 0), S(0, 1080)])
    assert (main.window_screen(1).x, main.window_screen(1).y) == (0, 0)        # 1 = main
    assert (main.window_screen(2).x, main.window_screen(2).y) == (0, 1080)     # then left to right, top first
    assert (main.window_screen(3).x, main.window_screen(3).y) == (1920, 0)
    assert main.window_screen(9) is None and main.window_screen(None) is None


def test_a_finished_scan_renames_the_recording_by_date_time_and_map(service, tmp_path):
    replays = Path(service.settings["replays"])
    replays.mkdir(parents=True)
    video = replays / "r6playbook_11-27-2026_22-31-57.mp4"
    video.write_bytes(b"x")
    fake_scan(service.scans_dir, video.stem, video, "outback", 58)
    service.sync_history()
    new = Path(service.rename_scanned(str(video)))
    assert new.name == "2026-11-27_22-31 Outback.mp4" and new.exists() and not video.exists()
    assert (service.scans_dir / "2026-11-27_22-31 Outback_fights.csv").exists()
    assert not list(service.scans_dir.glob("r6playbook_11-27-2026_22-31-57_*"))
    assert json.loads((service.scans_dir / "2026-11-27_22-31 Outback_meta.json").read_text())["video"] == str(new)
    service.sync_history()
    [m] = service.matches()
    assert (m["name"], m["played"], m["at"], m["video"]) == ("2026-11-27_22-31 Outback", "2026-11-27", "2026-11-27T22:31", True)
    assert service.rename_scanned(str(new)) is None                       # named already
    outside = tmp_path / "Rainbow 6 Siege_11-21-2026_6-16-45-988.mp4"   # another program's recording: left alone
    outside.write_bytes(b"x")
    assert service.rename_scanned(str(outside)) is None and outside.exists()


def test_scans_can_be_deleted_with_or_without_the_recording(server, service):
    srv, port = server
    replays = Path(service.settings["replays"])
    replays.mkdir(parents=True)
    for stem in ("2026-11-27_20-02 House", "2026-11-27_21-02 Bank"):
        (replays / (stem + ".mp4")).write_bytes(b"x")
        fake_scan(service.scans_dir, stem, replays / (stem + ".mp4"))
    service.sync_history()
    assert len(service.matches()) == 2
    assert _req(port, "/api/scans/delete", {"names": ["2026-11-27_20-02 House.mp4"]})[0] == 403      # needs the token
    code, body = _req(port, "/api/scans/delete", {"names": ["2026-11-27_20-02 House.mp4"]}, token=srv.token)
    assert json.loads(body) == {"scans": 1, "videos": 0, "skipped": []}
    assert (replays / "2026-11-27_20-02 House.mp4").exists()                                    # the video stays
    assert not (service.scans_dir / "2026-11-27_20-02 House_fights.csv").exists()
    assert str(replays / "2026-11-27_20-02 House.mp4") not in service.unscanned()            # not rescanned by itself
    assert [m["map"] for m in service.matches()] == ["House"] and service.matches()[0]["name"].endswith("Bank")
    r = service.delete_scans(["2026-11-27_21-02 Bank.mp4", "../../evil.mp4"], with_video=True)
    assert r == {"scans": 1, "videos": 1, "skipped": []} and not (replays / "2026-11-27_21-02 Bank.mp4").exists()
    assert service.matches() == []


def test_tip_examples_link_to_their_match(tmp_path, monkeypatch):
    from r6playbook import tips
    t = tips.Tip("x", "X", "tip", "e", "a", 5, 0.5, 0.1, 0.9, 1.0, ["Bank 2026-11-27 R1 0:00"], [], "",
                 [(None, 12.5)], [])
    from r6playbook import history
    t.bad_refs = [(history._key("/p/match"), 12.5)]          # fights carry the stored prefix
    monkeypatch.setattr(tips, "find_tips", lambda rows: [t])
    db = tmp_path / "h.db"
    con = history.connect(db)
    con.execute("insert into matches (prefix, video, map, played) values (?, ?, ?, ?)", (history._key("/p/match"), "", "bank", ""))
    con.commit()
    con.close()
    got = svc.tips_summary(db)["tips"][0]["bad"]
    assert got == [{"text": "Bank 2026-11-27 R1 0:00", "id": 1, "t": 12.5}]


def test_match_page_round_intel_places_events_and_checks_recorded_rounds(tmp_path):
    import csv as _csv
    from tests.test_dissect import fb, raw_round
    from r6playbook import dissect
    pre = str(tmp_path / "m")
    with open(pre + "_frames.csv", "w", newline="") as f:
        w = _csv.DictWriter(f, ["video_s", "round", "phase", "clock_s"])
        w.writeheader()
        for v, c in [(100, 180), (130, 150), (160, 120)]:
            w.writerow({"video_s": v, "round": 2, "phase": "action", "clock_s": c})
    with open(pre + "_fights.csv", "w", newline="") as f:
        w = _csv.DictWriter(f, ["round", "kills", "outcome"])
        w.writeheader()
        w.writerow({"round": 2, "kills": 1, "outcome": "won"})
    with open(pre + "_rounds.csv", "w", newline="") as f:
        w = _csv.DictWriter(f, ["round", "side"])
        w.writeheader()
        w.writerow({"round": 2, "side": "defense"})
    intel = dissect.match_intel({"rounds": [raw_round(0, [fb("Kill", "me", "bad1", t=170)]),
                                            raw_round(1, [fb("Kill", "me", "bad2", t=140)])], "stats": []})
    got = svc._intel({"intel": intel}, pre)
    assert [r["round"] for r in got["intel"]] == [1, 2]
    assert got["intel"][1]["events"][0]["video_s"] == 140.0 and got["intel"][0]["events"][0]["video_s"] is None
    assert [c["round"] for c in got["checks"]] == [2] and got["checks"][0]["ok"]   # round 1 wasn't recorded
    assert svc._intel({"intel": None}, pre) == {"intel": [], "team_stats": [], "checks": []}


def test_callouts_setting_is_checked_and_shapes_what_is_shown(service):
    assert service.save_settings({"callouts": "minimal"})["callouts"] == "minimal"
    assert service.save_settings({"callouts": "loud"})["callouts"] == "full"
    said = '"Game room, rotate." at 1:57: location Game Room, action rotate (missing operator, health)'
    assert svc.say(said, "full") == said
    assert svc.say(said, "minimal") == "Callout at 1:57: location Game Room, action rotate (missing operator, health)"
    assert svc.say(said, "hidden") == svc.say(said, "off") == "Callout at 1:57"
    html_ = '<span>+1 &quot;Game room.&quot; at 1:57: location Game Room</span>'
    assert svc.say(html_, "hidden", escaped=True) == "<span>+1 Callout at 1:57</span>"
    assert svc.call_words(said) == "Game Room · rotate"


def test_home_calls_follow_the_callouts_setting(tmp_path):
    import csv as _csv
    path = tmp_path / "m_callouts.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = _csv.DictWriter(f, ["video_s", "source", "kind", "value", "operators", "locations", "actions", "health", "text"])
        w.writeheader()
        w.writerow({"video_s": 10, "source": "mic", "kind": "call", "value": "ash|game room|push", "operators": "ash",
                    "locations": "game room", "actions": "push", "text": "uh Ash is like in game room pushing"})
    assert svc._calls(str(path), mode="full")["quotes"][0]["text"] == "uh Ash is like in game room pushing"
    assert svc._calls(str(path), mode="minimal")["quotes"][0]["text"] == "ash · game room · push"
    assert svc._calls(str(path), mode="hidden")["quotes"] == [] and svc._calls(str(path), mode="hidden")["mine"] == 1
    assert svc._calls(str(path), mode="off")["heard"] is False


def test_playlist_folds_the_replay_into_the_scans_rows(tmp_path):
    import csv as _csv

    def write(name, fields, rows):
        with open(tmp_path / f"m_{name}.csv", "w", newline="", encoding="utf-8") as f:
            w = _csv.DictWriter(f, fields)
            w.writeheader()
            w.writerows(rows)
    write("plays", ["round", "fight_start_s", "clock", "outcome", "room", "kills", "score", "reasons"],
          [{"round": 2, "fight_start_s": 140, "clock": 40, "outcome": "won", "room": "Attic", "kills": 1, "score": 3, "reasons": "x"}])
    write("items", ["round", "video_s", "clock", "item", "score", "reasons"],
          [{"round": 2, "video_s": 130, "clock": 50, "item": "callout", "score": 1,
            "reasons": '"Attic." at 0:50: location Attic (missing operator, action, health)'}])
    write("events", ["video_s", "clock_s", "round", "phase", "event", "detail", "source", "value"],
          [{"video_s": 141, "clock_s": 39, "round": 2, "phase": "action", "event": "popup", "detail": "Kill"}])
    write("rounds", ["round", "side", "total"], [{"round": 2, "side": "defense", "total": 4}])
    kill = {"t": 39, "clock": "0:39", "type": "kill", "by": "You", "by_team": "us", "target": "Enemy Ash",
            "target_team": "them", "by_me": True, "on_me": False, "video_s": 141.5}
    other = dict(kill, by="mate", by_me=False, video_s=150.0, clock="0:30")
    intel = [{"round": 2, "won": True, "role": "defense", "me": {"kills": 1, "died": False}, "events": [kill, other]},
             {"round": 1, "won": False, "role": "defense", "me": {"kills": 0, "died": True}, "events": []}]
    pl = svc._playlist(str(tmp_path / "m"), intel, [], "full")
    assert [r["round"] for r in pl] == ["1", "2"] and pl[0]["recorded"] is False
    rows = pl[1]["rows"]
    assert [(r["src"], r["kind"]) for r in rows] == [("scan", "call"), ("scan", "play"), ("scan", "kill"), ("replay", "kill")]
    assert rows[2]["confirmed"]["target"] == "Enemy Ash"            # the replay confirms the scan's kill
    hidden = svc._playlist(str(tmp_path / "m"), intel, [], "hidden")[1]["rows"]
    assert hidden[0]["what"] == "Callout at 0:50"
    assert not any(r["kind"] == "call" for r in svc._playlist(str(tmp_path / "m"), intel, [], "off")[1]["rows"])


def test_scans_skip_listening_when_callouts_are_off(service, monkeypatch):
    seen, real = [], svc.subprocess.Popen
    monkeypatch.setattr(svc.subprocess, "Popen", lambda cmd, **kw: seen.append(cmd) or real([sys.executable, "-c", "pass"], **kw))
    service._default_scan_cmd = True
    video = Path(service.settings["replays"]) / "a.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"x")
    service.settings["callouts"] = "off"
    service.scan(str(video))
    service.settings["callouts"] = "hidden"
    service.scan(str(video))
    assert seen[0][-1] == "--no-listen" and "--no-listen" not in seen[1]
    for j in service.scans:
        j["proc"].wait()


def test_round_outcomes_and_plans_reach_the_round_history(tmp_path):
    import csv as _csv
    from r6playbook import history
    from r6playbook.cli import round_outcomes, write_csv
    totals = [{"round": 1, "side": "defense", "total": 3}, {"round": 2, "side": "defense", "total": -1}]
    intel = {"rounds": [{"round": 1, "won": True, "win_condition": "eliminated the other team", "plant": None,
                         "first_blood": {"by_team": "us"}, "me": {"kills": 2, "died": False}}]}
    plans = [{"round": 1, "kind": "setup / hold"}, {"round": 1, "kind": "setup / hold"}, {"round": 1, "kind": "rotate / retake"}]
    round_outcomes(totals, intel, plans)
    assert totals[0]["won"] == 1 and totals[0]["first_blood"] == "us" and totals[0]["plans"] == "setup / hold|rotate / retake"
    assert totals[1]["won"] == "" and totals[1]["plans"] == ""           # no report for round 2
    pre = tmp_path / "m"
    write_csv(Path(str(pre) + "_rounds.csv"), totals)
    write_csv(Path(str(pre) + "_fights.csv"), [{"round": 1, "outcome": "won"}])
    con = history.connect(tmp_path / "h.db")
    history.ingest(con, str(pre))
    got = history.rounds(con)
    assert [(r["round"], r["won"], r["plans"]) for r in got] == [("1", "1", "setup / hold|rotate / retake"), ("2", "", "")]


def test_plan_rows_follow_the_callouts_setting(tmp_path):
    import csv as _csv
    pre = tmp_path / "m"
    with open(str(pre) + "_plans.csv", "w", newline="", encoding="utf-8") as f:
        w = _csv.DictWriter(f, ["round", "phase", "clock_s", "video_s", "kind", "who", "match", "text"])
        w.writeheader()
        w.writerow({"round": 2, "phase": "action", "clock_s": 80, "video_s": 300, "kind": "rotate / retake",
                    "who": "team", "match": "rotate", "text": "uh yeah you guys rotate to kitchen"})
    with open(str(pre) + "_events.csv", "w", newline="", encoding="utf-8") as f:
        w = _csv.DictWriter(f, ["video_s", "clock_s", "round", "phase", "event", "detail", "source", "value"])
        w.writeheader()
        w.writerow({"video_s": 300, "clock_s": 80, "round": 2, "phase": "action", "event": "callout",
                    "detail": "mic: uh yeah you guys rotate to kitchen", "source": "mic", "value": "rotate"})
    rows = {m: svc._playlist(str(pre), [], [], m)[0] for m in ("full", "minimal", "hidden")}
    texts = {m: [x["what"] for x in r["rows"]] for m, r in rows.items()}
    assert texts["full"] == ["You called “uh yeah you guys rotate to kitchen” · plan: rotate / retake"]   # no duplicate "You said"
    assert texts["minimal"] == ["Plan: rotate / retake · “rotate” (to the team)"]
    assert texts["hidden"] == ["Plan call: rotate / retake"]
    assert rows["full"]["plans"] == [{"kind": "rotate / retake", "who": "team", "clock": "1:20"}]
    assert svc._playlist(str(pre), [], [], "off") == [] or not any(x["kind"] == "plan" for r in svc._playlist(str(pre), [], [], "off") for x in r["rows"])


def test_data_moves_from_out_once(tmp_path):
    import sqlite3
    from r6playbook import paths
    old, new = tmp_path / "repo" / "out", tmp_path / "local" / "R6 Playbook"
    (old / "recorded").mkdir(parents=True)
    (old / "app_settings.json").write_text('{"replays": "F:/videos"}', encoding="utf-8")
    (old / "recorded" / "m_fights.csv").write_text("round\n", encoding="utf-8")
    con = sqlite3.connect(old / "history.db")
    con.execute("CREATE TABLE matches (id INTEGER PRIMARY KEY, prefix TEXT, video TEXT)")
    con.execute("INSERT INTO matches (prefix, video) VALUES (?, ?)", (str(old / "recorded" / "m"), "F:/videos/m.mp4"))
    con.execute("INSERT INTO matches (prefix, video) VALUES (?, ?)", ("E:/elsewhere/x", "E:/x.mp4"))
    con.commit()
    con.close()
    assert paths.migrate(old, new, log=lambda *_: None)
    assert (new / "recorded" / "m_fights.csv").exists() and (old / "MOVED.txt").exists()
    assert (old / "app_settings.json").exists()                          # the old copy stays as a backup
    got = [r[0] for r in sqlite3.connect(new / "history.db").execute("SELECT prefix FROM matches ORDER BY id")]
    assert got == [str(new / "recorded" / "m"), "E:/elsewhere/x"]
    assert not paths.migrate(old, new, log=lambda *_: None)              # only once


def test_playbook_folders_and_stars(service):
    v = service.playbook("Bank", "attack")
    assert v["plays"] and all(p["folder"] == "basic" and p["fav"] is False for p in v["plays"])
    first = v["plays"][0]["id"]
    assert service.play_favorite({"id": first, "on": True})["favorites"] == [first]
    v = service.playbook("Bank", "attack")
    assert [p["id"] for p in v["plays"] if p["fav"]] == [first]
    with pytest.raises(ValueError):
        service.play_favorite({"id": "p-nope", "on": True})
    assert service.play_favorite({"id": first, "on": False})["favorites"] == []


def test_recorder_saving_state_log_file_and_diagnostics(tmp_path, monkeypatch):
    import zipfile
    from r6playbook.app import service as svc
    monkeypatch.setattr(svc, "game_running", lambda: False)
    s = svc.Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db",
                    replay_store=tmp_path / "r", playbook_dir=tmp_path, profile_path=tmp_path / "p.json",
                    phone_devices=tmp_path / "d.json")
    shown = []
    s.notify_fn = lambda title, text: shown.append((title, text))
    s._set("recording", {"mode": "match", "in_match": False})
    s._on_state("saving", {"saving": {"replays": False}, "quiet": True})
    assert s.info["replays_found"] is False and "no replay folder" in s.log[-1]
    s._on_state("saving", {"saving": {"match_since": "2026-12-02T20:00:00", "progress": 0.0, "step": "saving"}})
    s._on_state("saving", {"saving": {"progress": 0.5, "step": "saving"}, "quiet": True})
    assert s.status()["recorder"]["saving"]["progress"] == 0.5 and s.state == "recording"
    s._on_state("saved", {"path": str(tmp_path / "R6Playbook_x.mp4")})
    s._on_state("saving", {"saving": None})
    r = s.status()["recorder"]
    assert "saving" not in r and r["last_saved"]["name"] == "R6Playbook_x.mp4" and shown == [("Match saved", "R6Playbook_x.mp4")]
    log = (tmp_path / "logs" / "recorder.log").read_text(encoding="utf-8")
    assert "match over: saving it" in log and "saved R6Playbook_x.mp4" in log
    s.settings["replays"] = str(tmp_path / "videos")
    z = s.diagnostics(tmp_path / "dl")
    with zipfile.ZipFile(z) as zf:
        names = set(zf.namelist())
        info = json.loads(zf.read("info.json"))
    assert {"info.json", "recent.log", "recorder.log"} <= names
    assert info["settings"]["replays"] == "<path>" and info["recorder"]["state"] == "recording"
    assert "videos" not in json.dumps(info["settings"])                  # folder paths aren't sent


def test_replay_folder_chosen_in_settings_wins(tmp_path):
    from r6playbook import replays
    assert replays.find_folder(tmp_path) == tmp_path
    assert replays.folder_kind(Path(r"D:\Steam\steamapps\common\x")) == "Steam"
    assert replays.folder_kind(Path(r"D:\Games\Ubisoft\Rainbow Six\MatchReplay")) == "Ubisoft Connect"


def test_mark_match_toggles_start_and_end(service):
    from r6playbook.capture.matchwatch import MatchTracker
    assert service.mark_match() == "off"                            # recorder not on

    class Sess:
        mode, tracker, marks = "match", MatchTracker(), []

        def mark(self, what):
            self.marks.append(what)
            return True
    sess = Sess()
    service._control = {"session": sess}
    alive = threading.Event()
    service._thread = threading.Thread(target=alive.wait)          # a recorder thread that is running
    service._thread.start()
    assert service.mark_match() == "start" and sess.marks == ["start"]
    sess.tracker.begin(0.0, 1.0, "manual")
    assert service.mark_match() == "end" and sess.marks[-1] == "end"
    sess.mode = "session"
    assert service.mark_match() == "session"
    alive.set()


def test_a_build_without_voice_keeps_callouts_off(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "VOICE", False)
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"callouts": "full"}))
    assert svc.load_settings(p)["callouts"] == "off"
    assert svc.clean_settings({"callouts": "minimal"}, svc.load_settings(p))["callouts"] == "off"
    monkeypatch.setattr(svc, "VOICE", True)
    assert svc.load_settings(p)["callouts"] == "full"


def test_without_voice_matches_keep_their_callout_points(service, tmp_path, monkeypatch):
    from r6playbook.report import REPORT_V
    video = tmp_path / "m.mp4"
    video.write_bytes(b"x")
    pre = fake_scan(service.scans_dir, "2026-12-03_19-18 Outback", video)
    Path(str(pre) + "_frames.csv").write_text("video_s,round\n1,1\n")
    meta = Path(str(pre) + "_meta.json")
    meta.write_text(json.dumps({**json.loads(meta.read_text()), "callouts_scored": True, "report_v": REPORT_V}))
    service.sync_history()
    ran = []
    monkeypatch.setattr(svc.subprocess, "run", lambda *a, **k: ran.append(a) or None)
    monkeypatch.setattr(svc, "VOICE", False)
    service.settings["callouts"] = "off"                 # forced: nothing can be heard
    assert service.reanalyse() == 0 and ran == []         # the match keeps its callout points


def test_layouts_are_checked():
    L = svc.clean_layout({"tabs": {"order": ["home", "team", "bad id!"], "hidden": ["team", "settings", "home"]},
                          "pages": {"home": [{"id": "home.last", "x": 99, "y": -3, "w": 40, "h": 0}, {"id": 5}],
                                    "no pe!": [{"id": "x", "x": 0, "y": 0, "w": 1, "h": 1}]},
                          "seen": ["home.last", "home.tips"]})
    assert L["tabs"] == {"order": ["home", "team"], "hidden": ["team"]}       # Home and Settings can't be hidden
    assert L["pages"] == {"home": [{"id": "home.last", "x": 11, "y": 0, "w": 12, "h": 1}]}
    assert L["seen"] == ["home.last", "home.tips"]
    assert svc.clean_layout("x") is None
    assert svc.clean_settings({"layout": None, "tour_done": 1}, svc.DEFAULTS)["tour_done"] is True
