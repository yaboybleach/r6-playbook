"""Phone access (r6playbook.app): your stats in a phone's browser, from anywhere, read-only.

A second small web server, separate from the app's own (r6playbook.app.server, which stays on
127.0.0.1). It listens on this PC's Tailscale address only: Tailscale is a private network
between your own devices, encrypted end to end, so the phone reaches the PC from anywhere and
nobody else can. Without Tailscale it doesn't start.

Pairing: the app shows a QR code for a one-time link (PAIR_S to use it). Opening it on the phone
swaps it for that phone's own key, kept as a cookie; the PC keeps only a hash of the key. Each
paired phone is listed in Settings and can be removed. Every request needs a paired phone's key.

HTTPS: when the Tailscale network has HTTPS certificates turned on (admin console, DNS), the
server gets a certificate for this PC's Tailscale name (morergb.<tailnet>.ts.net) with
`tailscale cert`, renews it, and serves https. A secure page lets the phone keep the app's page
(a service worker), so with Tailscale off or the PC asleep it shows the last stats it saw and
says why, instead of a black screen. Without certificates it serves plain http as before
(Tailscale itself encrypts the traffic either way).

Each phone has permissions: "view" (every paired phone: stats, tips, the playbook, the team
view), "watch" (Settings, per phone: your recordings, streamed from this PC so the phone can watch
a match from any moment, as a light 720p stream made on request (r6playbook.phonevideo), or the
recording itself; only matches in the history, by their id, never a file path) and "call",
which Settings turns on per phone: calling a play from the phone's Playbook,
the same as a click in the app, and taking back a call it made in the last few minutes. Calls are
POSTs with the phone's key, a JSON body and the X-R6-Phone header (a page on another site can't
send that, so it can't call plays through a paired phone's browser).

Otherwise the phone gets read-only data: no recorder, settings, deleting or scans, no video
unless "watch" is on, no file paths, and callout transcripts only when Settings allows them on phones.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import secrets
import shutil
import ssl
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
from .. import phonevideo
from ..paths import data as _data
DEVICES = _data("phone_devices.json")
PAGE = Path(__file__).with_name("phone.html")
PORT = 8767
PAIR_S = 600                      # a pairing link works this long, once
COOKIE = "r6playbook_phone"
OLD_COOKIES = ("r6hud_phone",)       # phones paired before the rename
PERMS = ("view", "call", "watch")  # "call": calling plays from the phone; "watch": your recordings
UNDO_S = 300                      # a phone can take back its own call for this long
MAX_BODY = 8192
TAILNET = ipaddress.ip_network("100.64.0.0/10")
TLS_DIR = _data("phone_tls")
RENEW_S = 12 * 3600               # how often the certificate is checked for renewal
PRIVATE_KEYS = {"video", "report", "prefix", "path", "file", "_video"}   # never sent to a phone


# ---- Tailscale ------------------------------------------------------------------------------

def tailscale_exe() -> str | None:
    return shutil.which("tailscale") or next((p for p in (r"C:\Program Files\Tailscale\tailscale.exe",)
                                              if Path(p).exists()), None)


def _ts(*args, timeout: float = 10) -> subprocess.CompletedProcess | None:
    exe = tailscale_exe()
    if not exe:
        return None
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired):
        return None


def tailscale_name() -> str | None:
    """This PC's Tailscale DNS name (MagicDNS), e.g. morergb.tailc42566.ts.net, or None."""
    p = _ts("status", "--json")
    try:
        return (json.loads(p.stdout).get("Self") or {}).get("DNSName", "").rstrip(".") or None if p else None
    except ValueError:
        return None


def tailscale_cert(name: str, folder: Path = TLS_DIR) -> tuple[tuple[Path, Path] | None, str | None]:
    """((certificate, key) files, None), or (None, why not). `tailscale cert` renews a
    certificate that's getting old and keeps one that isn't."""
    folder.mkdir(parents=True, exist_ok=True)
    crt, key = folder / f"{name}.crt", folder / f"{name}.key"
    p = _ts("cert", "--cert-file", str(crt), "--key-file", str(key), name, timeout=120)
    if p is None:
        return None, "Tailscale isn't installed"
    if p.returncode != 0 or not crt.exists() or not key.exists():
        msg = (p.stderr or p.stdout or "").strip().splitlines()
        return None, msg[-1] if msg else f"tailscale cert failed ({p.returncode})"
    return (crt, key), None


