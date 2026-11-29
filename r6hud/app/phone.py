"""Phone access (r6hud.app): your stats in a phone's browser, from anywhere, read-only.

A second small web server, separate from the app's own (r6hud.app.server, which stays on
127.0.0.1). It listens on this PC's Tailscale address only: Tailscale is a private network
between your own devices, encrypted end to end, so the phone reaches the PC from anywhere and
nobody else can. Without Tailscale it doesn't start.

Pairing: the app shows a QR code for a one-time link (PAIR_S to use it). Opening it on the phone
swaps it for that phone's own key, kept as a cookie; the PC keeps only a hash of the key. Each
paired phone is listed in Settings and can be removed. Every request needs a paired phone's key.

Each phone has permissions: "view" for now. Calling plays from the phone will be a permission
on the same pairing ("call"), so phones paired today won't need pairing again.

The phone gets read-only data: no recorder, settings, deleting or scans, no video or pictures,
no file paths, and callout transcripts only when Settings allows them on phones.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
DEVICES = ROOT / "out" / "phone_devices.json"
PAGE = Path(__file__).with_name("phone.html")
PORT = 8767
PAIR_S = 600                      # a pairing link works this long, once
COOKIE = "r6hud_phone"
PERMS = ("view", "call")          # "call": calling plays from the phone (planned)
TAILNET = ipaddress.ip_network("100.64.0.0/10")
PRIVATE_KEYS = {"video", "report", "prefix", "path", "file", "_video"}   # never sent to a phone


# ---- Tailscale ------------------------------------------------------------------------------

def tailscale_ip() -> str | None:
    """This PC's Tailscale IPv4 address, or None (not installed, or not signed in)."""
    exe = shutil.which("tailscale") or next((p for p in (r"C:\Program Files\Tailscale\tailscale.exe",)
                                             if Path(p).exists()), None)
    if exe:
        try:
            flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            out = subprocess.run([exe, "ip", "-4"], capture_output=True, text=True, timeout=5,
                                 creationflags=flags).stdout.split()
            ip = next((x for x in out if _tailnet(x)), None)
            if ip:
                return ip
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        import psutil
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if _tailnet(a.address):
                    return a.address
    except Exception:                 # noqa: BLE001 - psutil missing or no interfaces
        pass
    return None


def _tailnet(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in TAILNET
    except ValueError:
        return False


# ---- paired phones --------------------------------------------------------------------------

def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def device_name(user_agent: str) -> str:
    """'iPhone · Safari' from a browser's User-Agent."""
    ua = user_agent or ""
    dev = next((n for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                               ("Windows", "Windows PC"), ("Macintosh", "Mac")) if k in ua), "Phone")
    app = next((n for k, n in (("CriOS", "Chrome"), ("FxiOS", "Firefox"), ("EdgiOS", "Edge"), ("EdgA", "Edge"),
                               ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"),
                               ("Chrome", "Chrome"), ("Safari", "Safari")) if k in ua), "browser")
    return f"{dev} · {app}"


class Devices:
    """Paired phones in a small JSON file: id, name, hash of its key, permissions, dates."""

    def __init__(self, path: Path = DEVICES):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.codes: dict[str, float] = {}         # pairing code -> expiry (in memory only)

    def _read(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8")).get("devices", [])
        except (OSError, ValueError):
            return []

    def _write(self, devs: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"devices": devs}, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def list(self) -> list[dict]:
        """What Settings shows: no key hashes."""
        with self.lock:
            return [{k: d.get(k) for k in ("id", "name", "perms", "paired", "last_seen")} for d in self._read()]

    def new_code(self, now: float | None = None) -> tuple[str, float]:
        now = time.time() if now is None else now
        code = secrets.token_urlsafe(18)
        with self.lock:
            self.codes = {c: t for c, t in self.codes.items() if t > now}
            self.codes[code] = now + PAIR_S
        return code, now + PAIR_S

    def pair(self, code: str, user_agent: str = "", now: float | None = None) -> str | None:
        """A pairing code -> a new phone's key (None: unknown, used or expired)."""
        now = time.time() if now is None else now
        with self.lock:
            exp = self.codes.pop(code or "", None)
            if exp is None or exp < now:
                return None
            key = secrets.token_urlsafe(32)
            devs = self._read()
            devs.append({"id": secrets.token_hex(4), "name": device_name(user_agent), "key": _hash(key),
                         "perms": ["view"], "paired": _iso(now), "last_seen": _iso(now)})
            self._write(devs)
        return key

    def check(self, key: str | None, perm: str = "view", now: float | None = None) -> dict | None:
        """The paired phone with this key and permission (and note it was seen), else None."""
        if not key:
            return None
        h = _hash(key)
        with self.lock:
            devs = self._read()
            d = next((d for d in devs if secrets.compare_digest(d.get("key", ""), h)), None)
            if d is None or perm not in (d.get("perms") or []):
                return None
            seen = _iso(time.time() if now is None else now)
            if (d.get("last_seen") or "")[:16] != seen[:16]:      # write at most once a minute
                d["last_seen"] = seen
                self._write(devs)
            return d

    def remove(self, dev_id: str) -> bool:
        with self.lock:
            devs = self._read()
            keep = [d for d in devs if d.get("id") != dev_id]
            if len(keep) == len(devs):
                return False
            self._write(keep)
            return True

    def set_perms(self, dev_id: str, perms: list[str]) -> bool:
        """For later (calling plays from the phone): the permissions of one phone."""
        perms = [p for p in PERMS if p in perms]
        with self.lock:
            devs = self._read()
            d = next((d for d in devs if d.get("id") == dev_id), None)
            if d is None:
                return False
            d["perms"] = perms or ["view"]
            self._write(devs)
            return True


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t).isoformat(timespec="seconds")


