import json
import threading
import urllib.error
import urllib.request
from datetime import datetime

import pytest

from r6playbook import snapshot
from r6playbook.app import phone
from r6playbook.app.service import Service, clean_settings, DEFAULTS


def rep(key="Match-2026-11-28_20-00-00-1", started="2026-11-28T20:00:00"):
    t0 = datetime.fromisoformat(started).timestamp()
    return {"key": key, "id": "abc-123", "started": started, "map": "Bank", "match_type": "Ranked",
            "final": [4, 2], "won": True,
            "rounds": [{"round": i + 1, "won": True, "side": "attack", "my_operator": "Grim", "score_after": [i + 1, 0],
                        "team_operators": ["Grim"], "enemy_operators": ["Smoke"]} for i in range(4)],
            "team": [{"name": "Billy", "profile_id": "p1", "me": True, "operators": {"1": "Grim"}},
                     {"name": "Mate", "profile_id": "p2", "me": False, "operators": {"1": "Thermite"}}],
            "intel": {"rounds": []},
            "files": {f"{key}-R0{i + 1}.rec": t0 + 200 * (i + 1) for i in range(4)}}


@pytest.fixture
def service(tmp_path):
    reps = tmp_path / "replays"
    reps.mkdir()
    r = rep()
    (reps / f"{r['key']}.json").write_text(json.dumps(r), encoding="utf-8")
    s = Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db",
                replay_store=reps, playbook_dir=tmp_path, profile_path=tmp_path / "profile.json",
                phone_devices=tmp_path / "devices.json", phone_ip_fn=lambda: "127.0.0.1")
    # not this PC's real Tailscale name and certificate: plain http on 127.0.0.1
    s.phone = phone.PhoneAccess(s, s.phone.devices, ip_fn=lambda: "127.0.0.1", name_fn=lambda: None)
    return s


def test_pairing_is_one_time_and_expires(tmp_path):
    d = phone.Devices(tmp_path / "dev.json")
    code, exp = d.new_code(now=1000)
    assert exp == 1000 + phone.PAIR_S
    assert d.pair("wrong") is None
    key = d.pair(code, "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Version/18.0 Mobile Safari/604.1", now=1001)
    assert key and d.pair(code, now=1002) is None                      # used once
    late, _ = d.new_code(now=2000)
    assert d.pair(late, now=2000 + phone.PAIR_S + 1) is None           # expired
    dev = d.check(key)
    assert dev and dev["name"] == "iPhone · Safari" and dev["perms"] == ["view"]
    assert key not in (tmp_path / "dev.json").read_text()               # only its hash is kept
    assert d.check(key, "call") is None                                 # calling plays: not yet
    assert d.set_perms(dev["id"], ["view", "call", "admin"]) and d.check(key, "call")["perms"] == ["view", "call"]
    assert [x["id"] for x in d.list()] == [dev["id"]] and "key" not in d.list()[0]
    assert d.remove(dev["id"]) and d.check(key) is None and not d.remove(dev["id"])


def test_private_drops_paths_and_video():
    got = phone.private({"a": 1, "video": True, "report": True, "rows": [{"prefix": "C:/x", "b": 2}]})
    assert got == {"a": 1, "rows": [{"b": 2}]}


def test_phone_mode(service):
    assert service.phone_mode() == "hidden"
    service.save_settings({"phone_transcripts": True})
    assert service.phone_mode() == "full"
    service.save_settings({"callouts": "off"})
    assert service.phone_mode() == "off"


def test_settings_clean():
    s = clean_settings({"phone": 1, "phone_port": "80", "snapshot_folder": "  ", "phone_transcripts": 0}, DEFAULTS)
    assert s["phone"] is True and s["phone_port"] == 1024 and s["snapshot_folder"] is None and s["phone_transcripts"] is False