def tailscale_ip() -> str | None:
    """This PC's Tailscale IPv4 address, or None (not installed, or not signed in)."""
    exe = tailscale_exe()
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

    def set_perm(self, dev_id: str, perm: str, on: bool) -> bool:
        """Turn one permission ("call", "watch") on or off for one phone, keeping the others."""
        if perm not in PERMS or perm == "view":
            return False
        with self.lock:
            devs = self._read()
            d = next((d for d in devs if d.get("id") == dev_id), None)
            if d is None:
                return False
            have = set(d.get("perms") or ["view"]) | {"view"}
            have = have | {perm} if on else have - {perm}
            d["perms"] = [p for p in PERMS if p in have]
            self._write(devs)
            return True

    def set_perms(self, dev_id: str, perms: list[str]) -> bool:
        """The permissions of one phone (all of them at once)."""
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

SW_JS = """// r6playbook phone: keeps the page so the app opens with Tailscale off or the PC asleep
const CACHE = "r6playbook-shell-v2";
const OFFLINE = '<!doctype html><meta name=viewport content="width=device-width,initial-scale=1">' +
  '<body style="font:16px system-ui;background:#0b0d10;color:#e8edf2;padding:28px"><h2>Can\\'t reach your PC</h2>' +
  '<p style="color:#8a929c">Turn on Tailscale on this phone, and check that R6 Playbook is running on your PC and the PC is awake.</p>' +
  '<button onclick="location.reload()" style="font:inherit;padding:10px 16px;border-radius:10px;border:0;background:#ffb547">Try again</button></body>';
self.addEventListener("install", e => { self.skipWaiting(); });
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", e => {
  const r = e.request;
  if (r.method !== "GET" || r.mode !== "navigate") return;
  e.respondWith(fetch(r).then(res => {
    if (res.ok && new URL(r.url).pathname === "/") { const copy = res.clone(); caches.open(CACHE).then(c => c.put("/", copy)); }
    return res;
  }).catch(() => caches.match("/").then(m => m || new Response(OFFLINE, {headers: {"Content-Type": "text/html; charset=utf-8"}}))));
});
"""


class _Server(ThreadingHTTPServer):
    """Optionally TLS; the handshake runs in the request's own thread, so a slow phone doesn't
    hold up the others."""
    daemon_threads = True
    tls: ssl.SSLContext | None = None

    def finish_request(self, request, client_address):
        if self.tls is not None:
            request.settimeout(15)
            try:
                request = self.tls.wrap_socket(request, server_side=True)
            except (ssl.SSLError, OSError):
                return                          # not a TLS client, or it went away
        super().finish_request(request, client_address)

    def handle_error(self, request, client_address):
        pass                                    # a phone that drops a connection isn't news


