"""The app's local web server: the page and a small JSON API (r6playbook.app).

Listens on 127.0.0.1 only. Requests must name this PC as the host (a web page elsewhere can't
reach it through a DNS trick), and every change (POST) must carry the token that's written into
the page when it's served, so another website open in a browser can't start or stop the
recorder.
"""
from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import service as svc

PAGE = Path(__file__).with_name("page.html")
VENDOR_DIR = Path(__file__).with_name("vendor")
VENDOR = {"gridstack-all.js": "text/javascript; charset=utf-8",       # GridStack 14.1.1 (MIT): Edit + layouts
          "gridstack.min.css": "text/css; charset=utf-8"}
HOSTS = ("127.0.0.1", "localhost")


def send_file(self, f: Path, ctype: str, headers: dict | None = None):
    """A file with byte ranges, so the video player can seek (self: the request handler; the
    phone server uses it too)."""
    size = f.stat().st_size
    start, end = 0, size - 1
    rng = self.headers.get("Range")
    if rng and rng.startswith("bytes="):
        a, _, b = rng[6:].split(",")[0].partition("-")
        try:
            if a:
                start, end = int(a), (int(b) if b else size - 1)
            else:
                start = max(0, size - int(b))
        except ValueError:
            start, end = 0, size - 1
        end = min(end, size - 1)
        if start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
    else:
        self.send_response(200)
    self.send_header("Content-Type", ctype)
    self.send_header("Accept-Ranges", "bytes")
    for k, v in (headers or {}).items():
        self.send_header(k, v)
    self.send_header("Content-Length", str(end - start + 1))
    self.end_headers()
    left = end - start + 1
    try:
        with open(f, "rb") as fh:
            fh.seek(start)
            while left > 0:
                chunk = fh.read(min(left, 1 << 20))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
        pass                    # the player moved on (a seek): normal