def _get(url, cookie=None):
    req = urllib.request.Request(url, headers={"Cookie": cookie} if cookie else {})
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=5) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def test_phone_server_end_to_end(service):
    service.phone.apply(True, 0)
    try:
        base = service.phone.address
        assert base and base.startswith("http://127.0.0.1:")
        assert _get(base + "api/home")[0] == 401
        assert _get(base)[0] == 401
        assert _get(base + "pair?code=nope")[0] == 403
        link = service.phone.pair_link()
        assert link["url"].startswith(base + "pair?code=") and link["qr"].startswith("<svg")
        code, headers, _ = _get(link["url"])
        assert code == 303 and "HttpOnly" in headers["Set-Cookie"]
        cookie = headers["Set-Cookie"].split(";")[0]
        status, _, body = _get(base + "api/home", cookie)
        assert status == 200 and json.loads(body)["match"]["map"] == "Bank"
        for path in ("api/matches", "api/history", "api/tips", "api/profile", "api/playbook?map=Bank&side=attack", "api/match/rMatch-2026-11-28_20-00-00-1"):
            status, _, body = _get(base + path, cookie)
            assert status == 200, path
            assert '"video"' not in body.decode() and '"report"' not in body.decode(), path
        assert json.loads(_get(base + "api/me", cookie)[2])["transcripts"] is False
        assert b"<nav>" in _get(base, cookie)[2]
        req = urllib.request.Request(base + "api/home", data=b"{}", headers={"Cookie": cookie}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        assert e.value.code == 405
        dev = service.phone.devices.list()[0]
        service.phone.devices.remove(dev["id"])
        assert _get(base + "api/home", cookie)[0] == 401
    finally:
        service.phone.stop()


def test_no_tailscale(tmp_path):
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=tmp_path,
                playbook_dir=tmp_path, profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json",
                phone_ip_fn=lambda: None)
    s.save_settings({"phone": True})
    st = s.phone_status()
    assert st["enabled"] and not st["running"] and st["error"] == "no_tailscale"
    assert s.phone.pair_link()["error"] == "no_tailscale"


def test_snapshot(service, tmp_path):
    drive = tmp_path / "My Drive" / "r6playbook"
    drive.mkdir(parents=True)
    assert service.snapshot()["made"] is None                          # no folder: nothing
    service.settings["snapshot_folder"] = str(drive)
    info = service.snapshot()
    assert info["error"] is None and info["path"].replace("\\", "/").endswith("r6playbook/player-p1/snapshot.json")
    data = json.loads((drive / "player-p1" / "snapshot.json").read_text(encoding="utf-8"))
    assert data["player"] == "Billy" and data["profile_id"] == "p1" and data["version"] == snapshot.VERSION
    assert data["replays"][0]["id"] == "abc-123" and data["replays"][0]["team"][1]["name"] == "Mate"
    assert data["profile"]["effective"]["attack"] is None or isinstance(data["profile"]["effective"]["attack"], str)
    text = json.dumps(data)
    assert '"video"' not in text and '"prefix"' not in text and '"_match"' not in text
    made = info["made"]
    assert service.snapshot()["made"] == made                          # nothing new: not written again
    from r6playbook import playbook as pb
    pb.call("s-fast-hit", "Bank", "attack", path=service.play_calls, store=service.play_store)
    assert service.snapshot()["path"] and service._snap_fp == snapshot.fingerprint(service)
    assert not list((drive / "player-p1").glob("*.part"))
    from r6playbook import profile
    profile.save({"name": "Yak"}, service.profile_path)                 # streamer mode: your chosen name
    service.snapshot()
    assert json.loads((drive / "player-p1" / "snapshot.json").read_text(encoding="utf-8"))["player"] == "Yak"


def test_snapshot_bad_folder(service, tmp_path):
    service.settings["snapshot_folder"] = str(tmp_path / "nowhere" / "deeper" / "r6playbook")
    assert "isn't there" in service.snapshot()["error"]


def test_snapshot_never_makes_the_folder(service, tmp_path):
    """A path that's a little off (no shortcut to the shared folder yet, a typo) used to make a new
    folder in My Drive next to the team folder."""
    (tmp_path / "My Drive").mkdir()
    wrong = tmp_path / "My Drive" / "r6hud"
    service.settings["snapshot_folder"] = str(wrong)
    assert "isn't there" in service.snapshot(force=True)["error"]
    assert not wrong.exists()


def test_save_settings_rejects_a_missing_folder(service, tmp_path, monkeypatch):
    (tmp_path / "My Drive").mkdir()
    monkeypatch.setattr(snapshot, "suggested_folder", lambda: tmp_path / "My Drive" / "R6 Playbook")
    with pytest.raises(ValueError, match="isn't there"):
        service.save_settings({"snapshot_folder": str(tmp_path / "My Drive" / "r6hud tem")})
    assert service.settings.get("snapshot_folder") is None and not (tmp_path / "My Drive" / "r6hud tem").exists()
    team = tmp_path / "My Drive" / "r6hud team"
    team.mkdir()
    assert service.save_settings({"snapshot_folder": f'"{team}"'})["snapshot_folder"] == str(team)   # quotes from Copy as path
    service.save_settings({"snapshot_folder": None})
    sug = tmp_path / "My Drive" / "R6 Playbook"                         # the app's own suggestion: made on save
    assert service.save_settings({"snapshot_folder": str(sug)})["snapshot_folder"] == str(sug) and sug.is_dir()