def make_phone_server(service, devices: Devices, host: str, port: int = PORT,
                      tls: ssl.SSLContext | None = None) -> ThreadingHTTPServer:
    """Serves the phone page and read-only JSON to paired phones (https when tls is given)."""
    secure = "; Secure" if tls is not None else ""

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
                    f"<title>R6 Playbook</title><body style='font:16px system-ui;background:#0b0d10;color:#e8edf2;"
                    f"padding:28px'><h2>{title}</h2><p style='color:#8a929c'>{text}</p></body>")
            return self._send(code, html.encode(), "text/html; charset=utf-8")

        def _key(self) -> str | None:
            for part in (self.headers.get("Cookie") or "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE or k in OLD_COOKIES:
                    return v
            return None

        def do_GET(self):
            u = urlsplit(self.path)
            path, q = u.path, {k: v[0] for k, v in parse_qs(u.query).items()}
            if path == "/pair":
                key = devices.pair(q.get("code", ""), self.headers.get("User-Agent", ""))
                if key is None:
                    return self._page(403, "This pairing link has run out",
                                      "Pair again from R6 Playbook on your PC: Settings, Phone, Pair a phone.")
                return self._send(303, b"", "text/plain", {
                    "Location": "/",
                    "Set-Cookie": f"{COOKIE}={key}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict{secure}"})
            if path == "/sw.js":                # no stats in it: served to anyone
                return self._send(200, SW_JS.encode(), "text/javascript; charset=utf-8",
                                  {"Service-Worker-Allowed": "/"})
            dev = devices.check(self._key())
            if dev is None:
                if path.startswith("/api/"):
                    return self._send(401, {"error": "not paired"})
                return self._page(401, "This phone isn't paired",
                                  "Open R6 Playbook on your PC, go to Settings, Phone, and pair it with the QR code.")
            try:
                return self._route(path, q, dev)
            except Exception as e:              # noqa: BLE001
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

        def _route(self, path, q, dev):
            mode = service.phone_mode()
            if path in ("/", "/index.html"):
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/home":
                h = service.home(mode=mode)
                out = private(h)
                if out.get("match"):
                    out["match"]["watch"] = bool((h.get("match") or {}).get("video")) and \
                        "watch" in (dev.get("perms") or [])
                return self._send(200, out)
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
            if path == "/api/team":
                return self._send(200, phone_team(service))
            if path in ("/api/board", "/api/board/img"):  # strat boards, read-only
                from ..boards import BoardError
                try:
                    if path == "/api/board":
                        b = service.board_get(q.get("play") or "", q.get("map") or None)
                        return self._send(200, {"board": b["board"], "new": b["new"], "play": b["play"]})
                    f = service.board_image_file(q.get("play") or "", q.get("map") or None, q.get("name") or "")
                except BoardError as e:
                    return self._send(400, {"error": str(e)})
                if f is None:
                    return self._send(404, {"error": "no picture"})
                return self._send(200, f.read_bytes(), "image/jpeg")
            if path.startswith("/hls/"):       # the light stream: /hls/<match>/index.m3u8, /hls/<match>/<n>.ts
                if "watch" not in (dev.get("perms") or []):
                    return self._send(403, {"error": "this phone can't watch recordings: allow it in R6 Playbook, Settings, Phone"})
                bits = path.split("/")
                mid, leaf = (bits[2], bits[3]) if len(bits) == 4 else ("", "")
                f = service.match_file(int(mid), "video") if mid.isdigit() else None
                if f is None:
                    return self._send(404, {"error": "no video"})
                if leaf == "index.m3u8":
                    return self._send(200, phonevideo.playlist(SEGMENTS.duration(f)).encode(),
                                      "application/vnd.apple.mpegurl")
                n = leaf[:-3] if leaf.endswith(".ts") else ""
                if not n.isdigit() or int(n) * phonevideo.SEG_S > SEGMENTS.duration(f):
                    return self._send(404, {"error": "no such piece"})
                threads = 2 if service._game_running() else 0      # leave the game its CPU
                return self._send(200, SEGMENTS.get(f, int(n), threads=threads), "video/mp2t")
            if path.startswith("/video/"):     # a recording, streamed (phones with "watch")
                mid = path[len("/video/"):]
                if "watch" not in (dev.get("perms") or []):
                    return self._send(403, {"error": "this phone can't watch recordings: allow it in R6 Playbook, Settings, Phone"})
                f = service.match_file(int(mid), "video") if mid.isdigit() else None
                if f is None:
                    return self._send(404, {"error": "no video"})
                from .server import send_file
                return send_file(self, f, "video/mp4", {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
            if path == "/api/me":
                return self._send(200, {"name": dev["name"], "perms": dev.get("perms") or [], "transcripts": mode != "hidden"})
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[:2] == ["api", "match"]:
                mid = parts[2]
                d = (service.replay_detail(mid[1:], mode=mode) if mid.startswith("rMatch-")
                     else service.match_detail(int(mid), mode=mode) if mid.isdigit() else None)
                if not d:
                    return self._send(404, {"error": "no such match"})
                out = private(d)
                out["watch"] = bool(d.get("video")) and not d.get("limited") and "watch" in (dev.get("perms") or [])
                return self._send(200, out)
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urlsplit(self.path).path
            if path not in ("/api/call", "/api/uncall"):
                return self._send(405, {"error": "read-only"})
            if self.headers.get("X-R6-Phone") != "1" or not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._send(403, {"error": "not from the app's page"})
            dev = devices.check(self._key(), "call")
            if dev is None:
                if devices.check(self._key()) is None:
                    return self._send(401, {"error": "not paired"})
                return self._send(403, {"error": "this phone can only view: allow calling in R6 Playbook, Settings, Phone"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, MAX_BODY)) or b"{}") if 0 < n <= MAX_BODY else {}
            except ValueError:
                return self._send(400, {"error": "bad request"})
            from ..playbook import PlaybookError
            try:
                if path == "/api/call":
                    c = service.play_call(body if isinstance(body, dict) else {}, source="phone")
                    with _calls_lock:
                        _phone_calls[c["id"]] = (dev["id"], time.time())
                    return self._send(200, c)
                cid = str((body or {}).get("id") or "")
                with _calls_lock:
                    who, at = _phone_calls.get(cid, (None, 0))
                if who != dev["id"] or time.time() - at > UNDO_S:
                    return self._send(403, {"error": "only a call from this phone, in the last few minutes"})
                return self._send(200, {"removed": service.play_uncall(cid)})
            except (PlaybookError, ValueError) as e:
                return self._send(400, {"error": str(e)})
            except Exception as e:              # noqa: BLE001
                return self._send(500, {"error": f"{type(e).__name__}: {e}"})

    srv = _Server((host, port), Handler)
    srv.tls = tls
    return srv


SEGMENTS = phonevideo.Segments()                      # the light stream's pieces, made on request

_phone_calls: dict[str, tuple[str, float]] = {}      # call id -> (phone, when): what each phone may undo
_calls_lock = threading.Lock()


def phone_team(service) -> dict:
    """The Team tab for a phone: the team view without folders or the players to pick from."""
    try:
        v = service.team_view(refresh=False)
    except Exception as e:                      # noqa: BLE001  (no team folder yet, etc.)
        return {"error": str(e)}
    v = {k: x for k, x in v.items() if k not in ("folder", "candidates")}
    v["snapshots"] = [{"player": s.get("player"), "made": s.get("made")} for s in v.get("snapshots") or []]
    for p in v.get("players") or []:
        p.pop("snapshot", None)
    return private(v)


class PhoneAccess:
    """Starts and stops the phone server as Settings say; pairing; the status Settings shows."""

    def __init__(self, service, devices: Devices | None = None, ip_fn=tailscale_ip,
                 name_fn=tailscale_name, cert_fn=tailscale_cert):
        self.service = service
        self.devices = devices or Devices()
        self._ip_fn = ip_fn
        self._name_fn = name_fn
        self._cert_fn = cert_fn
        self.name: str | None = None           # the https name, when there's a certificate
        self.tls: ssl.SSLContext | None = None
        self.files: tuple[Path, Path] | None = None
        self.https_error: str | None = None
        self._renewing = False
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
            self._load_tls()
            try:
                self.srv = make_phone_server(self.service, self.devices, ip, port, self.tls)
            except OSError as e:
                self.error = f"couldn't listen on {ip}:{port} ({e.strerror or e})"
                return
            self.host, self.port, self.error = ip, self.srv.server_address[1], None
            threading.Thread(target=self.srv.serve_forever, name="r6playbook-phone", daemon=True).start()
            if self.tls is not None and not self._renewing:
                self._renewing = True
                threading.Thread(target=self._renew_loop, name="r6playbook-phone-cert", daemon=True).start()

    def _load_tls(self) -> None:
        """A certificate for this PC's Tailscale name, or plain http (https_error says why)."""
        self.tls, self.name, self.files = None, None, None
        name = self._name_fn()
        if not name:
            self.https_error = "no Tailscale name (turn on MagicDNS)"
            return
        files, why = self._cert_fn(name)
        if files is None:
            self.https_error = why
            return
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(str(files[0]), str(files[1]))
        except (ssl.SSLError, OSError) as e:
            self.https_error = f"the certificate couldn't be loaded ({e})"
            return
        self.tls, self.name, self.files, self.https_error = ctx, name, files, None

    def _renew_loop(self) -> None:
        """Every RENEW_S: `tailscale cert` again (it renews an ageing certificate); new
        connections get the new one."""
        import time
        while True:
            time.sleep(RENEW_S)
            with self.lock:
                if self.srv is None or self.tls is None or not self.name:
                    self._renewing = False
                    return
                before = self.files[0].stat().st_mtime if self.files else None
                files, why = self._cert_fn(self.name)
                if files and files[0].stat().st_mtime != before:
                    try:
                        self.tls.load_cert_chain(str(files[0]), str(files[1]))
                        self.files = files
                    except (ssl.SSLError, OSError):
                        pass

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
        if self.srv is None:
            return None
        return f"https://{self.name}:{self.port}/" if self.tls is not None else f"http://{self.host}:{self.port}/"

    def status(self) -> dict:
        return {"running": self.srv is not None, "address": self.address, "error": self.error,
                "tailscale": self.host or self._ip_fn(), "devices": self.devices.list(),
                "https": self.tls is not None, "https_error": self.https_error}

    def pair_link(self) -> dict:
        if self.srv is None:
            return {"error": self.error or "phone access is off"}
        code, exp = self.devices.new_code()
        url = f"{self.address}pair?code={code}"
        return {"url": url, "expires": _iso(exp), "qr": qr_svg(url)}