def make_server(service: svc.Service, port: int = 8766, tips_fn=None, devices_fn=None,
                token: str | None = None) -> ThreadingHTTPServer:
    """token: given by the desktop shell (r6playbook.app.shell) so it can call the API; made here
    otherwise."""
    token = token if token and len(token) >= 16 else secrets.token_urlsafe(24)
    tips_fn = tips_fn or service.tips
    devices_fn = devices_fn or svc.devices

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body, ctype: str = "application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            return host in HOSTS

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "wrong host"})
            path = self.path.split("?")[0]
            if path in ("/", "/index.html"):
                html = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", token)
                return self._send(200, html.encode(), "text/html; charset=utf-8")
            if path.startswith("/vendor/"):               # libraries the page uses, shipped with the app
                name = path[len("/vendor/"):]
                if name in VENDOR:
                    return send_file(self, VENDOR_DIR / name, VENDOR[name])
                return self._send(404, {"error": "not found"})
            if path == "/api/status":
                return self._send(200, service.status())
            if path == "/api/shell/recorder":               # the desktop shell's recorder: the player's settings
                s = service.settings
                return self._send(200, {"folder": str(Path(s.get("replays") or svc.VIDEOS).resolve()),
                                        "fps": s.get("fps"), "mic": s.get("mic"), "monitor": s.get("monitor"),
                                        "overlay": s.get("overlay", True)})
            if path == "/api/tips":
                try:
                    return self._send(200, tips_fn())
                except Exception as e:      # noqa: BLE001
                    return self._send(500, {"error": str(e)})
            if path == "/api/devices":
                return self._send(200, devices_fn())
            if path == "/api/matches":
                return self._send(200, service.matches())
            if path in ("/api/board", "/api/board/img"):
                from urllib.parse import parse_qs, urlsplit
                from ..boards import BoardError
                q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                try:
                    if path == "/api/board":
                        return self._send(200, service.board_get(q.get("play") or "", q.get("map") or None))
                    f = service.board_image_file(q.get("play") or "", q.get("map") or None, q.get("name") or "")
                except BoardError as e:
                    return self._send(400, {"error": str(e)})
                if f is None:
                    return self._send(404, {"error": "no picture"})
                return self._send(200, f.read_bytes(), "image/jpeg")
            if path == "/api/blueprints":
                return self._send(200, service.blueprints_view())
            if path == "/api/blueprints/img":
                from urllib.parse import parse_qs, urlsplit
                q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                f = service.blueprint_file(q.get("name") or "")
                if f is None:
                    return self._send(404, {"error": "no picture"})
                return self._send(200, f.read_bytes(), "image/jpeg")
            if path == "/api/scrims":
                return self._send(200, service.scrims_view())
            if path == "/api/history":
                from urllib.parse import parse_qs, urlsplit
                q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                return self._send(200, service.match_history(q.get("scope") or "ranked", q.get("queue") or None,
                                                             q.get("season") or None))
            if path == "/api/scans":
                return self._send(200, service.scan_list())
            if path == "/api/home":
                return self._send(200, service.home())
            if path == "/api/profile":
                return self._send(200, service.profile())
            if path == "/api/playbook/thread":
                from urllib.parse import parse_qs, urlsplit
                q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                return self._send(200, service.team_play_thread(q.get("play") or ""))
            if path == "/api/update":
                return self._send(200, service.update_info())
            if path == "/api/team/week":
                from urllib.parse import parse_qs, urlsplit
                q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                return self._send(200, service.team_week(q.get("start")))
            if path == "/api/team/film":
                return self._send(200, service.team_film())
            if path == "/api/team/focus":
                return self._send(200, service.team_focus())
            if path == "/api/caller":
                return self._send(200, service.caller_view())
            if path == "/api/hotkeys":
                return self._send(200, service.hotkeys_view())
            if path == "/api/gpu":
                return self._send(200, service.gpu_status())
            if path == "/api/phone":
                return self._send(200, service.phone_status())
            if path == "/api/inbox":
                return self._send(200, service.inbox())
            if path == "/api/team":
                try:
                    return self._send(200, service.team_view())
                except Exception as e:      # noqa: BLE001
                    return self._send(500, {"error": f"{type(e).__name__}: {e}"})
            if path == "/api/messages":
                return self._send(200, service.messages_view())
            if path == "/api/snapshot":
                return self._send(200, service.snapshot_status())
            if path == "/api/teamfolder":
                return self._send(200, service.teamfolder_view())
            if path == "/api/overlay":                    # the in-game playbook (Overwolf app)
                from urllib.parse import parse_qs, urlsplit
                q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                return self._send(200, service.overlay_view(q.get("map"), q.get("side")))
            if path == "/api/layouts":
                from urllib.parse import parse_qs, urlsplit
                q = parse_qs(urlsplit(self.path).query)
                return self._send(200, service.layouts_view((q.get("folder") or [None])[0]))
            if path == "/api/shell/picked":                # the folder picked in the shell's dialog (pick-folder)
                from urllib.parse import parse_qs, urlsplit
                rid = (parse_qs(urlsplit(self.path).query).get("id") or [""])[0]
                return self._send(200, service.shell_picks.get(rid) or {"waiting": True})
            if path == "/api/playbook":
                from urllib.parse import parse_qs, urlsplit
                q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                try:
                    return self._send(200, service.playbook(q.get("map"), q.get("side"), q.get("site")))
                except Exception as e:      # noqa: BLE001
                    return self._send(500, {"error": str(e)})
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[:2] == ["api", "match"] and parts[2].startswith("rMatch-"):
                d = service.replay_detail(parts[2][1:])
                return self._send(200, d) if d else self._send(404, {"error": "no such match"})
            if len(parts) == 3 and parts[:2] == ["api", "match"] and parts[2].isdigit():
                d = service.match_detail(int(parts[2]))
                return self._send(200, d) if d else self._send(404, {"error": "no such match"})
            if len(parts) == 2 and parts[0] == "report" and parts[1].isdigit():
                f = service.match_file(int(parts[1]), "report")
                if f is None:
                    return self._send(404, {"error": "no report"})
                page = svc.say(f.read_text(encoding="utf-8"), service.settings.get("callouts"), escaped=True)
                return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
            if len(parts) == 3 and parts[0] == "thumb" and parts[1].isdigit():
                try:
                    t = float(parts[2])
                except ValueError:
                    return self._send(400, {"error": "bad time"})
                f = service.thumbnail(int(parts[1]), t)
                if f is None:
                    return self._send(404, {"error": "no picture"})
                return self._send(200, f.read_bytes(), "image/jpeg")
            if len(parts) == 2 and parts[0] == "video" and parts[1].isdigit():
                f = service.match_file(int(parts[1]), "video")
                if f is None:
                    return self._send(404, {"error": "no video"})
                return send_file(self, f, "video/mp4")
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, {"error": "wrong host"})
            if not secrets.compare_digest(self.headers.get("X-R6PLAYBOOK-Token") or "", token):
                return self._send(403, {"error": "missing token"})
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._send(400, {"error": "bad JSON"})
            path = self.path.split("?")[0]
            if path == "/api/recorder/start":
                ok = service.start_recorder(now=bool(body.get("now")))
                return self._send(200, {"started": ok})
            if path == "/api/recorder/mark":          # "match started" / "match over, save now"
                return self._send(200, {"result": service.mark_match(str(body.get("what") or "toggle"))})
            if path == "/api/recorder/stop":
                service.stop_recorder()
                return self._send(200, {"stopping": True})
            if path == "/api/scans/queue":
                names = body.get("names") or []
                if not isinstance(names, list):
                    return self._send(400, {"error": "names must be a list"})
                return self._send(200, {"queued": service.queue_names([str(n) for n in names])})
            if path == "/api/scans/delete":
                names = body.get("names") or []
                if not isinstance(names, list):
                    return self._send(400, {"error": "names must be a list"})
                return self._send(200, service.delete_scans([str(n) for n in names], bool(body.get("video"))))
            if path == "/api/scans/cancel":
                return self._send(200, {"cancelled": service.cancel_scan(str(body.get("name") or ""))})
            if path == "/api/matches/refresh":
                return self._send(200, {"added": service.sync_history()})
            if path == "/api/profile":
                return self._send(200, service.profile_save(body))
            if path.startswith("/api/inbox/"):
                from ..inbox import InboxError
                from ..playbook import PlaybookError
                try:
                    if path == "/api/inbox/import":
                        return self._send(200, service.inbox_import(body))
                    if path == "/api/inbox/add":
                        return self._send(200, service.inbox_add(body))
                    if path == "/api/inbox/discard":
                        return self._send(200, service.inbox_discard(body))
                    if path == "/api/inbox/remove":
                        return self._send(200, {"removed": service.inbox_remove(str(body.get("id") or ""))})
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
                except (InboxError, PlaybookError, ValueError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(404, {"error": "not found"})
            if path.startswith("/api/messages"):
                try:
                    if path == "/api/messages/send":
                        return self._send(200, service.message_send(body))
                    if path == "/api/messages/edit":
                        return self._send(200, service.message_edit(body))
                    if path == "/api/messages/delete":
                        return self._send(200, {"removed": service.message_delete(body)})
                    if path == "/api/messages/read":
                        return self._send(200, {"unread": service.messages_mark_read(body.get("ids") or [])})
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(404, {"error": "not found"})
            if path == "/api/shell/events":               # the desktop shell's long poll (app.shell)
                sh = getattr(service, "shell", None)
                if sh is None:
                    return self._send(404, {"error": "not running headless"})
                try:
                    wait = min(30.0, max(0.0, float(body.get("wait", 25))))
                except (TypeError, ValueError):
                    wait = 25.0
                return self._send(200, {"events": sh.take(wait)})
            if path == "/api/shell/ui":                   # the page's tour is on or off: the shell pauses the ad rail
                if service.shell is None:
                    return self._send(200, {"shell": False})
                service.shell.emit("tour", on=bool(body.get("tour")))
                return self._send(200, {"shell": True})
            if path == "/api/shell/privacy":              # Settings > Privacy > Manage: the shell's CMP window
                if service.shell is None:
                    return self._send(404, {"error": "not in the Overwolf app"})
                service.shell.emit("privacy")
                return self._send(200, {"opened": True})
            if path == "/api/shell/recorder":             # the desktop shell's recorder state
                return self._send(200, service.shell_recorder_state(body))
            if path == "/api/recording/new":              # the desktop shell saved a match (app.shell)
                try:
                    return self._send(200, service.recording_new(str(body.get("video") or "")))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/shell/quit":                 # the desktop shell is closing
                if service.quit_fn is None:
                    return self._send(404, {"error": "can't quit from here"})
                threading.Timer(0.3, service.quit_fn).start()      # answer first: quitting ends the process
                return self._send(200, {"quitting": True})
            if path == "/api/window/open":                # the app started again: show this copy's window
                opener = getattr(service, "open_window", None)
                if opener:
                    opener()
                return self._send(200, {"shown": bool(opener)})
            if path == "/api/open":
                import re as _re
                import webbrowser
                url = str(body.get("url") or "")
                if not _re.match(r"^https?://[^\s]+$", url):
                    return self._send(400, {"error": "only web links"})
                webbrowser.open(url)        # the default browser, outside the app
                return self._send(200, {"opened": True})
            if path.startswith("/api/team/film/") or path.startswith("/api/team/focus/") or path == "/api/team/week/send":
                from ..teamroom import TeamRoomError
                try:
                    if path == "/api/team/week/send":
                        return self._send(200, service.team_week_send(body.get("start")))
                    if path.startswith("/api/team/film/"):
                        return self._send(200, service.film_action(path.rsplit("/", 1)[1], body))
                    return self._send(200, service.focus_action(path.rsplit("/", 1)[1], body))
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
                except (TeamRoomError, ValueError, TypeError) as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/team/save":
                try:
                    return self._send(200, service.team_save(body.get("team") or {}))
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/update/install":
                try:
                    return self._send(200, service.install_update())
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
            if path.startswith("/api/caller/"):
                try:
                    if path == "/api/caller/call":
                        return self._send(200, service.caller_call(n=body.get("n") and int(body["n"]),
                                                                   play_id=body.get("id"), source="click"))
                    if path == "/api/caller/undo":
                        return self._send(200, {"undone": service.caller_undo()})
                    if path == "/api/caller/side":
                        return self._send(200, {"side": service.caller_side(body.get("side"))})
                    if path == "/api/sound/test":            # Settings > Hotkeys: try the volume
                        from . import sounds
                        sounds.play(str(body.get("kind") or "on"), max(0, min(100, int(body.get("volume", 35)))))
                        return self._send(200, {"played": True})
                    if path == "/api/caller/open":
                        if service.open_caller:
                            service.open_caller()
                        return self._send(200, {"opened": bool(service.open_caller)})
                    if path == "/api/caller/order":
                        return self._send(200, {"favorites": service.play_favorites_order(body.get("ids") or [])})
                except (ValueError, TypeError, OSError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(404, {"error": "not found"})
            if path == "/api/gpu/check":
                try:
                    return self._send(200, {"started": service.gpu_recheck()})
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/update/seen":
                return self._send(200, {"ok": service.update_seen()})
            if path == "/api/update/check":
                threading.Thread(target=service.prepare_update, daemon=True).start()
                return self._send(200, {"ok": True})
            if path == "/api/diagnostics":            # a zip for a bug report, shown in Explorer
                import subprocess
                try:
                    f = service.diagnostics()
                except OSError as e:
                    return self._send(500, {"error": str(e)})
                if body.get("show", True):
                    subprocess.Popen(["explorer", "/select,", str(f)])
                return self._send(200, {"file": str(f), "name": f.name})
            if path == "/api/update/open":           # show the installer in Explorer (only the one latest.json names)
                info = service.update_info()
                if not info.get("installer"):
                    return self._send(404, {"error": "no update"})
                import subprocess
                subprocess.Popen(["explorer", "/select,", info["installer"]])
                return self._send(200, {"ok": True})
            if path.startswith("/api/phone/") and service.overwolf:
                return self._send(404, {"error": "no phone access in the Overwolf app"})
            if path == "/api/phone/pair":
                return self._send(200, service.phone.pair_link())
            if path == "/api/phone/perms":
                dev_id = str(body.get("id") or "")
                if "perm" in body:                  # one permission on or off: {id, perm, on}
                    return self._send(200, {"ok": service.phone.devices.set_perm(dev_id, str(body["perm"]), bool(body.get("on")))})
                perms = ["view", "call"] if body.get("call") else ["view"]
                return self._send(200, {"ok": service.phone.devices.set_perms(dev_id, perms)})
            if path == "/api/phone/remove":
                return self._send(200, {"removed": service.phone.devices.remove(str(body.get("id") or ""))})
            if path in ("/api/layouts/export", "/api/layouts/import"):
                try:
                    if path.endswith("export"):
                        return self._send(200, service.layouts_export(body.get("name"), body.get("folder") or None,
                                                                      body.get("layout")))
                    return self._send(200, service.layouts_import(str(body.get("path") or "")))
                except (ValueError, OSError) as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/shell/pick-folder":           # Overwolf app: the shell's folder dialog
                if service.shell is None:
                    return self._send(404, {"error": "type the folder's path"})
                rid = secrets.token_hex(6)
                service.shell_picks.pop(rid, None)
                service.shell.emit("pickfolder", id=rid, start=str(body.get("start") or ""))
                return self._send(200, {"id": rid})
            if path == "/api/shell/picked":                # the shell's answer
                rid = str(body.get("id") or "")[:20]
                service.shell_picks[rid] = {"path": body.get("path") or None}
                return self._send(200, {"ok": True})
            if path in ("/api/teamfolder/create", "/api/teamfolder/use"):
                try:
                    if path.endswith("create"):
                        return self._send(200, service.teamfolder_create(str(body.get("cloud") or ""),
                                                                         body.get("name")))
                    return self._send(200, service.teamfolder_use(str(body.get("path") or "")))
                except (ValueError, PermissionError, OSError) as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/teamfolder/open":
                return self._send(200, {"opened": service.teamfolder_open()})
            if path == "/api/snapshot/now":
                if not service.settings.get("snapshot_folder"):
                    return self._send(400, {"error": "choose a snapshot folder first"})
                return self._send(200, service.snapshot(force=True))
            if path.startswith("/api/playbook/"):
                from ..playbook import PlaybookError
                try:
                    if path == "/api/playbook/call":
                        return self._send(200, service.play_call(body))
                    if path == "/api/playbook/uncall":
                        return self._send(200, {"removed": service.play_uncall(str(body.get("id") or ""))})
                    if path == "/api/playbook/save":
                        return self._send(200, service.play_save(body.get("play") or {}))
                    if path == "/api/playbook/remove":
                        return self._send(200, {"removed": service.play_remove(str(body.get("id") or ""))})
                    if path == "/api/playbook/team/share":
                        return self._send(200, service.team_play_share(body.get("play") or {}))
                    if path == "/api/playbook/team/remove":
                        return self._send(200, {"removed": service.team_play_remove(str(body.get("id") or ""))})
                    if path == "/api/playbook/team/comment":
                        return self._send(200, service.team_play_comment(body))
                    if path == "/api/playbook/team/decide":
                        return self._send(200, service.team_play_decide(body))
                    if path == "/api/playbook/favorite":
                        return self._send(200, service.play_favorite(body))
                    if path == "/api/playbook/team/comment/edit":
                        return self._send(200, service.team_play_comment_edit(body))
                    if path == "/api/playbook/team/comment/delete":
                        return self._send(200, {"removed": service.team_play_comment_delete(body)})
                    if path == "/api/playbook/team/comment/mark":
                        return self._send(200, service.team_play_comment_mark(body))
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
                except (PlaybookError, ValueError) as e:
                    return self._send(400, {"error": str(e)})
                return self._send(404, {"error": "not found"})
            if path in ("/api/blueprints/match", "/api/blueprints/add", "/api/blueprints/remove"):
                from ..boards import BoardError
                try:
                    if path == "/api/blueprints/match":
                        return self._send(200, service.blueprints_match(body.get("names") or []))
                    if path == "/api/blueprints/add":
                        return self._send(200, service.blueprint_add(body))
                    return self._send(200, service.blueprint_remove(body))
                except BoardError as e:
                    return self._send(400, {"error": str(e)})
            if path in ("/api/board/save", "/api/board/image"):
                from ..boards import BoardError
                try:
                    return self._send(200, service.board_save(body) if path == "/api/board/save" else service.board_image(body))
                except PermissionError as e:
                    return self._send(403, {"error": str(e)})
                except BoardError as e:
                    return self._send(400, {"error": str(e)})
            if path in ("/api/queue/name", "/api/map/name"):
                try:
                    return self._send(200, service.name_queue(body) if path == "/api/queue/name" else service.name_map(body))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/scrim":
                try:
                    return self._send(200, service.scrim_set(body))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
            if path == "/api/settings":
                try:
                    return self._send(200, service.save_settings(body))
                except (TypeError, ValueError) as e:
                    return self._send(400, {"error": str(e)})
            return self._send(404, {"error": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.token = token
    threading.Thread(target=srv.serve_forever, name="r6playbook-app-server", daemon=True).start()
    return srv