def test_find_team_folders(tmp_path):
    drive = tmp_path / "My Drive"
    (drive / "Photos").mkdir(parents=True)
    (drive / "r6hud team" / "Releases").mkdir(parents=True)
    (drive / "r6hud team" / "Releases" / "latest.json").write_text("{}", encoding="utf-8")
    shared = tmp_path / "Shared drives" / "Squad" / "Team"
    shared.mkdir(parents=True)
    (shared / "team.json").write_text("{}", encoding="utf-8")
    assert snapshot.find_team_folders(drive) == [drive / "r6hud team", shared]
    assert snapshot.is_team_folder(drive / "r6hud team") and not snapshot.is_team_folder(drive / "Photos")


def test_device_names():
    assert phone.device_name("Mozilla/5.0 (Linux; Android 14) Chrome/130 Mobile Safari/537") == "Android · Chrome"
    assert phone.device_name("Mozilla/5.0 (iPhone) CriOS/130 Mobile Safari/604") == "iPhone · Chrome"
    assert phone.device_name("") == "Phone · browser"


def _self_signed(folder):
    """A throwaway certificate for 127.0.0.1 (openssl), or None where openssl isn't there."""
    import shutil
    import subprocess
    exe = shutil.which("openssl")
    if not exe:
        return None
    crt, key = folder / "t.crt", folder / "t.key"
    p = subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=127.0.0.1",
                        "-keyout", str(key), "-out", str(crt)], capture_output=True)
    return (crt, key) if p.returncode == 0 else None


def test_https_and_offline_worker(tmp_path):
    import ssl
    files = _self_signed(tmp_path)
    if files is None:
        pytest.skip("openssl isn't available")
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=tmp_path, playbook_dir=tmp_path,
                profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json", phone_ip_fn=lambda: "127.0.0.1")
    s.phone = phone.PhoneAccess(s, s.phone.devices, ip_fn=lambda: "127.0.0.1", name_fn=lambda: "pc.tail.ts.net",
                                cert_fn=lambda name: (files, None))
    s.phone.apply(True, 0)
    try:
        st = s.phone_status()
        assert st["https"] and st["address"].startswith("https://pc.tail.ts.net:")
        port = s.phone.port
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        def get(path, cookie=None):
            req = urllib.request.Request(f"https://127.0.0.1:{port}{path}", headers={"Cookie": cookie} if cookie else {})
            opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), NoRedirect)
            try:
                with opener.open(req, timeout=5) as r:
                    return r.status, dict(r.headers), r.read()
            except urllib.error.HTTPError as e:
                return e.code, dict(e.headers), e.read()
        code, headers, body = get("/sw.js")
        assert code == 200 and b"caches" in body and headers["Content-Type"].startswith("text/javascript")
        assert get("/api/home")[0] == 401
        link = s.phone.pair_link()["url"]
        code, headers, _ = get("/pair?" + link.split("?", 1)[1])
        assert code == 303 and "Secure" in headers["Set-Cookie"]
        cookie = headers["Set-Cookie"].split(";")[0]
        assert get("/", cookie)[0] == 200 and b'serviceWorker' in get("/", cookie)[2]
    finally:
        s.phone.stop()


def test_no_certificate_means_http(tmp_path):
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=tmp_path, playbook_dir=tmp_path,
                profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    s.phone = phone.PhoneAccess(s, s.phone.devices, ip_fn=lambda: "127.0.0.1", name_fn=lambda: "pc.tail.ts.net",
                                cert_fn=lambda name: (None, "HTTPS isn't enabled for this tailnet"))
    s.phone.apply(True, 0)
    try:
        st = s.phone.status()
        assert not st["https"] and st["https_error"].startswith("HTTPS") and st["address"].startswith("http://127.0.0.1:")
    finally:
        s.phone.stop()


