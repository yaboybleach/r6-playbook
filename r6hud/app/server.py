"""The app's local web server: the page and a small JSON API (r6hud.app).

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
HOSTS = ("127.0.0.1", "localhost")


def make_server(service: svc.Service, port: int = 8766, tips_fn=None, devices_fn=None) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(24)
    tips_fn = tips_fn or svc.tips_summary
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
            if path == "/api/status":
                return self._send(200, service.status())
            if path == "/api/tips":
                try:
                    return self._send(200, tips_fn())
                except Exception as e:      # noqa: BLE001
                    return self._send(500, {"error": str(e)})
            if path == "/api/devices":
                return self._send(200, devices_fn())
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, {"error": "wrong host"})
            if not secrets.compare_digest(self.headers.get("X-R6HUD-Token") or "", token):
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
            if path == "/api/recorder/stop":
                service.stop_recorder()
                return self._send(200, {"stopping": True})
            if path == "/api/settings":
                try:
                    return self._send(200, service.save_settings(body))
                except (TypeError, ValueError) as e:
                    return self._send(400, {"error": str(e)})
            return self._send(404, {"error": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.token = token
    threading.Thread(target=srv.serve_forever, name="r6hud-app-server", daemon=True).start()
    return srv