def private(x):
    """Drop file paths and video links from what goes to a phone."""
    if isinstance(x, dict):
        return {k: private(v) for k, v in x.items() if k not in PRIVATE_KEYS}
    if isinstance(x, list):
        return [private(v) for v in x]
    return x


def qr_svg(text: str) -> str | None:
    try:
        import io
        import segno
    except ImportError:
        return None
    b = io.BytesIO()
    segno.make(text, error="m").save(b, kind="svg", scale=5, border=2, dark="#0b0d10", light="#ffffff",
                                     xmldecl=False, svgns=True)
    return b.getvalue().decode()


# ---- the server -----------------------------------------------------------------------------

def make_phone_server(service, devices: Devices, host: str, port: int = PORT) -> ThreadingHTTPServer:
    """Serves the phone page and read-only JSON to paired phones."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body, ctype: str = "application/json", headers: dict | None = None):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _page(self, code: int, title: str, text: str):
            html = (f"<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
                    f"<title>r6hud</title><body style='font:16px system-ui;background:#0b0d10;color:#e8edf2;"
                    f"padding:28px'><h2>{title}</h2><p style='color:#8a929c'>{text}</p></body>")
            return self._send(code, html.encode(), "text/html; charset=utf-8")

        def _key(self) -> str | None:
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    return v
            return None

        def do_GET(self):
            u = urlsplit(self.path)
            path, q = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
            if path == "/pair":
                key = devices.pair(q.get("code", ""), self.headers.get("User-Agent", ""))
                if key is None:
                    return self._page(403, "This pairing link has run out",
                                      "Pair again from r6hud on your PC: Settings, Phone, Pair a phone.")
                return self._send(303, b"", "text/plain", {
                    "Location": "/",
                    "Set-Cookie": f"{COOKIE}={key}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict"})
            dev = devices.check(self._key())
            if dev is None:
                if path.startswith("/api/"):
                    return self._send(401, {"error": "not paired"})
                return self._page(401, "This phone isn't paired",
                                  "Open r6hud on your PC, go to Settings, Phone, and pair it with the QR code.")
            try:
                return self._route(path, q, dev)
            except Exception as e:              # noqa: BLE001
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def _route(self, path, q, dev):
            mode = service.phone_mode()
            if path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/home":
                return self._send(200, private(service.home(mode=mode)))
            if path == "/api/tips":
                return self._send(200, private(service.tips()))
            if path == "/api/matches":
                return self._send(200, private(service.matches()))
            if path == "/api/history":
                return self._send(200, private(service.match_history()))
            if path == "/api/profile":
                return self._send(200, private(service.profile()))
            if path == "/api/playbook":
                return self._send(200, private(service.playbook(q.get("map"), q.get("side"), q.get("site"))))
            if path == "/api/me":
                return self._send(200, {"name": dev["name"], "perms": dev.get("perms") or [], "transcripts": mode != "hidden"})
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[:2] == ["api", "match"]:
                mid = parts[2]
                d = (service.replay_detail(mid[1:], mode=mode) if mid.startswith("rMatch-")
                     else service.match_detail(int(mid), mode=mode) if mid.isdigit() else None)
                return self._send(200, private(d)) if d else self._send(404, {"error": "no such match"})
            return self._send(404, {"error": "not found"})

        def do_POST(self):                      # read-only for now (calling plays will be a POST)
            return self._send(405, {"error": "read-only"})

    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


class PhoneAccess:
    """Starts and stops the phone server as Settings say; pairing; the status Settings shows."""

    def __init__(self, service, devices: Devices | None = None, ip_fn=tailscale_ip):
        self.service = service
        self.devices = devices or Devices()
        self._ip_fn = ip_fn
        self.srv: ThreadingHTTPServer | None = None
        self.host: str | None = None
        self.port = PORT
        self.error: str | None = None
        self.lock = threading.Lock()

    def apply(self, enabled: bool, port: int = PORT) -> None:
        """Start (on the Tailscale address) or stop, to match the setting."""
        with self.lock:
            if not enabled:
                self._stop()
                self.error = None
                return
            ip = self._ip_fn()
            if not ip:
                self._stop()
                self.error = "no_tailscale"
                return
            if self.srv is not None and (self.host, self.port) == (ip, port):
                return
            self._stop()
            try:
                self.srv = make_phone_server(self.service, self.devices, ip, port)
            except OSError as e:
                self.error = f"couldn't listen on {ip}:{port} ({e.strerror or e})"
                return
            self.host, self.port, self.error = ip, self.srv.server_address[1], None
            threading.Thread(target=self.srv.serve_forever, name="r6hud-phone", daemon=True).start()

    def _stop(self) -> None:
        if self.srv is not None:
            self.srv.shutdown()
            self.srv.server_close()
        self.srv, self.host = None, None

    def stop(self) -> None:
        with self.lock:
            self._stop()

    @property
    def address(self) -> str | None:
        return f"http://{self.host}:{self.port}/" if self.srv is not None else None

    def status(self) -> dict:
        return {"running": self.srv is not None, "address": self.address, "error": self.error,
                "tailscale": self.host or self._ip_fn(), "devices": self.devices.list()}

    def pair_link(self) -> dict:
        if self.srv is None:
            return {"error": self.error or "phone access is off"}
        code, exp = self.devices.new_code()
        url = f"{self.address}pair?code={code}"
        return {"url": url, "expires": _iso(exp), "qr": qr_svg(url)}