def _post(url, body, cookie=None, header=True):
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = cookie
    if header:
        h["X-R6-Phone"] = "1"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_phone_calls_plays_only_when_allowed(service):
    from r6playbook import playbook as pb
    service.phone.apply(True, 0)
    try:
        base = service.phone.address
        code, headers, _ = _get(service.phone.pair_link()["url"])
        cookie = headers["Set-Cookie"].split(";")[0]
        call = {"play_id": "s-fast-hit", "map": "Bank", "side": "attack", "site": ""}
        assert _post(base + "api/call", call)[0] == 401                          # not paired
        code, body = _post(base + "api/call", call, cookie)
        assert code == 403 and "only view" in body["error"]                      # paired, view only
        dev = service.phone.devices.list()[0]
        service.phone.devices.set_perms(dev["id"], ["view", "call"])
        assert _post(base + "api/call", call, cookie, header=False)[0] == 403    # not from the app's page
        code, c = _post(base + "api/call", call, cookie)
        assert code == 200 and c["source"] == "phone" and c["play_id"] == "s-fast-hit"
        assert [x["id"] for x in pb.calls(service.play_calls)] == [c["id"]]
        assert json.loads(_get(base + "api/me", cookie)[2])["perms"] == ["view", "call"]
        assert _post(base + "api/call", {"play_id": "nope"}, cookie)[0] == 400
        other = pb.call("s-fast-hit", "Bank", "attack", path=service.play_calls, store=service.play_store)
        assert _post(base + "api/uncall", {"id": other["id"]}, cookie)[0] == 403  # not this phone's call
        assert _post(base + "api/uncall", {"id": c["id"]}, cookie) == (200, {"removed": True})
        assert [x["id"] for x in pb.calls(service.play_calls)] == [other["id"]]
        code, t = 200, json.loads(_get(base + "api/team", cookie)[2])
        assert "error" in t or not t.get("folder_ok")                             # no team folder in the test
    finally:
        service.phone.stop()


def test_phone_team_hides_folders(service, monkeypatch):
    monkeypatch.setattr(service, "team_view", lambda refresh=True: {
        "folder": "H:/My Drive/team", "folder_ok": True, "candidates": [{"name": "x"}],
        "snapshots": [{"player": "Dawson", "made": "2026-11-29T10:00:00", "folder": "H:/My Drive/team/player-1"}],
        "players": [{"name": "Dawson", "snapshot": "H:/My Drive/team/player-1/snapshot.json"}]})
    t = phone.phone_team(service)
    assert "folder" not in t and "candidates" not in t and "H:/" not in json.dumps(t)
    assert t["snapshots"] == [{"player": "Dawson", "made": "2026-11-29T10:00:00"}]


def test_phone_paired_before_the_rename_still_works(service):
    service.phone.apply(True, 0)
    try:
        base = service.phone.address
        _, headers, _ = _get(service.phone.pair_link()["url"])
        key = headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
        assert headers["Set-Cookie"].startswith("r6playbook_phone=")
        assert _get(base + "api/home", "r6hud_phone=" + key)[0] == 200
    finally:
        service.phone.stop()


def test_phone_watches_recordings_only_when_allowed(service, tmp_path):
    scans, video = tmp_path / "scans", tmp_path / "2026-11-28_20-00 Bank.mp4"
    scans.mkdir()
    video.write_bytes(bytes(range(256)) * 400)
    name = "2026-11-28_20-00 Bank"
    (scans / (name + "_meta.json")).write_text(json.dumps({"video": str(video), "map": "bank", "total": 5}))
    (scans / (name + "_fights.csv")).write_text("round,side,outcome,start_s\n1,attack,won,100\n")
    (scans / (name + "_rounds.csv")).write_text("round,side,fights,scored,total\n1,attack,1,1,5\n")
    (scans / (name + "_plays.csv")).write_text("play,round,side,fight,start_s,fight_start_s,clock,room,outcome,score,reasons\n"
                                               "1,1,attack,1,85,100,170,Lobby,won,3,engagement +3\n")
    assert service.sync_history() == 1
    mid = next(m["id"] for m in service._history_matches())
    service.phone.apply(True, 0)
    try:
        base = service.phone.address
        code, headers, _ = _get(service.phone.pair_link()["url"])
        cookie = headers["Set-Cookie"].split(";")[0]
        dev = service.phone.devices.list()[0]
        d = json.loads(_get(base + f"api/match/{mid}", cookie)[2])
        assert d["watch"] is False and "video" not in d
        assert _get(base + f"video/{mid}", cookie)[0] == 403                    # not allowed yet
        assert service.phone.devices.set_perm(dev["id"], "call", True)
        assert service.phone.devices.set_perm(dev["id"], "watch", True)
        assert service.phone.devices.list()[0]["perms"] == ["view", "call", "watch"]
        assert json.loads(_get(base + f"api/match/{mid}", cookie)[2])["watch"] is True
        assert json.loads(_get(base + "api/home", cookie)[2])["match"]["watch"] is True
        req = urllib.request.Request(base + f"video/{mid}", headers={"Cookie": cookie, "Range": "bytes=256-511"})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 206 and r.headers["Content-Range"] == f"bytes 256-511/{256 * 400}"
            assert r.read() == bytes(range(256))
        assert _get(base + f"video/{mid}")[0] == 401                            # no key
        assert _get(base + "video/999", cookie)[0] == 404
        assert _get(base + "video/..%2Fs.json", cookie)[0] == 404              # ids only, never paths
        made = []                                                               # the light stream (HLS)
        seg = phone.phonevideo.Segments(maker=lambda v, n, threads=0: made.append(n) or b"TS%d" % n)
        seg.duration = lambda v: 13.0
        old_seg, phone.SEGMENTS = phone.SEGMENTS, seg
        try:
            code, h, body = _get(base + f"hls/{mid}/index.m3u8", cookie)
            assert code == 200 and h["Content-Type"] == "application/vnd.apple.mpegurl" and b"2.ts" in body
            code, h, body = _get(base + f"hls/{mid}/1.ts", cookie)
            assert (code, h["Content-Type"], body) == (200, "video/mp2t", b"TS1") and made[0] == 1
            assert _get(base + f"hls/{mid}/9.ts", cookie)[0] == 404
            assert _get(base + "hls/999/index.m3u8", cookie)[0] == 404
            assert _get(base + f"hls/{mid}/index.m3u8")[0] == 401
        finally:
            phone.SEGMENTS = old_seg
        assert service.phone.devices.set_perm(dev["id"], "watch", False)
        assert _get(base + f"hls/{mid}/index.m3u8", cookie)[0] == 403
        assert service.phone.devices.list()[0]["perms"] == ["view", "call"]
        assert _get(base + f"video/{mid}", cookie)[0] == 403
        assert not service.phone.devices.set_perm(dev["id"], "view", False)     # view stays
    finally:
        service.phone.stop()


def test_stratbook_links():
    from r6playbook.maplinks import stratbook
    assert stratbook("Calypso Casino") == "https://stratbook.gg/maps/casino"
    assert stratbook("kafedostoyevsky") == "https://stratbook.gg/maps/kafe-dostoyevsky"
    assert stratbook("Theme Park") == "https://stratbook.gg/maps/theme-park"
    assert stratbook("Nighthaven Labs").endswith("/nighthaven-labs") and stratbook("bank").endswith("/bank")
    assert stratbook("House") is None and stratbook(None) is None and stratbook("Unknown map") is None


def test_match_and_playbook_carry_the_map_link(service):
    d = service.replay_detail("Match-2026-11-28_20-00-00-1")
    assert d["map_link"] == "https://stratbook.gg/maps/bank"
    assert service.playbook("Bank", "attack")["map_link"] == "https://stratbook.gg/maps/bank"
    assert service.playbook("House", "attack")["map_link"] is None


def test_phone_shows_boards_read_only(service, tmp_path):
    import base64
    import io

    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (320, 180), (10, 20, 30)).save(b, "PNG")
    img = service.board_image({"play": "s-fast-hit", "map": "Bank", "floor": "f1",
                               "data": "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()})
    g = service.board_get("s-fast-hit", "Bank")["board"]
    service.board_save({"play": "s-fast-hit", "map": "Bank", "board": {**g, "floors": [{**g["floors"][0], **img}],
                        "items": [{"kind": "drone", "floor": "f1", "pts": [[0.5, 0.5]]}]}})
    service.phone.apply(True, 0)
    try:
        base = service.phone.address
        code, headers, _ = _get(service.phone.pair_link()["url"])
        cookie = headers["Set-Cookie"].split(";")[0]
        assert json.loads(_get(base + "api/playbook?map=Bank&side=attack", cookie)[2])["boards"] == {"s-fast-hit": True}
        d = json.loads(_get(base + "api/board?play=s-fast-hit&map=Bank", cookie)[2])
        assert d["board"]["items"][0]["kind"] == "drone" and "editable" not in d
        code, h, body = _get(base + f"api/board/img?play=s-fast-hit&map=Bank&name={img['image']}", cookie)
        assert code == 200 and h["Content-Type"] == "image/jpeg" and body[:2] == b"\xff\xd8"
        assert _get(base + "api/board/img?play=s-fast-hit&map=Bank&name=../d.json", cookie)[0] == 404
        req = urllib.request.Request(base + "api/board/save", data=b"{}", headers={"Cookie": cookie}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        assert e.value.code == 405                                             # the phone can't change it
    finally:
        service.phone.stop()
