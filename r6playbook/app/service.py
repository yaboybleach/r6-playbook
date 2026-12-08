"""The app's background side: settings, the recorder (in a thread it can stop), scans of new
recordings, and a status snapshot for the page and the tray (r6playbook.app).

Nothing here touches the game: the recorder captures from outside it (r6playbook.recorder), and
scans read finished files at low priority.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from ..paths import VIDEOS, VOICE, cli_cmd, data as _data  # noqa: E402
SETTINGS = _data("app_settings.json")
SCAN_POLL_S = 15.0                         # how often a waiting scan checks whether Siege is closed
SCANS = _data("recorded")          # where scans of new recordings go
DB = _data("history.db")           # the match history (r6playbook.history)
DEFAULTS = {
    "replays": str(VIDEOS),                 # where recordings go
    "watch": True,                          # wait for Siege and record it as soon as the app starts
    "monitor": None,                        # None: the one Siege is on (else 1 = main, ...)
    "mic": None,                            # None: Windows' default microphone
    "fps": 60,
    "quality": 23,                          # lower = better and bigger
    "auto_scan": True,                      # scan each recording when it's saved
    "mode": "match",                        # "match": one file per match; "session": one per Siege session
    "scan_while_playing": False,            # False: scans wait until Siege is closed
    "replay_folder": None,                  # Siege's MatchReplay folder; None: found automatically
    "window_monitor": None,                 # the app's window opens here (1 = main, then left to right)
    "window_start": "normal",               # "normal", "minimized" (taskbar) or "tray" (hidden)
    "callouts": "full",                     # CALLOUT_MODES
    "phone": False,                         # phone access over Tailscale (r6playbook.app.phone)
    "phone_port": 8767,
    "phone_transcripts": False,             # False: callouts show as "Callout at 1:57" on phones
    "snapshot_folder": None,                # None: no snapshots (r6playbook.snapshot); else e.g. Google Drive
    "notify_messages": True,                # Windows notifications for new team messages (never while Siege runs)
    "hotkeys": None,                        # {action: "Ctrl+Alt+R" or "" (off)}; None: the defaults (app.hotkeys)
    "numpad_calls": "game",                 # numpad play keys: "game" (while Siege runs), "always", "off"
    "call_sound": True,                     # a short tone for keys pressed in game
    "sound_volume": 35,                     # its volume, percent
    "caller_side": "attack",                # the side the numpad calls plays for (Numpad . switches)
    "layout": None,                         # Edit +: tab order, hidden tabs, boxes per page (clean_layout)
    "tour_done": False,                     # the app tour was seen (or skipped)
    "overlay": True,                        # the Overwolf app's in-game playbook (match found, bans, picks)
    "overlay_auto": True,                   # ... opens by itself when the map arrives
    "scoreboard_key": "Backquote",          # the Overwolf app's scoreboard: held to show (SCOREBOARD_KEYS)
    "live_tips": True,                      # the Overwolf app's live tips window (second monitor) opens at a match start
}
# the keys the in-game scoreboard can be held on (KeyboardEvent.code; desktop/src/scoreboard.ts)
SCOREBOARD_KEYS = ("Backquote", "Tab", "Backslash", *(f"F{n}" for n in range(1, 13)), "off")
WINDOW_STARTS = ("normal", "minimized", "tray")
# full: transcripts shown; minimal: only the callout words (fillers skipped); hidden: scored, nothing
# of what was said shown; off: callouts aren't recognised (no listening) or scored
CALLOUT_MODES = ("full", "minimal", "hidden", "off")
from ..report import REPORT_V  # noqa: E402  (older reports are re-built)
from .. import match_stats  # noqa: E402


def load_settings(path: Path = SETTINGS) -> dict:
    s = dict(DEFAULTS)
    if path.exists():
        try:
            s.update({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
    if not VOICE:                       # a build without voice recognition: no callouts to hear
        s["callouts"] = "off"
    return s


def clean_settings(new: dict, old: dict) -> dict:
    """Only known keys, with sane types and ranges."""
    s = _clean_settings(new, old)
    if not VOICE:
        s["callouts"] = "off"
    return s


def _clean_settings(new: dict, old: dict) -> dict:
    s = dict(old)
    for k, v in new.items():
        if k not in DEFAULTS:
            continue
        if k == "mode":
            s[k] = v if v in ("match", "session") else "match"
        elif k in ("watch", "auto_scan", "scan_while_playing", "phone", "phone_transcripts", "notify_messages", "overlay", "overlay_auto",
                   "live_tips"):
            s[k] = bool(v)
        elif k == "fps":
            s[k] = 30 if int(v) <= 30 else 60
        elif k == "quality":
            s[k] = max(15, min(35, int(v)))
        elif k == "monitor":
            s[k] = None if v in (None, "", 0, "0") else max(1, int(v))
        elif k == "mic":
            s[k] = (str(v).strip() or None) if v else None
        elif k == "replays":
            s[k] = str(v).strip() or DEFAULTS["replays"]
        elif k == "window_start":
            s[k] = v if v in WINDOW_STARTS else "normal"
        elif k == "callouts":
            s[k] = v if v in CALLOUT_MODES else "full"
        elif k == "window_monitor":
            s[k] = None if v in (None, "", 0, "0") else max(1, int(v))
        elif k in ("replay_folder", "snapshot_folder"):
            s[k] = (str(v).strip().strip('"').strip() or None) if v else None     # "Copy as path" adds quotes
        elif k == "hotkeys":
            from .hotkeys import clean
            s[k] = clean(v)
        elif k == "numpad_calls":
            s[k] = v if v in ("game", "always", "off") else "game"
        elif k == "call_sound":
            s[k] = bool(v)
        elif k == "sound_volume":
            s[k] = max(0, min(100, int(v)))
        elif k == "caller_side":
            s[k] = v if v in ("attack", "defense") else "attack"
        elif k == "phone_port":
            try:
                s[k] = min(65535, max(1024, int(v)))
            except (TypeError, ValueError):
                s[k] = DEFAULTS["phone_port"]
        elif k == "layout":
            s[k] = clean_layout(v)
        elif k == "tour_done":
            s[k] = bool(v)
        elif k == "scoreboard_key":
            s[k] = v if v in SCOREBOARD_KEYS else "Backquote"
    return s


MAX_LAYOUT_PAGES = 40                       # layout units: tabs and their sub-views (page.html UNITS)


def clean_layout(v) -> dict | None:
    """The player's layout (Edit +), stored locally only: {"tabs": {"order": [...], "hidden": [...]},
    "pages": {page: [{"id", "x", "y", "w", "h"}]}}. Ids and sizes are checked here; ids the page
    doesn't know (an older or newer version) are dropped by the page itself. None: the defaults."""
    if not isinstance(v, dict):
        return None
    ident = lambda x: isinstance(x, str) and 0 < len(x) <= 40 and x.replace(".", "").replace("-", "").replace("_", "").isalnum()  # noqa: E731
    tabs = v.get("tabs") if isinstance(v.get("tabs"), dict) else {}
    order = [t for t in tabs.get("order") or [] if ident(t)][:30]
    hidden = [t for t in tabs.get("hidden") or [] if ident(t) and t not in ("settings", "home")][:30]
    pages = {}
    for page, boxes in list((v.get("pages") or {}).items())[:MAX_LAYOUT_PAGES]:
        if not ident(page) or not isinstance(boxes, list):
            continue
        out = []
        for b in boxes[:40]:
            if not isinstance(b, dict) or not ident(b.get("id")):
                continue
            try:
                x, y, w, h = (int(b.get(k, 0)) for k in ("x", "y", "w", "h"))
            except (TypeError, ValueError):
                continue
            out.append({"id": b["id"], "x": max(0, min(11, x)), "y": max(0, min(200, y)),
                        "w": max(1, min(12, w)), "h": max(1, min(30, h))})
        pages[page] = out
    # the boxes this layout already knew: one the player took off stays off; one added by an update
    # (not in "seen") comes in at the end, marked New
    seen = [i for i in v.get("seen") or [] if ident(i)][:200]
    return {"tabs": {"order": list(dict.fromkeys(order)), "hidden": list(dict.fromkeys(hidden))}, "pages": pages,
            "seen": list(dict.fromkeys(seen))}


class Service:
    """Owns the recorder thread and the scan jobs. record_fn is r6playbook.recorder.record (a stand-in
    in tests)."""

    def __init__(self, settings_path: Path = SETTINGS, record_fn=None, scan_cmd=None,
                 scans_dir: Path = None, db: Path = None, replay_store: Path = None, playbook_dir: Path = None,
                 profile_path: Path = None, phone_devices: Path = None, phone_ip_fn=None, gep_logs: Path = None):
        from .. import playbook, profile, replays
        from . import phone
        self.phone = phone.PhoneAccess(self, phone.Devices(phone_devices) if phone_devices else None,
                                       **({"ip_fn": phone_ip_fn} if phone_ip_fn else {}))
        self.snapshot_info: dict = {"made": None, "path": None, "error": None}
        self._snap_fp = None
        self._snap_lock = threading.Lock()
        self.profile_path = Path(profile_path) if profile_path else profile.STORE
        self.play_store = Path(playbook_dir) / "playbook.json" if playbook_dir else playbook.STORE
        self.play_calls = Path(playbook_dir) / "play_calls.json" if playbook_dir else playbook.CALLS
        from .. import inbox as _inbox
        self.inbox_store = Path(playbook_dir) / "play_inbox.json" if playbook_dir else _inbox.STORE
        self.messages_read = Path(playbook_dir) / "messages_read.json" if playbook_dir else _data("messages_read.json")
        self.unread_messages = 0
        self.notify_fn = None                   # (title, text): the tray's Windows notification (r6playbook.app.main)
        self.open_window = None                 # shows the window (a second start of the app asks for it)
        self._msg_notified: set = set()
        self._msg_held: list = []
        self._msg_stop = threading.Event()
        self.hotkeys = None                     # r6playbook.app.hotkeys.Hotkeys, set by the app (main.py)
        self.open_caller = None                 # opens the play caller window (main.py)
        self._call_lock = threading.RLock()     # a take-back waits for a call still being saved
        self.gpu_path = Path(playbook_dir) / "gpu.json" if playbook_dir else _data("gpu.json")
        self.scrim_store = Path(playbook_dir) / "scrims.json" if playbook_dir else _data("scrims.json")
        self.board_dir = Path(playbook_dir) / "boards" if playbook_dir else _data("boards")
        self.blueprint_dir = Path(playbook_dir) / "blueprints" if playbook_dir else _data("blueprints")
        self._gpu_proc = None
        self.updates_dir = Path(playbook_dir) / "updates" if playbook_dir else _data("updates")
        self.log_dir = Path(playbook_dir) / "logs" if playbook_dir else _data("logs")
        self.update_state: dict = {"state": "none"}     # none, downloading, ready, error, installing
        self.shell = None                       # the desktop shell link when headless (r6playbook.app.shell)
        self.shell_records = False              # True: the shell records (Overwolf's recorder), not this app
        self.shell_recorder: dict = {}          # its recorder's state, as the shell last reported it
        self.shell_picks: dict = {}             # folder dialog answers from the shell, by request id
        self.gep_import = True                  # False: the desktop shell turns game event logs into matches
        self.quit_fn = None                     # quits the app (r6playbook.app.main): the update's hand-over
        self._upd_stop = threading.Event()
        self._upd_lock = threading.Lock()
        self._upd_notified = None
        self.settings_path = Path(settings_path)
        self.replay_store = Path(replay_store or replays.STORE)
        # the desktop shell's game event logs (desktop/src/gep.ts); beside a given replay store (tests)
        self.gep_logs = Path(gep_logs) if gep_logs else (replays.STORE.parent / "gep" if replay_store is None
                                                          else Path(replay_store).parent / "gep")
        self._replay_stop = threading.Event()
        self._durations: dict = {}
        self.scans_dir, self.db = Path(scans_dir or SCANS), Path(db or DB)
        self.settings = load_settings(self.settings_path)
        self.lock = threading.Lock()
        self._reanalysing = threading.Lock()   # one re-scoring pass at a time
        self.state = "off"                   # off, waiting, recording, finishing
        self.info: dict = {}
        self.log: deque = deque(maxlen=200)
        self.saved: list[str] = []
        self.scans: list[dict] = []
        self._stop: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._record_fn = record_fn
        self._default_scan_cmd = scan_cmd is None
        self._scan_cmd = scan_cmd or (lambda video, out: cli_cmd("scan", video,
                                                          "--out", out, "--jobs", str(self.scan_jobs()),
                                                          "--progress", out + "_progress.json"))
        self.listeners: list = []            # called with no arguments when the state changes
        self.waiting_scans: list[str] = []
        self._scan_now = False
        self._scheduler = None
        self._game_running = game_running

    # --- settings ---------------------------------------------------------------------------
    def save_settings(self, new: dict) -> dict:
        with self.lock:
            was_off = self.settings.get("callouts") == "off"
            before = dict(self.settings)
            cleaned = clean_settings(new, self.settings)
            self._check_snapshot_folder(cleaned.get("snapshot_folder"), before.get("snapshot_folder"))
            self.settings = cleaned
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.settings_path.write_text(json.dumps(self.settings, indent=1), encoding="utf-8")
            out = dict(self.settings)
        if was_off != (out.get("callouts") == "off"):     # scores with or without callout points
            threading.Thread(target=self.reanalyse, name="r6playbook-rescore", daemon=True).start()
        hk = self.hotkeys
        if hk is not None and before.get("hotkeys") != out.get("hotkeys"):
            hk.rebind(self.hotkey_bindings())
        if hk is not None and before.get("numpad_calls") != out.get("numpad_calls"):
            hk.recheck_numpad()
        if self.overwolf:                   # no phone access in the Overwolf app
            out["phone"] = self.settings["phone"] = False
        elif (before.get("phone"), before.get("phone_port")) != (out.get("phone"), out.get("phone_port")):
            self.phone.apply(out["phone"], out["phone_port"])
        if out.get("snapshot_folder") and out.get("snapshot_folder") != before.get("snapshot_folder"):
            threading.Thread(target=self.snapshot, kwargs={"force": True}, name="r6playbook-snapshot", daemon=True).start()
        return out

    @property
    def overwolf(self) -> bool:
        """The Overwolf app (this app runs as the desktop shell's helper). It leaves out phone access
        (Tailscale), voice recognition and the team-folder updater: Overwolf delivers the updates
        (Appstore only), and the others wait for a separate edition."""
        return self.shell is not None

    # --- phone access and snapshots ---------------------------------------------------------
    def phone_mode(self) -> str:
        """How callouts show on phones: as on the PC when allowed, else scored with no transcript."""
        mode = self.settings.get("callouts", "full")
        return mode if mode == "off" or self.settings.get("phone_transcripts") else "hidden"

    def phone_status(self) -> dict:
        return {**self.phone.status(), "enabled": bool(self.settings.get("phone")),
                "port": self.settings.get("phone_port"), "transcripts": bool(self.settings.get("phone_transcripts"))}

    def snapshot(self, force: bool = False) -> dict:
        """Write the stats snapshot to the snapshot folder when something changed since the last
        one (force: anyway). Returns snapshot_info."""
        from .. import snapshot
        folder = self.settings.get("snapshot_folder")
        if not folder:
            return self.snapshot_info
        with self._snap_lock:
            try:
                fp = snapshot.fingerprint(self)
                if not force and fp == self._snap_fp:
                    return self.snapshot_info
                if not Path(folder).is_dir():         # never made here: a wrong path would make a stray folder in Drive
                    raise OSError(f"{folder} isn't there (is Google Drive running?)")
                f = snapshot.write(Path(folder), snapshot.build(self))
                self._snap_fp = fp
                self.snapshot_info = {"made": datetime.now().isoformat(timespec="seconds"), "path": str(f), "error": None}
                self._log(f"stats snapshot saved: {f}")
            except Exception as e:                  # noqa: BLE001 - shown in Settings, tried again next time
                self.snapshot_info = {**self.snapshot_info, "error": f"{type(e).__name__}: {e}"}
        return self.snapshot_info

    def _check_snapshot_folder(self, folder: str | None, before: str | None) -> None:
        """A new snapshot folder must be there already, except the app's own suggestion in My Drive
        (made now). A typed path that's a little off would otherwise make a new folder in Drive
        next to the team folder."""
        from .. import snapshot
        if not folder or folder == before or Path(folder).is_dir():
            return
        sug = snapshot.suggested_folder()
        if sug and Path(folder) == sug and sug.parent.is_dir():
            sug.mkdir(exist_ok=True)
            return
        raise ValueError(f"{folder} isn't there. In File Explorer, open the team folder (Google Drive, My Drive, "
                         "then the shared folder: add a shortcut to it in My Drive first) and copy the path from "
                         "the address bar.")

    # --- the in-game playbook (the Overwolf app's overlay, desktop/src/overlay.ts) -----------------
    def overlay_view(self, raw_map: str | None, side: str | None) -> dict:
        """The playbook for the match being loaded: the map Siege reports (its own name, e.g.
        'KAFE DOSTOYEVSKY'), your side. Your starred plays that fit the map, in numpad order (the play
        caller's keys), each with how it does here."""
        from ..gep_match import map_name
        side = side if side in ("attack", "defense") else "attack"
        m = map_name(raw_map) if raw_map else None
        pb = self.playbook(m, side, None)
        slots = {sl["id"]: sl["n"] for sl in self.caller_slots().get(side, [])}
        order = {"recommended": 0, "trying": 1, "even": 2, "new": 3, "avoid": 4}
        plays = []
        for p in pb.get("plays") or []:
            if p.get("hidden") or not (p.get("fav") or p["id"] in slots):
                continue
            if p.get("side") not in (side, "both", None, "") or (p.get("map") and m and p["map"] != m):
                continue
            here = p.get("here") or {}
            plays.append({"id": p["id"], "name": p["name"], "kind": p.get("kind"), "site": p.get("site") or "",
                          "summary": p.get("summary") or "", "slot": slots.get(p["id"]),
                          "verdict": here.get("verdict"), "rate": here.get("rate"), "n": here.get("n", 0)})
        # in numpad order (1, 2, 3...: the keys you press), whatever their record here; plays without
        # a key after them, the ones that do best on this map first
        plays.sort(key=lambda p: (p["slot"] or 99, order.get(p["verdict"], 3), p["name"].lower()))
        return {"map": m, "side": side, "plays": plays[:9]}

    # --- exported layouts (Edit + > Export / Import, r6playbook.layouts) --------------------------
    def layouts_view(self, folder: str | None = None) -> dict:
        from .. import layouts
        default = layouts.default_folder(self.settings.get("snapshot_folder"))
        f = Path(folder) if folder else default
        return {"default": str(default), "folder": str(f), "team": str(default) != str(layouts._data("layouts")),
                "files": layouts.listing(f)}

    def layouts_export(self, name: str | None, folder: str | None, layout: dict | None = None) -> dict:
        """The layout on screen (Edit +, not saved yet), else the saved one, to a file."""
        from .. import layouts, replays
        from ..team import me_of
        layout = clean_layout(layout) if layout else self.settings.get("layout")
        if not layout:
            raise ValueError("arrange your layout with Edit + and press Done first")
        me = me_of(replays.stored(self.replay_store)) or {}
        f = layouts.export(layout, name, Path(folder) if folder else layouts.default_folder(self.settings.get("snapshot_folder")),
                           me.get("name"))
        self._log(f"layout exported: {f}")
        return {"path": str(f), **self.layouts_view(str(f.parent))}

    def layouts_import(self, path: str) -> dict:
        """A layout file -> the player's layout (checked), saved like Edit + > Done."""
        from .. import layouts
        doc = layouts.read(path)
        layout = clean_layout(doc["layout"])
        if layout is None:
            raise ValueError("that layout is empty")
        self.save_settings({"layout": layout})
        self._log(f"layout imported: {doc.get('name')}")
        return {"layout": self.settings.get("layout"), "name": doc.get("name")}

    # --- the team folder: quick setup on Google Drive or OneDrive (r6playbook.teamfolder) ---------
    def teamfolder_view(self) -> dict:
        from .. import snapshot, teamfolder
        from ..team import load_team
        folder = self.settings.get("snapshot_folder")
        name = None
        if folder and snapshot.is_team_folder(Path(folder)):
            try:
                name = (load_team(Path(folder)) or {}).get("name")
            except (OSError, ValueError):
                pass
        return {"clouds": teamfolder.clouds(), "teams": teamfolder.team_folders(), "current": folder,
                "current_ok": bool(folder) and snapshot.is_team_folder(Path(folder)), "current_name": name,
                "share": teamfolder.SHARE_HELP, "install": teamfolder.INSTALL}

    def teamfolder_create(self, cloud: str, name: str | None) -> dict:
        """A new team folder in that cloud folder, with you on its roster, made this app's team folder."""
        from .. import replays, teamfolder
        from ..team import me_of
        folder = teamfolder.create(cloud, name, me_of(replays.stored(self.replay_store)))
        self.save_settings({"snapshot_folder": str(folder)})
        self._log(f"team folder made: {folder}")
        return {**self.teamfolder_view(), "made": str(folder)}

    def teamfolder_use(self, path: str) -> dict:
        """Join a team folder found on this PC (or any folder with a team roster in it)."""
        from .. import snapshot
        p = Path(path)
        if not snapshot.is_team_folder(p):
            raise ValueError("that folder has no team roster in it: ask your IGL to share the team folder")
        self.save_settings({"snapshot_folder": str(p)})
        self._log(f"joined the team folder: {p}")
        return self.teamfolder_view()

    def teamfolder_open(self) -> bool:
        """Show the team folder in File Explorer (to share it: right-click > Share)."""
        folder = self.settings.get("snapshot_folder")
        if not folder or not Path(folder).is_dir() or sys.platform != "win32":
            return False
        subprocess.Popen(["explorer", "/select,", str(Path(folder))])
        return True

    def snapshot_status(self) -> dict:
        from .. import snapshot
        folder = self.settings.get("snapshot_folder")
        return {**self.snapshot_info, "folder": folder,
                "team_folder": bool(folder) and snapshot.is_team_folder(Path(folder)),
                "suggested": str(snapshot.suggested_folder() or "") or None}

    # --- recorder ---------------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start_recorder(self, now: bool = False) -> bool:
        """Start watching for the game (or record at once with now=True). False if it's already on.
        When the desktop shell records, it's asked to start a recording now."""
        if self.shell_records:
            if self.shell is None or self.shell_recorder.get("in_match"):
                return False
            self.shell.emit("record", what="start")
            return True
        if self.running:
            return False
        fn = self._record_fn
        if fn is None:
            from ..recorder import record as fn
        s = dict(self.settings)
        self._stop = threading.Event()
        self._control = {"session": None}
        self._set("starting", {})

        def run():
            try:
                fn(Path(s["replays"]), now=now, monitor=s["monitor"], mic=s["mic"], fps=s["fps"],
                   quality=s["quality"], after=self._after_save, log=self._log, stop=self._stop,
                   on_state=self._on_state, mode=s["mode"], replay_folder=s.get("replay_folder"),
                   control=self._control)
            except Exception as e:      # noqa: BLE001  (show it on the page instead of dying quietly)
                self._log(f"recorder error: {e}")
            finally:
                self._set("off", {})

        self._thread = threading.Thread(target=run, name="r6playbook-recorder", daemon=True)
        self._thread.start()
        return True

    def mark_match(self, what: str = "toggle") -> str:
        """The player's own mark: "start" (a match began), "end" (it's over: save it now) or
        "toggle" (whichever fits). Returns "start", "end" or why it can't ("off", "session")."""
        if self.shell_records:          # the shell's recorder: it starts or saves the recording
            if self.shell is None or not self.shell_recorder.get("siege"):
                return "off"
            if what == "toggle":
                what = "end" if self.shell_recorder.get("in_match") else "start"
            if what not in ("start", "end"):
                return "off"
            self.shell.emit("record", what=what)
            self._log("you marked the match " + ("start" if what == "start" else "over: saving it"))
            return what
        sess = (getattr(self, "_control", None) or {}).get("session")
        if not self.running or sess is None:
            return "off"
        if sess.mode != "match":
            return "session"
        if what == "toggle":
            what = "end" if sess.tracker.in_match else "start"
        if what not in ("start", "end") or not sess.mark(what):
            return "off"
        self._log("you marked the match " + ("start" if what == "start" else "over: saving it"))
        return what

    def stop_recorder(self, wait: float = 0.0) -> None:
        """Stop; a recording in progress is finished into its MP4 first. When the desktop shell
        records, it's asked to save the recording now (on quit it finishes it by itself)."""
        if self.shell_records:
            if not wait and self.shell is not None and self.shell_recorder.get("in_match"):
                self.shell.emit("record", what="end")
            return
        if self._stop is not None:
            self._stop.set()
        if wait and self._thread is not None:
            self._thread.join(wait)

    def _on_state(self, name: str, info: dict) -> None:
        if name == "saved":             # a match (or the session) was saved: the state stays
            if info.get("path"):
                with self.lock:
                    self.saved.append(info["path"])
                    self.info = {**self.info, "last_saved": {"name": Path(info["path"]).name,
                                                             "at": datetime.now().isoformat(timespec="seconds")}}
                self._log(f"saved {Path(info['path']).name}")
                if self.notify_fn and not game_running():     # no pop-up over the game
                    try:
                        self.notify_fn("Match saved", Path(info["path"]).name)
                    except Exception:   # noqa: BLE001
                        pass
            self._set(self.state, self.info)
            return
        if name == "match":             # in or out of a match, while recording
            with self.lock:
                info = {**self.info, "in_match": info.get("in_match"), "match_since": info.get("since")}
                state = self.state
            self._set(state, info)
            return
        if name == "saving":            # a match being saved (or, once, whether the replay folder was found)
            s = info.get("saving")
            with self.lock:
                cur, state = dict(self.info), self.state
            if isinstance(s, dict) and set(s) == {"replays"}:
                cur["replays_found"] = s["replays"]
                if not s["replays"]:
                    self._log("no replay folder found: a match is saved 4 min after its last round "
                              "(Settings, Recording: choose Siege's MatchReplay folder)")
            elif s:
                if not cur.get("saving"):
                    self._log("match over: saving it")
                cur["saving"] = {**(cur.get("saving") or {}), **s}
            else:
                cur.pop("saving", None)
            if info.get("quiet"):
                with self.lock:
                    self.info = cur
                return
            self._set(state, cur)
            return
        if name == "stopped":
            return                      # the thread's finally sets "off"
        self._set(name, info)

    def _set(self, state: str, info: dict) -> None:
        with self.lock:
            self.state, self.info = state, dict(info)
        for f in list(self.listeners):
            try:
                f()
            except Exception:           # noqa: BLE001
                pass

    def _log(self, *parts) -> None:
        line = " ".join(str(p) for p in parts)
        with self.lock:
            self.log.append(f"{datetime.now():%H:%M:%S} {line}")
        self._log_file(line)

    LOG_MAX = 2_000_000

    def _log_file(self, line: str) -> None:
        """The recorder and scan messages, kept in logs/recorder.log (2 MB, then one older file)
        so a tester can send them after the app has closed."""
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            f = self.log_dir / "recorder.log"
            if f.exists() and f.stat().st_size > self.LOG_MAX:
                f.replace(self.log_dir / "recorder.1.log")
            with open(f, "a", encoding="utf-8", errors="replace") as fh:
                fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}\n")
        except OSError:
            pass

    def diagnostics(self, dest: Path | None = None) -> Path:
        """A zip for a bug report: the logs, the version, settings without paths, the graphics card
        check, the recorder's state and whether Siege's replay folder was found. No video, no
        voice, no match data."""
        import platform
        import re
        import zipfile
        from .. import __version__, replays
        home = str(Path.home())

        def scrub(s: str) -> str:
            s = s.replace(home, "%USERPROFILE%").replace(home.replace("\\", "/"), "%USERPROFILE%")
            return re.sub(r"(?i)(token|key|secret)([\"'=: ]+)[A-Za-z0-9_\-]{12,}", r"\1\2<removed>", s)
        dest = Path(dest) if dest else Path.home() / "Downloads"
        dest.mkdir(parents=True, exist_ok=True)
        out = dest / f"R6 Playbook diagnostics {datetime.now():%Y-%m-%d %H-%M}.zip"
        with self.lock:
            st = {"state": self.state, **{k: v for k, v in self.info.items() if k != "folder"}}
            log = list(self.log)
        settings = {k: ("<path>" if isinstance(v, str) and (":\\" in v or v.startswith("\\\\")) else v)
                    for k, v in self.settings.items()}
        rf = None
        try:
            rf = replays.find_folder(self.settings.get("replay_folder"))
        except Exception:               # noqa: BLE001
            pass
        info = {"version": __version__, "windows": platform.platform(), "python": platform.python_version(),
                "recorder": st, "settings": settings, "game_running": game_running(),
                "replay_folder": {"found": rf is not None, "where": replays.folder_kind(rf) if rf else None},
                "made": datetime.now().isoformat(timespec="seconds")}
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("info.json", scrub(json.dumps(info, indent=1, default=str)))
            z.writestr("recent.log", scrub("\n".join(log)))
            for f in [self.log_dir / "app.log", self.log_dir / "recorder.log", self.log_dir / "recorder.1.log",
                      self.updates_dir / "install.log", self.updates_dir / "pending.json", _data("gpu.json")]:
                try:
                    if f.is_file():
                        data = f.read_bytes()[-3_000_000:].decode("utf-8", "replace")
                        z.writestr(f.name, scrub(data))
                except OSError:
                    continue
        return out

    # --- scans ------------------------------------------------------------------------------
    def _after_save(self, path) -> None:
        if self.settings.get("auto_scan"):
            self.queue_scan(str(path))

    def shell_recorder_state(self, body: dict) -> dict:
        """The desktop shell's recorder state (POST /api/shell/recorder): siege (running),
        in_match (recording a match), started (ISO time), why."""
        started = None
        if body.get("started"):             # the shell's clock is UTC ("...Z"): this app's is local
            try:
                t = datetime.fromisoformat(str(body["started"]).replace("Z", "+00:00"))
                started = (t.astimezone().replace(tzinfo=None) if t.tzinfo else t).isoformat(timespec="seconds")
            except ValueError:
                started = None
        self.shell_recorder = {"siege": bool(body.get("siege")), "in_match": bool(body.get("in_match")),
                               "started": started,
                               "why": str(body.get("why") or "")[:40]}
        self._set(self.state, self.info)            # the page and the tray hear of it
        return self.shell_recorder

    def record_toggle(self) -> str:
        """The record hotkey: "on" (started) or "off" (stopped)."""
        busy = self.shell_recorder.get("in_match") if self.shell_records else self.running
        if busy:
            self.stop_recorder()
            return "off"
        self.start_recorder(now=True)
        return "on"

    def recording_new(self, video: str) -> dict:
        """A recording the desktop shell made (Overwolf's recorder): scanned like this app's own,
        and the game event logs read, so its match has its record. Only an .mp4 in the recordings
        folder is taken."""
        p = Path(video).resolve()
        root = Path(self.settings.get("replays") or VIDEOS).resolve()
        if p.suffix.lower() != ".mp4" or not p.is_file() or root not in p.parents:
            raise ValueError("not a recording in the recordings folder")
        try:
            from .. import gep_match
            if self.gep_import:
                gep_match.import_logs(self.gep_logs, self.replay_store, log=self._log)
        except Exception as e:                      # noqa: BLE001 - the scan still runs
            self._log(f"game events: {type(e).__name__}: {e}")
        self.info = {**self.info, "last_saved": {"name": p.name, "at": datetime.now().isoformat(timespec="seconds")}}
        queued = bool(self.settings.get("auto_scan"))

        def then():                     # seekable in the player first (r6playbook.remux), then scanned
            from .. import remux
            remux.remux(p, log=self._log)
            if queued:
                self.queue_scan(str(p))
        threading.Thread(target=then, name="r6playbook-remux", daemon=True).start()
        return {"queued": queued}

    def fix_recordings(self, quiet_s: float = 120) -> int:
        """Overwolf recordings still in fragmented MP4 (made before the rewrite, or the app closed
        before it ran) -> ordinary MP4, so the player can seek them. Files written in the last
        quiet_s seconds are left alone: one may be recording. Returns how many were rewritten."""
        from .. import remux
        root = Path(self.settings.get("replays") or VIDEOS)
        n = 0
        for f in sorted(list(root.glob("*.mp4")) + list((root / "Overwolf").glob("*.mp4"))):
            try:
                if time.time() - f.stat().st_mtime < quiet_s or not remux.is_fragmented(f):
                    continue
            except OSError:
                continue
            n += remux.remux(f, log=self._log)
        return n

    def queue_scan(self, video: str) -> None:
        """Scan later: one at a time, and (unless scan_while_playing) only once Siege is closed,
        so a scan never competes with the game."""
        with self.lock:
            self.waiting_scans.append(video)
        self._log(f"scan queued: {Path(video).name}")
        if self._scheduler is None or not self._scheduler.is_alive():
            self._scheduler = threading.Thread(target=self._run_scans, name="r6playbook-scans", daemon=True)
            self._scheduler.start()

    def scan_jobs(self) -> int:
        """Parts a scan reads at once: a quarter of the CPU's threads, 2 to 6 (6 parts read a
        24-min match about a third faster than 2 on a 24-thread CPU; more barely helps). Only 2
        while Siege runs (a scan that's allowed to run during games stays light)."""
        import os
        if self._game_running():
            return 2
        return max(2, min(6, (os.cpu_count() or 8) // 4))

    def _run_scans(self):
        while True:
            with self.lock:
                if not self.waiting_scans:
                    return
                busy = any(j["proc"].poll() is None for j in self.scans)
            if busy or (not self.settings.get("scan_while_playing") and not self._scan_now and self._game_running()):
                time.sleep(SCAN_POLL_S if not busy else 2.0)
                continue
            with self.lock:
                video = self.waiting_scans.pop(0)
                if not self.waiting_scans:
                    self._scan_now = False      # "scan now" covers the queue it started
            self.scan(video)

    def scan(self, video: str) -> dict:
        out = str(self.scans_dir / Path(video).stem)
        self.scans_dir.mkdir(parents=True, exist_ok=True)
        log = open(out + "_scan.log", "w", encoding="utf-8")
        cmd = self._scan_cmd(video, out)
        if self._default_scan_cmd and self.settings.get("callouts") == "off":
            cmd = cmd + ["--no-listen"]
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, cwd=str(ROOT),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        job = {"video": video, "out": out, "started": datetime.now().isoformat(timespec="seconds"), "proc": p,
               "progress": out + "_progress.json"}
        with self.lock:
            self.scans.append(job)
        self._log(f"scanning {Path(video).name}")

        def done():
            code = p.wait()
            log.close()
            if job.get("cancelled"):
                self._log(f"scan cancelled: {Path(video).name}")
            elif job.get("stopped"):
                self._log(f"scan stopped: {Path(video).name} (it runs again next time the app starts)")
            elif code == 0:
                new = self.rename_scanned(video)
                name = Path(new or out).stem if new else Path(out).name
                n = self.sync_history(only=name)
                self._log(f"scan done: {Path(new or video).name}" + (f" (added to your matches: {n})" if n else ""))
            else:
                Path(out + "_scan.failed").write_text(f"exit code {code}\n", encoding="utf-8")
                self._log(f"scan failed: {Path(video).name} (see {Path(out).name}_scan.log)")
            self._set(self.state, self.info)
        threading.Thread(target=done, name="r6playbook-scan-watch", daemon=True).start()
        return job

    # --- the Scans tab ----------------------------------------------------------------------
    def scan_list(self) -> dict:
        """Every recording in the replays folder with its scan status, newest first."""
        from ..progress import overall
        folder = Path(self.settings["replays"])
        files = sorted(folder.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True) if folder.exists() else []
        with self.lock:
            running = {str(Path(j["video"]).resolve()): j for j in self.scans if j["proc"].poll() is None}
            waiting = [str(Path(v).resolve()) for v in self.waiting_scans]
        by_video = {}
        for m in self._history_matches():
            if m["video"]:
                by_video.setdefault(str(Path(m["video"]).resolve()), []).append(m["id"])
        playing = self._game_running()
        held = playing and not self.settings.get("scan_while_playing") and not self._scan_now
        from ..progress import remaining, scan_rate
        rate = scan_rate(self.scans_dir, jobs=self.scan_jobs())
        with self.lock:
            started = {str(Path(j["video"]).resolve()): j.get("started") for j in self.scans if j["proc"].poll() is None}
        ahead = 0.0                             # seconds of scanning before the next queued one starts
        etas = {}
        for key in running:
            p = overall(running[key].get("progress") or "") or {"percent": 0}
            try:
                el = (datetime.now() - datetime.fromisoformat(started[key])).total_seconds()
            except (KeyError, TypeError, ValueError):
                el = 0.0
            etas[key] = remaining(self._duration(key), el, p.get("percent") or 0, rate)
            ahead += etas[key]
        for key in waiting:
            etas[key] = ahead + rate * self._duration(key)      # finished by then
            ahead = etas[key]
        out = []
        for f in files:
            key, pre = str(f.resolve()), str(self.scans_dir / f.stem)
            item = {"name": f.name, "size_gb": round(f.stat().st_size / 1e9, 2),
                    "saved": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="minutes"),
                    "matches": by_video.get(key, [])}
            if key in running:
                item["status"] = "scanning"
                item["progress"] = overall(running[key].get("progress") or pre + "_progress.json") or \
                    {"stage": "starting", "percent": 0}
                item["eta_s"] = round(etas.get(key, 0))
            elif key in waiting:
                item["status"] = "queued"
                item["place"] = waiting.index(key) + 1
                item["eta_s"] = round(etas.get(key, 0))         # done this long after scanning resumes
            elif Path(pre + "_fights.csv").exists() or Path(pre + "_m1_fights.csv").exists():
                item["status"] = "scanned"
            elif Path(pre + "_scan.failed").exists():
                item["status"] = "failed"
                item["why"] = _last_error(pre + "_scan.log")
            else:
                item["status"] = "not scanned"
            out.append(item)
        return {"recordings": out, "siege_open": playing, "held": held,
                "auto_scan": bool(self.settings.get("auto_scan")), "queue_s": round(ahead),
                "rate": round(rate, 3), "jobs": self.scan_jobs()}

    def _replay(self, name: str) -> Path | None:
        """A recording in the replays folder by file name (nothing outside it)."""
        folder = Path(self.settings["replays"]).resolve()
        f = (folder / Path(str(name)).name).resolve()
        return f if f.parent == folder and f.suffix.lower() == ".mp4" and f.exists() else None

    def queue_names(self, names: list[str]) -> int:
        """Queue the chosen recordings (a scanned or failed one is scanned again)."""
        n = 0
        with self.lock:
            busy = {str(Path(j["video"]).resolve()) for j in self.scans if j["proc"].poll() is None}
            busy |= {str(Path(v).resolve()) for v in self.waiting_scans}
        for name in names:
            f = self._replay(name)
            if f is None or str(f) in busy:
                continue
            Path(str(self.scans_dir / f.stem) + "_scan.failed").unlink(missing_ok=True)
            Path(str(self.scans_dir / f.stem) + "_scan.skip").unlink(missing_ok=True)
            self.queue_scan(str(f))
            busy.add(str(f))
            n += 1
        return n

    def cancel_scan(self, name: str) -> bool:
        """Take a recording off the queue, or stop its scan if it's running."""
        f = self._replay(name)
        if f is None:
            return False
        self.scans_dir.mkdir(parents=True, exist_ok=True)
        Path(str(self.scans_dir / f.stem) + "_scan.skip").write_text("cancelled in the app\n", encoding="utf-8")
        with self.lock:
            before = len(self.waiting_scans)
            self.waiting_scans[:] = [v for v in self.waiting_scans if Path(v).resolve() != f]
            removed = len(self.waiting_scans) != before
            job = None if removed else next(
                (j for j in self.scans if j["proc"].poll() is None and Path(j["video"]).resolve() == f), None)
            if job is not None:
                job["stopped"] = job["cancelled"] = True
        if removed:
            self._log(f"scan cancelled: {f.name}")      # outside the lock: _log takes it too
            return True
        if job is None:
            Path(str(self.scans_dir / f.stem) + "_scan.skip").unlink(missing_ok=True)    # nothing was cancelled
            return False
        kill_tree(job["proc"].pid)
        return True

    def rename_scanned(self, video: str) -> str | None:
        """After its scan: name a recording, and its scan files, by when and where it was played
        ("2026-11-27_22-31 Outback.mp4"; a recording of two matches: "... Bank + Clubhouse").
        Only recordings in the app's own replays folder; returns the new path, or None when it
        stays as it is (not ours, already named, or in use)."""
        import re
        src = Path(video)
        folder = Path(self.settings["replays"]).resolve()
        if not src.exists() or src.resolve().parent != folder or re.match(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2} ", src.stem):
            return None
        old = src.stem
        metas = sorted(self.scans_dir.glob(old + "_m*_meta.json")) or [self.scans_dir / (old + "_meta.json")]
        maps = [map_title(_json(m).get("map")) for m in metas if m.exists()]
        maps = list(dict.fromkeys(maps)) or ["Unknown map"]
        at = played_at({"prefix": str(self.scans_dir / old), "video": str(src)})
        base = f"{at:%Y-%m-%d_%H-%M} " + " + ".join(maps)
        base = re.sub(r'[<>:"/\\|?*]', "", base)
        new, k = base, 2
        while (folder / (new + src.suffix)).exists() or any(self.scans_dir.glob(new + "_*")):
            new, k = f"{base} ({k})", k + 1
        dest = folder / (new + src.suffix)
        try:
            src.rename(dest)
        except OSError as e:                    # open in the player, or the disk said no: keep the name
            self._log(f"couldn't rename {src.name}: {e.strerror or e}")
            return None
        for f in sorted(self.scans_dir.glob(old + "_*")):
            try:
                f.rename(f.with_name(new + f.name[len(old):]))
            except OSError:
                pass
        for m in self.scans_dir.glob(new + "*_meta.json"):        # the scan's files point at the video
            d = _json(m)
            if d.get("video"):
                d["video"] = str(dest)
                m.write_text(json.dumps(d, indent=1), encoding="utf-8")
        from .. import history
        if self.db.exists():
            con = history.connect(self.db)
            try:
                history.forget(con, str(self.scans_dir / old))
            finally:
                con.close()
        self._log(f"renamed {src.name} -> {dest.name}")
        return str(dest)

    def delete_scans(self, names: list[str], with_video: bool = False) -> dict:
        """Delete the scans of recordings in the replays folder (and the recordings too, when
        with_video). A recording kept without its scan isn't scanned again by itself. Recordings
        being scanned or waiting are left alone."""
        from .. import history
        with self.lock:
            busy = {str(Path(j["video"]).resolve()) for j in self.scans if j["proc"].poll() is None}
            busy |= {str(Path(v).resolve()) for v in self.waiting_scans}
        done = {"scans": 0, "videos": 0, "skipped": []}
        for name in names:
            f = self._replay(name)
            if f is None:
                continue
            if str(f) in busy:
                done["skipped"].append(f.name)
                continue
            pre = self.scans_dir / f.stem
            for g in list(self.scans_dir.glob(f.stem + "_*")):
                try:
                    g.unlink()
                except OSError:
                    pass
            if self.db.exists():
                con = history.connect(self.db)
                try:
                    history.forget(con, str(pre))
                finally:
                    con.close()
            done["scans"] += 1
            if with_video:
                try:
                    f.unlink()
                    done["videos"] += 1
                except OSError as e:
                    done["skipped"].append(f"{f.name} ({e.strerror or e})")
            else:
                self.scans_dir.mkdir(parents=True, exist_ok=True)
                Path(str(pre) + "_scan.skip").write_text("scan deleted in the app\n", encoding="utf-8")
        self._log(f"deleted {done['scans']} scan{'s' if done['scans'] != 1 else ''}"
                  + (f" and {done['videos']} recording{'s' if done['videos'] != 1 else ''}" if done["videos"] else ""))
        return done

    def _history_matches(self) -> list[dict]:
        from .. import history
        if not self.db.exists():
            return []
        con = history.connect(self.db)
        try:
            return history.matches(con)
        finally:
            con.close()

    def stop_scans(self) -> int:
        """Stop running scans (with their worker processes) and forget queued ones. A stopped
        scan isn't marked failed: it's queued again the next time the app starts."""
        with self.lock:
            self.waiting_scans.clear()
            running = [j for j in self.scans if j["proc"].poll() is None]
            for j in running:
                j["stopped"] = True
        for j in running:
            kill_tree(j["proc"].pid)
        return len(running)

    def unscanned(self) -> list[str]:
        """Recordings in the replays folder with no finished scan (and no failed one)."""
        folder = Path(self.settings["replays"])
        if not folder.exists():
            return []
        out = []
        for f in sorted(folder.glob("*.mp4"), key=lambda f: f.stat().st_mtime):
            pre = self.scans_dir / f.stem
            done = Path(str(pre) + "_fights.csv").exists() or Path(str(pre) + "_m1_fights.csv").exists()
            skipped = Path(str(pre) + "_scan.failed").exists() or Path(str(pre) + "_scan.skip").exists()
            if not done and not skipped:
                out.append(str(f))
        return out

    def scan_toggle(self) -> str:
        """The Start / stop scans hotkey: stop the running and queued scans, or else scan every
        recording that hasn't been scanned, now, even if Siege is open (you asked: it uses 2 parts
        then, so it stays light). "stopped", "started" or "none"."""
        with self.lock:
            busy = any(j["proc"].poll() is None for j in self.scans) or bool(self.waiting_scans)
        if busy:
            n = self.stop_scans()
            self._scan_now = False
            self._log(f"scans stopped by hotkey ({n} running)")
            return "stopped"
        todo = self.unscanned()
        if not todo:
            return "none"
        self._scan_now = True
        for v in todo:
            self.queue_scan(v)
        return "started"

    def resume_scans(self) -> int:
        """Queue the recordings whose scan never finished (e.g. stopped when the app closed)."""
        if not self.settings.get("auto_scan"):
            return 0
        with self.lock:
            busy = {j["video"] for j in self.scans if j["proc"].poll() is None} | set(self.waiting_scans)
        todo = [v for v in self.unscanned() if v not in busy]
        for v in todo:
            self.queue_scan(v)
        return len(todo)

    # --- match history ----------------------------------------------------------------------
    def sync_history(self, only: str | None = None) -> int:
        """Add scans in scans_dir that the history doesn't have yet (or that changed). only: a
        scan's name (its _m1, _m2 parts included). Returns how many were added."""
        from .. import history
        if not self.scans_dir.exists():
            return 0
        n = 0
        with self.lock:
            con = history.connect(self.db)
            try:
                for prefix in history.analysed([self.scans_dir]):
                    name = Path(prefix).name
                    if only and not (name == only or name.startswith(only + "_m")):
                        continue
                    if history.stale(con, prefix):
                        history.ingest(con, prefix)
                        n += 1
            finally:
                con.close()
        return n

    def matches(self) -> list[dict]:
        from .. import history
        rows = []
        if self.db.exists():
            con = history.connect(self.db)
            try:
                rows = history.matches(con)
            finally:
                con.close()
        linked, alone = self._links(rows)
        from .. import scrims
        store = scrims.load(self.scrim_store)
        out = []
        for m in rows:
            meta = _json(Path(m["prefix"] + "_meta.json"))
            rep = linked.get(m["id"])
            sc = scrims.tag(rep["key"] if rep else "scan:" + Path(m["prefix"]).name, (rep or {}).get("match_type"), store)
            out.append({"id": m["id"], "name": Path(m["prefix"]).name, "map": map_title(m["map"]),
                        "played": m["played"],
                        "at": (linked[m["id"]]["started"][:16] if m["id"] in linked
                               else played_at(m).isoformat(timespec="minutes")),
                        "rounds": meta.get("rounds"), "score": meta.get("total"),
                        "fights": m["fights"], "sides": _sides(m["prefix"]),
                        "video": bool(m["video"] and Path(m["video"]).exists()),
                        "report": Path(m["prefix"] + "_report.html").exists(),
                        "result": _result(linked.get(m["id"])), "limited": False,
                        "stats": _stats_line(linked.get(m["id"])), "scrim": sc["on"], "opponent": sc["opponent"],
                        "scrim_key": sc["key"]})
        for r in alone:
            sc = scrims.tag(r["key"], r.get("match_type"), store)
            out.append({**_replay_row(r), "stats": _stats_line(r), "scrim": sc["on"], "opponent": sc["opponent"],
                        "scrim_key": r["key"]})
        return sorted(out, key=lambda m: m["at"] or "", reverse=True)

    def match_detail(self, match_id: int, mode: str | None = None) -> dict | None:
        m = self._match(match_id)
        if m is None:
            return None
        prefix = m["prefix"]
        rep = self._links([m])[0].get(m["id"])
        mode = mode or self.settings.get("callouts", "full")
        intel = _intel(rep, prefix)
        called = self.round_plays(rep, [m])
        from .. import scrims
        return {"id": m["id"], "name": Path(prefix).name, "map": map_title(m["map"]), "played": m["played"],
                "map_link": stratbook(m["map"]),
                "unknown": _unknown(rep),
                "scrim": scrims.tag(rep["key"] if rep else "scan:" + Path(prefix).name, (rep or {}).get("match_type"),
                                    scrims.load(self.scrim_store)),
                "callouts": mode, "playlist": _playlist(prefix, intel["intel"], intel["checks"], mode,
                                                        (rep or {}).get("match_type")),
                "score": _json(Path(prefix + "_meta.json")).get("total"),
                "rounds": [{"round": r.get("round"), "side": r.get("side"), "total": _num(r.get("total")),
                            "fights": _num(r.get("fights")),
                            "plans": [] if mode == "off" else [k for k in (r.get("plans") or "").split("|") if k],
                            "called": called.get(str(r.get("round"))),
                            "won": None if r.get("won") in (None, "") else r.get("won") == "1"}
                           for r in _csv(prefix + "_rounds.csv")],
                "plays": [{"play": p.get("play"), "round": p.get("round"), "side": p.get("side"),
                           "start_s": _num(p.get("fight_start_s") or p.get("start_s")), "clock": p.get("clock"),
                           "room": p.get("room"), "outcome": p.get("outcome"), "score": _num(p.get("score")),
                           "reasons": p.get("reasons")} for p in _csv(prefix + "_plays.csv")],
                "items": [{"round": r.get("round"), "video_s": _num(r.get("video_s")), "score": _num(r.get("score")),
                           "reasons": r.get("reasons")} for r in _csv(prefix + "_items.csv")],
                "video": bool(m["video"] and Path(m["video"]).exists()),
                "report": Path(prefix + "_report.html").exists(),
                "limited": False, "result": _result(rep), "replay": _replay_rounds(rep),
                "fixes": _json(Path(prefix + "_meta.json")).get("replay_fixes") or [],
                "stats": match_stats.detail(rep, self._player_names(), self._impact_ctx()), **intel}

    def match_file(self, match_id: int, kind: str) -> Path | None:
        """The match's report or video, only for matches in the history."""
        m = self._match(match_id)
        if m is None:
            return None
        if kind == "video":
            p = Path(m["video"]) if m["video"] else None
        else:
            p = Path(m["prefix"] + "_report.html")
        return p if p is not None and p.exists() else None

    def _match(self, match_id: int) -> dict | None:
        from .. import history
        if not self.db.exists():
            return None
        con = history.connect(self.db)
        try:
            return history.match(con, int(match_id))
        finally:
            con.close()

    # --- Match Replays (Siege's .rec files) ---------------------------------------------------
    def replay_folder(self) -> Path | None:
        from .. import replays
        f = self.settings.get("replay_folder")
        return Path(f) if f else replays.find_folder()

    def sync_replays(self) -> int:
        """Keep every finished match from Siege's replay folder in the app's own store (the game
        only keeps 12). Read-only on the game's side."""
        from .. import replays
        got = replays.import_all(self.replay_folder(), self._game_running(), self.replay_store, log=self._log)
        from .. import gep_match                     # matches from Siege's game events (the desktop shell)
        try:
            if self.gep_import:                     # (the Overwolf app builds them itself now: desktop/src/core)
                got += gep_match.import_logs(self.gep_logs, self.replay_store, log=self._log)
        except Exception as e:                      # noqa: BLE001 - a bad log mustn't stop the replays
            self._log(f"game events: {type(e).__name__}: {e}")
        if got:
            self._log(f"read {len(got)} match replay{'s' if len(got) != 1 else ''}")
        self._links(self._history_matches())          # names maps the lists don't know
        self.reanalyse()
        return len(got)

    def reanalyse(self) -> int:
        """Re-analyse each recorded match that's out of date: its replay has round intel it hasn't
        been corrected by yet (r6playbook.dissect.correct_events: the replay's kills and deaths fix the
        scan's), or it was scored with callouts and they're now off (or the other way). From the
        scan's frames, so it takes seconds; skips recordings being scanned. Returns how many."""
        with self._reanalysing:
            return self._reanalyse()

    def _reanalyse(self) -> int:
        rows = self._history_matches()
        linked, _ = self._links(rows)
        with self.lock:
            busy = {str(Path(j["video"]).resolve()) for j in self.scans if j["proc"].poll() is None}
            busy |= {str(Path(v).resolve()) for v in self.waiting_scans}
        done = 0
        wanted = self.settings.get("callouts") != "off"
        for m in rows:
            r = linked.get(m["id"])
            r = r if r and r.get("intel") else None
            prefix = m["prefix"]
            meta = _json(Path(prefix + "_meta.json"))
            # without voice recognition (the Overwolf build) callouts are "off" because nothing can
            # be heard, not by choice: a match keeps the callout points it was scored with
            calls = wanted if VOICE else meta.get("callouts_scored", True)
            if not Path(prefix + "_frames.csv").exists():
                continue
            from ..replays import ref
            if ((r is None or meta.get("replay") == ref(r)) and meta.get("callouts_scored", True) == calls
                    and meta.get("report_v") == REPORT_V):
                continue
            if m.get("video") and str(Path(m["video"]).resolve()) in busy:
                continue
            from ..callouts import available_maps
            cmd = cli_cmd("analyze", prefix, "--no-split")
            if r is not None:
                cmd += ["--replay", str(self.replay_store / f"{r['key']}.json")]
            if not calls:
                cmd += ["--no-callouts"]
            if meta.get("map") in available_maps():       # maps without a room list are detected again
                cmd += ["--map", meta["map"]]
            flags = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if sys.platform == "win32" else 0
            try:
                p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, timeout=600, creationflags=flags)
            except (OSError, subprocess.TimeoutExpired) as e:
                self._log(f"re-scoring {Path(prefix).name}: {e}")
                continue
            if p.returncode != 0:
                self._log(f"re-scoring {Path(prefix).name} failed (exit {p.returncode})")
                continue
            fixes = _json(Path(prefix + "_meta.json")).get("replay_fixes") or []
            from .. import history          # re-read it (older scans live outside scans_dir too)
            with self.lock:
                con = history.connect(self.db)
                try:
                    history.ingest(con, prefix)
                finally:
                    con.close()
            self._log(f"{Path(prefix).name}: re-scored" + (" (callouts off)" if not calls else "")
                      + ("" if r is None else f", {len(fixes)} correction{'s' if len(fixes) != 1 else ''} from the match report"))
            done += 1
        return done

    def watch_replays(self, every: float = 60.0) -> threading.Thread:
        def loop():
            while not self._replay_stop.is_set():
                try:
                    self.sync_replays()
                except Exception as e:              # noqa: BLE001 - try again next time
                    self._log(f"replays: {type(e).__name__}: {e}")
                self.snapshot()                     # new match, scan, call or edit: save the snapshot
                self._replay_stop.wait(every)
        t = threading.Thread(target=loop, name="r6playbook-replays", daemon=True)
        t.start()
        return t

    def stop_watching_replays(self) -> None:
        self._replay_stop.set()

    def _duration(self, video: str | None) -> float:
        if not video:
            return 0.0
        if video not in self._durations:
            try:
                import av
                with av.open(video) as c:
                    self._durations[video] = float(c.duration or 0) / 1e6
            except Exception:                       # noqa: BLE001
                self._durations[video] = 0.0
        return self._durations[video]

    def _links(self, rows: list[dict]) -> tuple[dict, list[dict]]:
        """({scanned match id: its replay}, replays with no recording). A replay belongs to the
        recording it started in (from 2 min before the recording, 10 min on the same map, to its
        end); a recording split
        into matches (_m1, _m2) takes the replay of the same map. Teaches the replay store map ids
        it doesn't know from the scan's map."""
        from .. import replays
        reps = replays.stored(self.replay_store)
        if not reps:
            return {}, []
        taken, linked = set(), {}
        for m in sorted(rows, key=lambda m: played_at(m)):
            dur = self._duration(m.get("video")) or 3600.0
            start = played_at(m)
            if ends_named(m):                   # Outplayed names a recording by when it ended
                start -= timedelta(seconds=dur)
            cands = []
            for r in reps:
                if r["key"] in taken:
                    continue
                dt = (datetime.fromisoformat(r["started"]) - start).total_seconds()
                same = bool(r.get("map")) and map_title(r["map"]) == map_title(m.get("map"))
                # a recording that started late (the match before it ran on) still has its replay:
                # on the same map, the replay may start up to 10 min before the recording
                if (-600 if same else -120) <= dt <= dur:
                    cands.append((not same, abs(dt), r))
            if cands:
                _, _, r = min(cands, key=lambda c: (c[0], c[1]))
                taken.add(r["key"])
                linked[m["id"]] = r
                if not r.get("map") and m.get("map") and r.get("map_id"):
                    replays.learn_map(r["map_id"], map_title(m["map"]), self.replay_store)
                    r["map"] = map_title(m["map"])
        return linked, [r for r in reps if r["key"] not in taken]

    def replay_detail(self, key: str, mode: str | None = None) -> dict | None:
        """A match known only from its replay: no recording, so limited data."""
        import re
        if not re.fullmatch(r"Match-[\w-]+", key or ""):
            return None
        f = self.replay_store / f"{key}.json"
        if not f.exists():
            return None
        from .. import replays
        r = next((x for x in replays.stored(self.replay_store) if x["key"] == key), None)
        if r is None:
            return None
        row = _replay_row(r)
        intel = _intel(r, None)
        called = self.round_plays(r)
        from .. import scrims
        return {**row, "unknown": _unknown(r), "map_link": stratbook(row["map"]), "plays": [], "items": [], "replay": _replay_rounds(r), **intel,
                "scrim": scrims.tag(r["key"], r.get("match_type"), scrims.load(self.scrim_store)),
                "playlist": _playlist(None, intel["intel"], [], mode or self.settings.get("callouts", "full")),
                "team": [{"name": p["name"], "me": p["me"], "operators": p["operators"]} for p in r.get("team", [])],
                "stats": match_stats.detail(r, self._player_names(), self._impact_ctx()),
                "rounds": [{"round": str(x["round"]), "side": x["side"], "total": None, "fights": None,
                            "called": called.get(str(x["round"]))} for x in r["rounds"]]}

    # --- Playbook --------------------------------------------------------------------------
    def _player_names(self) -> dict:
        """{profile_id: the name to show}: only yours, from the Profile (streamer mode renames you
        every match). Everyone else shows by their name in that match, as the game showed it, even
        when they're on your team roster (Overwolf's Siege rules: custom names are kept)."""
        from .. import profile, replays, team
        names = {}
        mine = profile.load(self.profile_path).get("name")
        me = team.me_of(replays.stored(self.replay_store))
        if me and mine:
            names[me["profile_id"]] = mine
        return names

    def match_history(self, scope: str = "ranked", queue: str | None = None, season: str | None = None) -> dict:
        """The History view of the Matches tab (r6playbook.match_stats), from the match reports only.
        scope: "ranked" leaves scrims out (the default), "scrims" only them, "all" everything."""
        from .. import replays, scrims
        every = replays.stored(self.replay_store)
        ctx = self._impact_ctx(every)
        keys = scrims.keys_on(every, scrims.load(self.scrim_store))
        scope = scope if scope in ("ranked", "scrims", "all") else "ranked"
        reps = [r for r in every if scope == "all" or (r["key"] in keys) == (scope == "scrims")]
        queues = sorted({r.get("match_type") for r in reps if r.get("match_type")})
        seasons = sorted({r.get("season") for r in every if r.get("season")}, reverse=True)
        if queue:
            reps = [r for r in reps if r.get("match_type") == queue]
        if season:
            reps = [r for r in reps if r.get("season") == season]
        names = self._player_names()
        from .. import team
        me = team.me_of(reps)
        pid = (me or {}).get("profile_id")
        h = match_stats.history(reps, names.get(pid), pid, names, ctx)
        h.update({"scope": scope, "scrims": len(keys), "total": len(every), "queue": queue, "season": season,
                  "queues": queues, "seasons": seasons})
        return h

    def scrims_view(self) -> dict:
        """The Scrims view: per opponent, with your Impact in each match."""
        from .. import replays, scrims
        reps = replays.stored(self.replay_store)
        ctx = self._impact_ctx(reps)
        from .. import impact
        mine = {k: impact.rate(l, ctx["base"])["rating"] for k, ls in ctx["lines"].items() for l in ls if l["me"]}
        return {"opponents": scrims.opponents(reps, scrims.load(self.scrim_store), mine),
                "ranked_default": "Matches that aren't Ranked start as scrims."}

    def name_queue(self, body: dict) -> dict:
        """Name a queue the app didn't know (Ranked Solo/Duo, Ranked Flex...): every match from it."""
        from .. import replays
        replays.learn_queue(str(body.get("key") or ""), str(body.get("name") or ""), self.replay_store)
        self._impact_cache = None
        return {"ok": True}

    def name_map(self, body: dict) -> dict:
        """Name a map id the app didn't know (a reworked map gets a new one)."""
        from .. import replays
        from ..callouts import MAP_NAMES
        name, mid = str(body.get("name") or ""), body.get("id")
        if name not in MAP_NAMES or not str(mid or "").isdigit():
            raise ValueError("pick a map from the list")
        replays.learn_map(int(mid), name, self.replay_store)
        self._impact_cache = None
        return {"ok": True}

    def scrim_set(self, body: dict) -> dict:
        from .. import scrims
        return scrims.set_tag(str(body.get("key") or ""), {k: body[k] for k in ("scrim", "opponent", "note") if k in body},
                              self.scrim_store)

    def _scrim_prefixes(self) -> set[str]:
        """Scanned matches (their history prefixes) that are scrims: Tips leave them out."""
        from .. import history, replays, scrims
        if not self.db.exists():
            return set()
        con = history.connect(self.db)
        try:
            rows = history.matches(con)
        finally:
            con.close()
        linked, _ = self._links(rows)
        store = scrims.load(self.scrim_store)
        return {m["prefix"] for m in rows
                if scrims.tag(linked[m["id"]]["key"] if m["id"] in linked else "scan:" + Path(m["prefix"]).name,
                              (linked.get(m["id"]) or {}).get("match_type"), store)["on"]}

    def _impact_ctx(self, reps: list[dict] | None = None) -> dict:
        """Impact lines of every stored match and their baseline (r6playbook.impact), worked
        out again only when a match report was added or changed."""
        from .. import replays
        files = sorted(self.replay_store.glob("Match-*.json")) if self.replay_store.exists() else []
        stamp = (len(files), max((f.stat().st_mtime for f in files), default=0))
        cached = getattr(self, "_impact_cache", None)
        if cached and cached[0] == stamp:
            return cached[1]
        ctx = match_stats.impact_context(reps if reps is not None else replays.stored(self.replay_store))
        self._impact_cache = (stamp, ctx)
        return ctx

    def _week_impact(self, start: str, end: str, prev: str | None, members: list[dict]) -> list[dict]:
        """The squad's impact ratings in one week and the week before, from your match reports."""
        from .. import impact, replays
        ctx = self._impact_ctx()
        reps = {r["key"]: r for r in replays.stored(self.replay_store)}
        names = self._player_names()
        out = []
        for m in members:
            pid = m.get("profile_id")
            week, before = [], []
            for key, ls in ctx["lines"].items():
                day = (reps.get(key, {}).get("started") or "")[:10]
                for l in ls:
                    if l["profile_id"] != pid:
                        continue
                    if start <= day <= end:
                        week.append(l)
                    elif prev and prev <= day < start:
                        before.append(l)
            if not week:
                continue
            out.append({"profile_id": pid, "name": names.get(pid) or m.get("name") or week[-1]["name"],
                        "matches": len(week), "impact": impact.rate(impact.combine(week), ctx["base"])["rating"],
                        "before": impact.rate(impact.combine(before), ctx["base"])["rating"] if before else None})
        return sorted(out, key=lambda x: -x["impact"])

    def _voice_calls(self, plays: list[dict], rows: list[dict] | None = None) -> dict:
        """{(replay key, round): call} heard on the mic of recorded matches (r6playbook.playbook)."""
        from .. import playbook
        rows = self._history_matches() if rows is None else rows
        linked, _ = self._links(rows)
        out = {}
        for m in rows:
            rep = linked.get(m["id"])
            said = _csv(m["prefix"] + "_said.csv") if rep else []
            if not said:
                continue
            sides = {r["round"]: r.get("side") for r in rep.get("rounds") or []}
            for rnd, c in playbook.voice_calls(said, plays, rep.get("map"), sides).items():
                out[(rep["key"], rnd)] = {**c, "match_id": m["id"]}
        return out

    def _team_ctx(self) -> dict:
        from .. import replays, teamplay
        from .. import profile
        return teamplay.context(self.team_folder(), replays.stored(self.replay_store),
                                profile.load(self.profile_path).get("name"))

    def _play_uses(self) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        """(plays, uses, replays, clicks). Plays: yours and the team's."""
        from .. import playbook, replays, teamplay
        ctx = self._team_ctx()
        team_plays = teamplay.plays(ctx["folder"], ctx["team"]) if ctx["on"] else []
        plays = playbook.load(self.play_store) + team_plays
        reps = replays.stored(self.replay_store)
        clicks = playbook.calls(self.play_calls)
        gone = {**playbook.removed_names(self.play_store),
                **(teamplay.names(ctx["folder"], ctx["team"]) if ctx["on"] else {})}
        uses = playbook.uses(plays, clicks, reps, self._voice_calls(plays), gone)
        from .. import scrims
        keys = scrims.keys_on(reps, scrims.load(self.scrim_store))
        self._scrim_uses = [u for u in uses if u.get("match") in keys]
        uses = [u for u in uses if u.get("match") not in keys]                 # records count ranked only
        return plays, uses, reps, clicks

    def _team_records(self, ctx: dict, team_ids: set, own_uses: list[dict]) -> dict:
        """{team play id: rounds it was called in}: your calls and the IGL's and backups' (from
        their snapshots), each round once."""
        from .. import team, teamplay
        rows, seen = {}, set()
        ed = teamplay.editors(ctx["team"])
        sources = [own_uses]
        for s in team.load_snapshots(ctx["folder"]):
            owner = team.me_of(s.get("replays") or [])
            if owner and owner["profile_id"] in ed and owner["profile_id"] != (ctx["me"] or {}).get("profile_id"):
                sources.append(((s.get("playbook") or {}).get("uses")) or [])
        for us in sources:
            for u in us:
                if u.get("play_id") not in team_ids:
                    continue
                k = (u.get("map"), (u.get("started") or "")[:15], u.get("round"))
                if k in seen:
                    continue
                seen.add(k)
                rows.setdefault(u["play_id"], []).append(u)
        return rows

    # team playbook (r6playbook.teamplay): the IGL and backups change it, everyone comments
    def _team_or_fail(self) -> dict:
        ctx = self._team_ctx()
        if not ctx["on"]:
            raise ValueError("set up the team folder and roster first (Team tab)")
        return ctx

    def team_play_share(self, play: dict) -> dict:
        from .. import teamplay
        ctx = self._team_or_fail()
        return teamplay.publish(ctx["folder"], ctx["team"], ctx["me"], play)

    def team_play_remove(self, play_id: str) -> bool:
        from .. import teamplay
        ctx = self._team_or_fail()
        return teamplay.unpublish(ctx["folder"], ctx["team"], ctx["me"], play_id)

    def team_play_comment(self, body: dict) -> dict:
        from .. import teamplay
        ctx = self._team_or_fail()
        return teamplay.comment(ctx["folder"], ctx["team"], ctx["me"], str(body.get("play_id") or ""),
                                body.get("text") or "", body.get("suggestion") or None)

    def team_play_decide(self, body: dict) -> dict:
        from .. import teamplay
        ctx = self._team_or_fail()
        return teamplay.decide(ctx["folder"], ctx["team"], ctx["me"], str(body.get("id") or ""), str(body.get("status") or ""))

    def play_favorite(self, body: dict) -> dict:
        """Star or unstar a play (the Favorites folder)."""
        from .. import playbook
        play_id = str(body.get("id") or "")
        known = {p["id"] for p in self._play_uses()[0]}
        if body.get("on") and play_id not in known:
            raise playbook.PlaybookError("no such play")
        fav = playbook.set_favorite(play_id, bool(body.get("on")), self.play_store)
        self._set(self.state, self.info)         # the tray's Call play menu follows the stars
        return {"favorites": fav}

    def play_favorites_order(self, ids: list) -> list[str]:
        """Reorder the starred plays (the numpad slots follow this order)."""
        from .. import playbook
        cur = playbook.favorites(self.play_store)
        want = [str(i) for i in ids if str(i) in cur]
        order = list(dict.fromkeys(want + cur))
        playbook.set_favorites(order, self.play_store)
        self._set(self.state, self.info)
        return order

    def team_play_comment_edit(self, body: dict) -> dict:
        from .. import teamplay
        ctx = self._team_or_fail()
        return teamplay.edit_comment(ctx["folder"], ctx["team"], ctx["me"], str(body.get("id") or ""), body.get("text") or "")

    def team_play_comment_delete(self, body: dict) -> bool:
        from .. import teamplay
        ctx = self._team_or_fail()
        return teamplay.delete_comment(ctx["folder"], ctx["team"], ctx["me"], str(body.get("id") or ""))

    def team_play_comment_mark(self, body: dict) -> dict:
        from .. import teamplay
        ctx = self._team_or_fail()
        return teamplay.mark(ctx["folder"], ctx["team"], ctx["me"], str(body.get("id") or ""), str(body.get("state") or ""))

    # --- team messages (r6playbook.messages) -------------------------------------------------
    def messages_view(self) -> dict:
        from .. import messages
        ctx = self._team_ctx()
        if not ctx["on"]:
            return {"on": False, "messages": [], "unread": 0, "members": []}
        return {"on": True, **messages.teamview(ctx["folder"], ctx["team"], ctx["me"], self.messages_read)}

    def message_send(self, body: dict) -> dict:
        from .. import messages
        ctx = self._team_or_fail()
        return messages.send(ctx["folder"], ctx["team"], ctx["me"], body)

    def message_edit(self, body: dict) -> dict:
        from .. import messages
        ctx = self._team_or_fail()
        return messages.edit(ctx["folder"], ctx["team"], ctx["me"], str(body.get("id") or ""), body.get("text") or "")

    def message_delete(self, body: dict) -> bool:
        from .. import messages
        ctx = self._team_or_fail()
        return messages.delete(ctx["folder"], ctx["team"], ctx["me"], str(body.get("id") or ""))

    def messages_mark_read(self, ids) -> int:
        from .. import messages
        messages.mark_read(self.messages_read, [str(i) for i in ids or []])
        return self.check_messages(notify=False)

    def check_messages(self, notify: bool = True) -> int:
        """Count unread messages and notify new ones: never while Siege is running (they're
        held, then summed up in one notification once it closes). Returns the unread count."""
        from .. import messages
        ctx = self._team_ctx()
        if not ctx["on"]:
            n, new = 0, []
        else:
            unread = messages.unread(messages.visible(ctx["folder"], ctx["team"], ctx["me"]),
                                     messages.read_ids(self.messages_read), ctx["me"])
            n = len(unread)
            new = [m for m in unread if m["id"] not in self._msg_notified]
            self._msg_notified |= {m["id"] for m in new}
        changed = n != self.unread_messages
        self.unread_messages = n
        if notify and new and self.settings.get("notify_messages", True):
            self._msg_held += new
        if self._msg_held and not self._game_running():
            held, self._msg_held = self._msg_held, []
            if self.notify_fn:
                try:
                    self.notify_fn(*message_note(held))
                except Exception as e:      # noqa: BLE001 - a notification is never worth an error
                    self._log(f"notification: {e}")
        if changed:
            for f in list(self.listeners):
                try:
                    f()
                except Exception:           # noqa: BLE001
                    pass
        return n

    def watch_messages(self, every: float = 30.0) -> threading.Thread:
        def loop():
            first = True
            while not self._msg_stop.is_set():
                try:
                    self.check_messages(notify=not first)   # what was already there at start: counted, not notified
                except Exception as e:              # noqa: BLE001 - try again next time
                    self._log(f"messages: {type(e).__name__}: {e}")
                first = False
                self._msg_stop.wait(every)
        t = threading.Thread(target=loop, name="r6playbook-messages", daemon=True)
        t.start()
        return t

    def stop_watching_messages(self) -> None:
        self._msg_stop.set()

    def team_play_thread(self, play_id: str) -> dict:
        from .. import teamplay
        ctx = self._team_ctx()
        if not ctx["on"]:
            return {"comments": [], "play": None}
        play = next((p for p in teamplay.plays(ctx["folder"], ctx["team"]) if p["id"] == play_id), None)
        return {"play": play, "comments": teamplay.thread(ctx["folder"], ctx["team"], play_id),
                "editor": ctx["editor"], "me": (ctx["me"] or {}).get("name"), "me_pid": (ctx["me"] or {}).get("profile_id")}

    def playbook(self, map_name: str | None = None, side: str | None = None, site: str | None = None) -> dict:
        """The Playbook tab: the plays that fit a map and side with their record, the calls to
        make, the map's sites, and your recent calls."""
        from .. import playbook
        from ..callouts import MAP_NAMES
        plays, uses, reps, clicks = self._play_uses()
        ranked = [map_title(k) for k in json.loads(playbook.TERMS.read_text(encoding="utf-8")).get("sites", {})]
        last = max(reps, key=lambda r: r.get("started") or "", default=None)
        map_name = map_name if map_name in MAP_NAMES else ((last or {}).get("map") or (ranked[0] if ranked else None))
        side = side if side in ("attack", "defense") else "attack"
        site = site or None
        b = playbook.board(plays, uses, reps, map_name, side, site)
        names = {p["id"]: p["name"] for p in plays}
        from .. import teamplay
        ctx = self._team_ctx()
        if ctx["on"]:
            talk = teamplay.counts(ctx["folder"], ctx["team"])
            team_ids = {p["id"] for p in plays if p.get("origin") == "team"}
            recs = self._team_records(ctx, team_ids, uses)
            for p in b["plays"]:
                if p.get("origin") == "team":
                    p["talk"] = talk.get(p["id"], {"comments": 0, "pending": 0})
                    rows = [u for u in recs.get(p["id"], []) if u.get("map") == map_name and u.get("side") == side]
                    p["team_rec"] = playbook.record(rows, b["base"]["rate"])
        team_info = {"on": ctx["on"], "editor": ctx["editor"], "pending": sum(
            c.get("status") == "pending" for c in teamplay.thread(ctx["folder"], ctx["team"])) if ctx["on"] else 0}
        recent = [{"t": u.get("t"), "when": u.get("started"), "play": u["play"], "play_id": u["play_id"],
                   "source": u["source"], "call_id": u.get("call_id"), "map": u["map"], "round": u["round"],
                   "side": u["side"], "site": u["site"], "won": u["won"], "score": u["score"], "match": u["match"]}
                  for u in uses]
        recent += [{"t": c["t"], "when": None, "play": names.get(c["play_id"], "(deleted play)"), "play_id": c["play_id"],
                    "source": c.get("source", "click"), "call_id": c["id"], "map": c.get("map"), "round": None, "side": c.get("side"),
                    "site": c.get("site"), "won": None, "score": None, "match": None, "pending": True}
                   for c in playbook.pending(clicks, reps)]

        def at(r):
            if r["t"]:
                return r["t"]
            return datetime.fromisoformat(r["when"]).timestamp() if r["when"] else 0
        recent.sort(key=at, reverse=True)
        fav = set(playbook.favorites(self.play_store))
        for p in b["plays"]:
            p["folder"], p["fav"] = playbook.folder(p), p["id"] in fav
        return {**b, "team": team_info, "maps": ranked + [m for m in MAP_NAMES if m not in ranked],
                "map_link": stratbook(b.get("map")),
                "sites": playbook.sites(map_name, reps) if map_name else [], "kinds": list(playbook.KINDS),
                "recent": recent[:20], "uses": len(uses),
                "scrim_records": self._scrim_records(),
                "boards": self.board_list(map_name, [p["id"] for p in b["plays"]]),
                "all": [{k: p.get(k) for k in ("id", "name", "side", "map", "site", "kind", "summary", "steps",
                                               "aliases", "origin", "hidden", "by", "updated", "operators", "source")} for p in plays]}

    def play_call(self, body: dict, source: str = "click") -> dict:
        """A call from the Playbook, the phone, a numpad key ("hotkey") or the tray."""
        from .. import playbook
        from .. import teamplay
        ctx = self._team_ctx()
        extra = teamplay.plays(ctx["folder"], ctx["team"]) if ctx["on"] else []
        return playbook.call(str(body.get("play_id") or ""), body.get("map") or "", body.get("side") or "",
                             body.get("site") or "", path=self.play_calls, store=self.play_store, extra=extra,
                             source=source)

    # --- the play caller: numpad keys, the tray's Call play menu, the caller window --------------
    CALLER_SLOTS = 9
    UNDO_S = 180                            # Numpad 0 takes back a call this recent

    def caller_slots(self) -> dict:
        """{"attack": [...], "defense": [...]}: your starred plays (Favorites, in the order you
        starred them) that fit each side, up to 9: slot n is Numpad n."""
        from .. import playbook, teamplay
        ctx = self._team_ctx()
        plays = playbook.load(self.play_store) + (teamplay.plays(ctx["folder"], ctx["team"]) if ctx["on"] else [])
        by_id = {p["id"]: p for p in plays if not p.get("hidden")}
        favs = [by_id[i] for i in playbook.favorites(self.play_store) if i in by_id]
        out = {}
        for side in ("attack", "defense"):
            fit = [p for p in favs if p.get("side") in ("any", None, side)][:self.CALLER_SLOTS]
            out[side] = [{"n": i + 1, "id": p["id"], "name": p["name"], "kind": p.get("kind"), "map": p.get("map"),
                          "site": p.get("site")} for i, p in enumerate(fit)]
        return out

    def hotkey_bindings(self) -> dict:
        from .hotkeys import clean
        return clean(self.settings.get("hotkeys"))

    def hotkeys_view(self) -> dict:
        from .hotkeys import ACTIONS, NUMPAD
        st = self.hotkeys.status() if self.hotkeys else {}
        b = self.hotkey_bindings()
        return {"actions": [{"name": k, "label": lab, "combo": b.get(k, ""), "default": d,
                             "status": st.get(k) if b.get(k) else "off"} for k, (lab, d) in ACTIONS.items()],
                "numpad": self.settings.get("numpad_calls") or "game", "numpad_keys": NUMPAD,
                "numpad_held": st.get("numpad") == "held", "sound": bool(self.settings.get("call_sound")),
                "volume": int(self.settings.get("sound_volume", 35)),
                "running": self.hotkeys is not None, "slots": self.caller_slots()}

    def numpad_wanted(self) -> bool:
        mode = self.settings.get("numpad_calls") or "game"
        return mode == "always" or (mode == "game" and self._game_running())

    def caller_view(self) -> dict:
        last = getattr(self, "_last_call", None)
        if last and time.time() - last["t"] > self.UNDO_S:
            last = None
        hk = getattr(self, "hotkeys", None)
        return {"side": self.settings.get("caller_side") or "attack", "slots": self.caller_slots(), "last": last,
                "numpad": self.settings.get("numpad_calls") or "game", "sound": bool(self.settings.get("call_sound")),
                "game": self._game_running(), "keys": hk.status() if hk else {}}

    def caller_call(self, n: int | None = None, play_id: str | None = None, source: str = "hotkey") -> dict:
        """Call a play by its slot (Numpad n, for the caller's side) or by id."""
        side = self.settings.get("caller_side") or "attack"
        if play_id is None:
            slots = self.caller_slots()[side]
            if not n or n > len(slots):
                raise ValueError(f"no play in slot {n} for {side}: star plays in the Playbook to fill the slots")
            play = slots[n - 1]
        else:
            play = next((p for sd in self.caller_slots().values() for p in sd if p["id"] == play_id), None) \
                or {"id": play_id, "name": play_id}
        with self._call_lock:
            c = self.play_call({"play_id": play["id"], "side": side, "map": play.get("map") or "",
                                "site": play.get("site") or ""}, source=source)
            self._last_call = {"id": c["id"], "play": play["name"], "play_id": play["id"], "t": c["t"], "side": side,
                               "source": source}
        self._log(f"play called ({source}): {play['name']}")
        self._set(self.state, self.info)
        return self._last_call

    def caller_undo(self) -> dict | None:
        """Take back the last call, if it's recent (a key pressed by mistake)."""
        with self._call_lock:
            last = getattr(self, "_last_call", None)
            if not last or time.time() - last["t"] > self.UNDO_S:
                return None
            self.play_uncall(last["id"])
            self._last_call = None
        self._log(f"call taken back: {last['play']}")
        self._set(self.state, self.info)
        return last

    def caller_side(self, side: str | None = None) -> str:
        """Set the caller's side; None switches it."""
        cur = self.settings.get("caller_side") or "attack"
        new = side if side in ("attack", "defense") else ("defense" if cur == "attack" else "attack")
        self.save_settings({"caller_side": new})
        self._set(self.state, self.info)
        return new

    def play_uncall(self, call_id: str) -> bool:
        from .. import playbook
        return playbook.uncall(call_id, self.play_calls)

    def play_save(self, play: dict) -> dict:
        from .. import playbook
        return playbook.save(play, self.play_store)

    def play_remove(self, play_id: str) -> bool:
        from .. import playbook
        return playbook.remove(play_id, self.play_store)

    def round_plays(self, rep: dict | None, rows: list[dict] | None = None) -> dict:
        """{round: {"play", "source"}}: the play called in each round of a match."""
        if not rep:
            return {}
        from .. import playbook
        plays = playbook.load(self.play_store)
        voice = self._voice_calls(plays, rows) if rows else {}
        got = playbook.uses(plays, playbook.calls(self.play_calls), [rep], voice,
                            playbook.removed_names(self.play_store))
        return {str(u["round"]): {"play": u["play"], "source": u["source"]} for u in got}

    # --- Profile ---------------------------------------------------------------------------
    def profile(self) -> dict:
        """The Profile tab: what you picked, the roles to pick from, and the roles your operators
        point to (from the match replays)."""
        from .. import profile, replays
        saved = profile.load(self.profile_path)
        found = profile.detect(replays.stored(self.replay_store))
        eff = profile.effective(saved, found)
        return {"saved": saved, "effective": eff, "detected": found, "team_roles": profile.TEAM_ROLES,
                "roles": {s: profile.roles(s) for s in profile.SIDES}, "min_rounds": profile.MIN_ROUNDS,
                "names": {s: profile.role_name(s, eff[s]) for s in profile.SIDES}}

    def profile_save(self, body: dict) -> dict:
        from .. import profile
        profile.save(body, self.profile_path)
        return self.profile()

    def _fight_roles(self) -> dict:
        """{(match prefix, round): (side, operator, its roles)} from the replays of scanned matches."""
        from .. import profile
        rows = self._history_matches()
        linked, _ = self._links(rows)
        t = profile.table()
        out = {}
        for m in rows:
            rep = linked.get(m["id"])
            for x in (rep or {}).get("rounds") or []:
                if x.get("my_operator"):
                    out[(m["prefix"], str(x["round"]))] = (x.get("side"), x["my_operator"],
                                                           profile.op_roles(x["my_operator"], x.get("side"), t))
        return out

    def call_tips(self, top: int = 3) -> list[dict]:
        """For an IGL: plays with enough rounds behind them that do clearly better or worse than
        your usual score on that map and side (r6playbook.playbook)."""
        from .. import playbook
        plays, uses, reps, _ = self._play_uses()
        names = {p["id"]: p["name"] for p in plays}
        groups: dict = {}
        for u in uses:
            groups.setdefault((u["map"], u["side"], u["play_id"]), []).append(u)
        out = []
        for (map_name, side, pid), rows in groups.items():
            base = playbook.baseline(reps, map_name, side)
            rec = playbook.record(rows, base["rate"])
            if rec["verdict"] not in ("recommended", "avoid"):
                continue
            good = rec["verdict"] == "recommended"
            name = names.get(pid) or rows[0]["play"]
            out.append({"verdict": rec["verdict"], "map": map_name, "side": side, "play_id": pid,
                        "title": f"{'Call' if good else 'Rethink'} {name} on {map_name} {side}",
                        "evidence": f"Called in {rec['n']} rounds: won {rec['won']}, {rec['rate']:.2f} a round "
                                    f"against your usual {base['rate']:.2f} ({base['where']}). "
                                    f"{round(100 * (rec['sure'] if good else 1 - rec['sure']))}% sure.",
                        "advice": ("It works for this team: make it a regular call here." if good else
                                   "It goes worse than your usual rounds here: change how you run it or call another play."),
                        "gap": abs(rec["shrunk"] - base["rate"]) * rec["n"]})
        return sorted(out, key=lambda x: -x["gap"])[:top]

    # --- strat boards (r6playbook.boards) --------------------------------------------------------
    def _board_dirs(self, play_id: str) -> dict:
        """Where a play's boards are read from and written to: yours locally; a team play's in the
        IGL's and backups' team folders (only they write)."""
        from .. import boards, teamplay
        if not str(play_id).startswith("t-"):
            return {"team": False, "read": [self.board_dir], "write": self.board_dir}
        ctx = self._team_ctx()
        if not ctx["on"]:
            raise boards.BoardError("a team play's board needs the team folder (Settings, Team)")
        ed = teamplay.editors(ctx["team"])
        dirs = []
        for f in sorted(Path(ctx["folder"]).glob(f"*/{teamplay.PLAYS}")):
            try:
                if json.loads(f.read_text(encoding="utf-8")).get("by_pid") in ed:
                    dirs.append(f.parent / "boards")
            except (OSError, ValueError):
                continue
        can = bool(ctx["me"] and ctx["me"].get("profile_id") in ed)
        mine = teamplay.my_dir(ctx["folder"], ctx["me"]) / "boards" if can else None
        if mine and mine not in dirs:
            dirs.append(mine)
        return {"team": True, "read": dirs, "write": mine, "me": (ctx["me"] or {}).get("name")}

    def board_get(self, play_id: str, map_name: str | None) -> dict:
        from .. import boards
        w = self._board_dirs(play_id)
        if w["team"]:
            b, src = boards.team_board(None, w["read"], play_id, map_name)
        else:
            b, src = boards.load(w["write"], play_id, map_name), w["write"]
        from .. import playbook, teamplay
        ctx = self._team_ctx()
        plays = {p["id"]: p for p in playbook.load(self.play_store)
                 + (teamplay.plays(ctx["folder"], ctx["team"]) if ctx["on"] else [])}
        p = plays.get(play_id) or {}
        bps = boards.blueprints(self.blueprint_dir, map_name)
        if b is None and w["write"] is not None:
            b0 = boards.from_blueprints(play_id, map_name, bps)
        else:
            b0 = boards.empty(play_id, map_name)
        return {"board": b or b0, "new": b is None, "editable": w["write"] is not None, "blueprints": bps,
                "team": w["team"], "play": {"id": play_id, "name": p.get("name") or play_id, "side": p.get("side"),
                                             "operators": p.get("operators") or [], "site": p.get("site")}}

    def _board_src(self, play_id: str, map_name: str | None):
        from .. import boards
        w = self._board_dirs(play_id)
        if w["team"]:
            return boards.team_board(None, w["read"], play_id, map_name)[1], w
        return w["write"], w

    def board_save(self, body: dict) -> dict:
        from .. import boards
        play_id, map_name = str(body.get("play") or ""), body.get("map") or None
        if not play_id:
            raise boards.BoardError("no play")
        src, w = self._board_src(play_id, map_name)
        if w["write"] is None:
            raise PermissionError("only the IGL or a backup IGL changes a team play's board")
        b = boards.clean(body.get("board") or {}, play_id, map_name)
        return boards.save(w["write"], b, by=w.get("me"), images_from=[src, self.blueprint_dir])

    def board_image(self, body: dict) -> dict:
        from .. import boards
        play_id, map_name = str(body.get("play") or ""), body.get("map") or None
        w = self._board_dirs(play_id)
        if w["write"] is None:
            raise PermissionError("only the IGL or a backup IGL changes a team play's board")
        return boards.save_image(w["write"], play_id, map_name, str(body.get("floor") or ""), str(body.get("data") or ""))

    def board_image_file(self, play_id: str, map_name: str | None, name: str):
        from .. import boards
        try:
            w = self._board_dirs(play_id)
        except boards.BoardError:
            return None
        for d in ([w["write"]] if w["write"] else []) + list(w["read"]) + ([self.blueprint_dir] if w["write"] else []):
            f = boards.image_file(d, name)
            if f:
                return f
        return None

    # --- blueprints: your own map pictures for the boards, imported in bulk ----------------------
    def blueprints_view(self) -> dict:
        from .. import boards
        lib = boards.bp_load(self.blueprint_dir)
        return {"maps": boards.map_names(),
                "library": [{"map": m, "floors": boards.blueprints(self.blueprint_dir, m)} for m in sorted(lib)]}

    def blueprints_match(self, names: list) -> list[dict]:
        from .. import boards
        lib = boards.bp_load(self.blueprint_dir)
        out = boards.match_names([str(n) for n in (names or [])[:500]])
        for m in out:
            m["exists"] = bool(m["map"] and m["floor"] and m["floor"] in (lib.get(m["map"]) or {}))
        return out

    def blueprint_add(self, body: dict) -> dict:
        from .. import boards
        return boards.bp_add(self.blueprint_dir, str(body.get("map") or ""), str(body.get("floor") or ""),
                             str(body.get("data") or ""))

    def blueprint_remove(self, body: dict) -> dict:
        from .. import boards
        boards.bp_remove(self.blueprint_dir, str(body.get("map") or ""), body.get("floor") or None)
        return self.blueprints_view()

    def blueprint_file(self, name: str):
        from .. import boards
        return boards.image_file(self.blueprint_dir, name)

    def board_list(self, map_name: str | None, play_ids: list[str]) -> dict:
        """{play id: True} for the plays with a board on this map (the Playbook shows a button)."""
        from .. import boards
        out = {}
        for pid in play_ids:
            try:
                w = self._board_dirs(pid)
            except boards.BoardError:
                continue
            if boards.has_board(w["read"] or [w["write"]], pid, map_name):
                out[pid] = True
        return out

    def _scrim_records(self) -> dict:
        """{play id: {"won", "called"}}: how each play went in scrims (kept out of its record)."""
        out: dict = {}
        for u in getattr(self, "_scrim_uses", []):
            r = out.setdefault(u["play_id"], {"won": 0, "called": 0})
            r["called"] += 1
            r["won"] += bool(u.get("won"))
        return out

    def tips(self) -> dict:
        """The Tips tab and Home's tip, for your profile."""
        from .. import profile, replays
        saved = profile.load(self.profile_path)
        eff = profile.effective(saved, profile.detect(replays.stored(self.replay_store)))
        skip = self._scrim_prefixes()
        out = tips_summary(self.db, ops=self._fight_roles(), profile=eff, skip=skip)
        out["scrims_left_out"] = len(skip)
        out["profile"] = {"team": eff["team"], "team_name": profile.TEAM_ROLES[eff["team"]],
                          **{s: profile.role_name(s, eff[s]) for s in profile.SIDES},
                          "auto": {s: saved[s] == "auto" for s in profile.SIDES}}
        out["calls"] = self.call_tips() if eff["team"] == "igl" else []
        return out

    # --- Team ------------------------------------------------------------------------------
    def update_info(self) -> dict:
        """A newer, signed release in the team folder's Releases (r6playbook.updates), how far
        the app has got with it, and why it can't install right now (if it can't)."""
        from .. import updates
        info = updates.check(self.team_folder())
        info.pop("latest", None)
        st = dict(self.update_state)
        if info["available"] and st.get("version") != info["available"]:
            st = {"state": "none"}
        return {**info, "update": st, "blocked": self.update_blocked(),
                "last": updates.outcome(self.updates_dir)}

    # --- the graphics card check (r6playbook.gpu) ---------------------------------------------
    def gpu_status(self) -> dict:
        from .. import gpu
        c = gpu.load(self.gpu_path)
        checking = self._gpu_proc is not None and self._gpu_proc.poll() is None
        return {"check": c, "rows": gpu.summary(c), "checking": checking, "stale": gpu.stale(c)}

    def gpu_recheck(self, starter=None) -> bool:
        """Run the check again in its own process (never while Siege runs: it loads the model on
        the graphics card)."""
        from .. import gpu
        if self._gpu_proc is not None and self._gpu_proc.poll() is None:
            return False
        if self._game_running():
            raise ValueError("close Siege first: the check loads the HUD model on the graphics card")
        self._gpu_proc = (starter or gpu.start_check)(self.gpu_path)
        return True

    def update_seen(self) -> bool:
        """The "Updated to x" (or "didn't finish") banner was closed."""
        from .. import updates
        updates.dismiss(self.updates_dir)
        return True

    def update_blocked(self) -> str | None:
        if self._game_running():
            return "close Siege first"
        if self.state in ("recording", "finishing"):
            return "a recording is being saved: stop recording first" if self.state == "recording" else "a recording is being saved"
        return None

    def prepare_update(self) -> dict:
        """Copy a newer signed installer out of Drive and check it (never while Siege runs: it
        pauses and starts over next time). Notifies once when it's ready."""
        from .. import updates
        if not self._upd_lock.acquire(blocking=False):
            return self.update_state
        try:
            info = updates.check(self.team_folder())
            if info.get("error"):
                self.update_state = {"state": "error", "error": info["error"]}
                return self.update_state
            latest = info.get("latest")
            if not latest:
                return self.update_state
            v = latest["version"]
            if not updates.is_prepared(latest, self.updates_dir):
                if self._game_running():
                    return self.update_state
                self.update_state = {"state": "downloading", "version": v, "done": 0, "total": latest.get("size")}

                def progress(done, total):
                    self.update_state = {"state": "downloading", "version": v, "done": done, "total": total}
                try:
                    updates.prepare(Path(info["installer"]), latest, self.updates_dir, progress=progress,
                                    should_stop=lambda: self._game_running() or self._upd_stop.is_set(), pause=0.01)
                except updates.UpdateError as e:
                    self.update_state = {"state": "none"} if str(e) == "paused" else {"state": "error", "version": v, "error": str(e)}
                    return self.update_state
                except OSError as e:
                    self.update_state = {"state": "error", "version": v, "error": f"couldn't copy the update: {e}"}
                    return self.update_state
            self.update_state = {"state": "ready", "version": v, "notes": info.get("notes") or ""}
            if self._upd_notified != v and self.notify_fn and not self._game_running():
                self._upd_notified = v
                try:
                    self.notify_fn(f"R6 Playbook {v} is ready", "Open the app and press Install now. Your matches and settings stay.")
                except Exception:           # noqa: BLE001
                    pass
            return self.update_state
        finally:
            self._upd_lock.release()

    def install_update(self) -> dict:
        """Hand over to the checked installer and quit (the installer restarts the app)."""
        from .. import updates
        why = self.update_blocked()
        if why:
            raise ValueError(f"not now: {why}")
        info = updates.check(self.team_folder())
        latest = info.get("latest")
        if not latest or not updates.is_prepared(latest, self.updates_dir):
            raise ValueError("the update isn't downloaded yet")
        if self.quit_fn is None:
            raise ValueError("the app can't hand over to the installer from here: run it from the Releases folder")
        updates.install(updates.prepared_path(latest, self.updates_dir), latest, self.updates_dir,
                        current=info.get("current"))
        self.update_state = {"state": "installing", "version": latest["version"]}
        self._log(f"installing {latest['version']}: the app restarts when it's done")
        threading.Timer(1.0, self.quit_fn).start()        # let the page get its answer first
        return self.update_state

    def watch_updates(self, every: float = 1800.0, first: float = 20.0) -> threading.Thread:
        def loop():
            self._upd_stop.wait(first)
            while not self._upd_stop.is_set():
                try:
                    self.prepare_update()
                except Exception as e:              # noqa: BLE001 - try again next time
                    self._log(f"update: {type(e).__name__}: {e}")
                wait = 300.0 if self.update_state.get("state") in ("none", "error") and self._game_running() else every
                self._upd_stop.wait(wait)
        t = threading.Thread(target=loop, name="r6playbook-updates", daemon=True)
        t.start()
        return t

    def stop_watching_updates(self) -> None:
        self._upd_stop.set()

    def team_folder(self) -> Path | None:
        """The shared team folder: where snapshots go (Google Drive)."""
        f = self.settings.get("snapshot_folder")
        return Path(f) if f else None

    def team_view(self, refresh: bool = True) -> dict:
        """The Team tab (r6playbook.team): your snapshot is brought up to date first (refresh)."""
        from .. import replays, team
        from .. import teamplay
        if refresh:
            self.snapshot()
        from .. import profile
        v = team.view(self.team_folder(), replays.stored(self.replay_store), profile.load(self.profile_path).get("name"))
        ctx = self._team_ctx()
        if ctx["on"]:
            pn = teamplay.names(ctx["folder"], ctx["team"])
            talk = teamplay.thread(ctx["folder"], ctx["team"])
            v["talk"] = {"pending": sum(c.get("status") == "pending" for c in talk), "editor": ctx["editor"],
                         "plays": len(teamplay.plays(ctx["folder"], ctx["team"])),
                         "recent": [{**c, "play": pn.get(c["play_id"], "?")} for c in talk[-6:][::-1]]}
        return v

    # --- the Team tab's review tools (r6playbook.teamroom) -----------------------------------
    def _gather(self) -> dict:
        from .. import profile, replays, team
        return team.gather(self.team_folder(), replays.stored(self.replay_store),
                           profile.load(self.profile_path).get("name"))

    def team_week(self, start: str | None = None) -> dict:
        """The weekly squad report (a week from Monday `start`, default this week)."""
        from datetime import date as _date

        from .. import teamroom
        ctx = self._team_ctx()
        g = self._gather()
        try:
            day = _date.fromisoformat(start) if start else None
        except ValueError:
            day = None
        uses = self._play_uses()[1]
        w = teamroom.weekly(g, day, focus=teamroom.focus(ctx["folder"], ctx["team"]) if ctx["on"] else [],
                            film=teamroom.film(ctx["folder"], ctx["team"]) if ctx["on"] else None, calls=uses)
        if day is None and not w["week"]["matches"] and w["weeks"]:        # nothing yet this week: the last one played
            w = teamroom.weekly(g, _date.fromisoformat(w["weeks"][0]),
                                focus=teamroom.focus(ctx["folder"], ctx["team"]) if ctx["on"] else [],
                                film=teamroom.film(ctx["folder"], ctx["team"]) if ctx["on"] else None, calls=uses)
        w["can_send"] = bool(ctx["on"] and ctx["editor"])
        w["team_name"] = (ctx["team"] or {}).get("name")
        members = ((ctx["team"] or {}).get("members") or []) if ctx["on"] else []
        try:
            w["impact"] = self._week_impact(w["start"], w["end"], w.get("prev"), members)
        except Exception as e:                  # noqa: BLE001  (the report still shows without it)
            self._log(f"impact rating for the week: {e}")
            w["impact"] = []
        return w

    def team_week_send(self, start: str | None = None) -> dict:
        from .. import messages, teamroom
        ctx = self._team_or_fail()
        if not ctx["editor"]:
            raise PermissionError("only the IGL or a backup IGL sends the weekly report")
        w = self.team_week(start)
        return messages.send(ctx["folder"], ctx["team"], ctx["me"],
                             {"kind": "text", "text": teamroom.report_text(w, w.get("team_name"))})

    def _recording_span(self, video: str) -> tuple[float, float] | None:
        """(start, end) in epoch seconds of a recording: it ended when the file was last written,
        and started its length before that."""
        try:
            end = Path(video).stat().st_mtime
        except OSError:
            return None
        d = self._duration(video)
        return (end - d, end) if d > 0 else None

    def film_moment(self, match_id: int, t: float) -> dict:
        """What the film room needs to know about a moment of one of your recorded matches:
        when it happened (clock time), the game's match id, the map and the round."""
        m = self._match(match_id)
        if m is None or not m.get("video"):
            raise ValueError("that match has no recording")
        span = self._recording_span(m["video"])
        if span is None:
            raise ValueError("the recording isn't there")
        rows = [(float(r["video_s"]), r.get("round")) for r in _csv(m["prefix"] + "_items.csv") if r.get("video_s")]
        rows += [(float(p.get("fight_start_s") or p.get("start_s")), p.get("round")) for p in _csv(m["prefix"] + "_plays.csv")
                 if p.get("fight_start_s") or p.get("start_s")]
        before = [rd for s, rd in sorted(rows) if s <= t + 1]
        rnd = int(before[-1]) if before and str(before[-1]).isdigit() else None
        side = next((r.get("side") for r in _csv(m["prefix"] + "_rounds.csv") if str(r.get("round")) == str(rnd)), None)
        rep = self._links([m])[0].get(m["id"]) or {}
        return {"at": round(span[0] + float(t), 1), "match_id": rep.get("id") or "", "map": map_title(m["map"]),
                "round": rnd, "side": side if side in ("attack", "defense") else None}

    def _find_moment(self, at: float) -> dict | None:
        """Your recorded match that has clock time `at` in it: {"match", "t"} for the player."""
        for m in self._history_matches():
            if m.get("video") and Path(m["video"]).exists():
                span = self._recording_span(m["video"])
                if span and span[0] - 5 <= at <= span[1] + 5:
                    return {"match": m["id"], "t": round(max(0.0, at - span[0]), 1)}
        return None

    def team_film(self) -> dict:
        from .. import teamroom
        ctx = self._team_ctx()
        if not ctx["on"]:
            return {"on": False, "clips": []}
        clips = teamroom.film(ctx["folder"], ctx["team"])
        for c in clips:
            c["watch"] = self._find_moment(float(c.get("at") or 0))
            c["mine"] = bool(ctx["me"] and c.get("by_pid") == ctx["me"]["profile_id"])
        return {"on": True, "clips": clips, "editor": ctx["editor"],
                "me": (ctx["me"] or {}).get("profile_id")}

    def film_action(self, action: str, body: dict):
        from .. import teamroom
        ctx = self._team_or_fail()
        f, t, me = ctx["folder"], ctx["team"], ctx["me"]
        if action == "add":
            if body.get("match") is not None and body.get("t") is not None:
                body = {**self.film_moment(int(body["match"]), float(body["t"])), **{k: body.get(k) for k in ("title", "note")}}
            return teamroom.add_clip(f, t, me, body)
        if action == "edit":
            return teamroom.edit_clip(f, t, me, str(body.get("id") or ""), body)
        if action == "delete":
            return {"removed": teamroom.delete_clip(f, t, me, str(body.get("id") or ""))}
        if action == "mark":
            return teamroom.mark_clip(f, t, me, str(body.get("id") or ""), str(body.get("state") or ""))
        if action == "comment":
            return teamroom.comment_clip(f, t, me, str(body.get("id") or ""), body.get("text"))
        if action == "uncomment":
            return {"removed": teamroom.delete_comment(f, t, me, str(body.get("id") or ""))}
        raise ValueError("unknown action")

    def team_focus(self) -> dict:
        from .. import teamroom
        ctx = self._team_ctx()
        if not ctx["on"]:
            return {"on": False, "focus": [], "metrics": {}}
        g = self._gather()
        items = [{**f, **teamroom.progress(f, g["rounds"], g["names"])} for f in teamroom.focus(ctx["folder"], ctx["team"])]
        return {"on": True, "focus": items, "editor": ctx["editor"],
                "metrics": {k: {"what": v[0], "counts": v[1]} for k, v in teamroom.FOCUS_METRICS.items()}}

    def focus_action(self, action: str, body: dict):
        from .. import teamroom
        ctx = self._team_or_fail()
        if action == "set":
            return teamroom.set_focus(ctx["folder"], ctx["team"], ctx["me"], body)
        if action == "remove":
            return {"removed": teamroom.remove_focus(ctx["folder"], ctx["team"], ctx["me"], str(body.get("id") or ""))}
        raise ValueError("unknown action")

    def team_save(self, body: dict) -> dict:
        """The roster (IGL and backups only, or anyone while there's none)."""
        from .. import replays, team
        folder = self.team_folder()
        if folder is None:
            raise ValueError("choose the team folder first")
        me = team.me_of(replays.stored(self.replay_store))
        return team.save_team(folder, body, (me or {}).get("profile_id"))

    # --- play inbox (r6playbook.inbox): guides -> draft plays with the Claude API -----------------
    def inbox(self) -> dict:
        from .. import inbox
        ctx = self._team_ctx()
        its = inbox.items(self.inbox_store)
        return {"items": its, "key": bool(inbox.api_key()), "model": inbox.MODEL,
                "new": sum(d.get("state") == "new" for it in its for d in it.get("drafts") or []),
                "team": {"on": ctx["on"], "editor": ctx["editor"]},
                "spent": round(sum((it.get("usage") or {}).get("cost") or 0 for it in its), 4)}

    def inbox_import(self, body: dict) -> dict:
        """Start reading a guide (a link or pasted text) in the background."""
        from .. import inbox
        from ..callouts import MAP_NAMES
        url = str(body.get("url") or "").strip() or None
        text = str(body.get("text") or "")
        if not url and not text.strip():
            raise inbox.InboxError("give a link or paste the guide's text")
        if not inbox.api_key():
            raise inbox.InboxError("set ANTHROPIC_API_KEY first (platform.claude.com, API keys)")
        if inbox.youtube_id(url) and not text.strip():
            raise inbox.InboxError(inbox.YT_HOW)
        map_hint = body.get("map") if body.get("map") in MAP_NAMES else None
        item = inbox.start(self.inbox_store, str(body.get("title") or ""), url)
        threading.Thread(target=inbox.run, args=(self.inbox_store, item["id"], text or None, url, map_hint),
                         name="r6playbook-inbox", daemon=True).start()
        return item

    def inbox_add(self, body: dict) -> dict:
        """A draft into your plays ("mine") or the team playbook ("team"), as edited."""
        from .. import inbox, teamplay
        item_id, index, to = str(body.get("item_id") or ""), int(body.get("index", -1)), body.get("to")
        it = next((x for x in inbox.items(self.inbox_store) if x["id"] == item_id), None)
        if it is None or not (0 <= index < len(it["drafts"])):
            raise inbox.InboxError("no such draft")
        play = {**it["drafts"][index], **(body.get("play") or {}), "id": "", "source": it["drafts"][index].get("source")}
        if to == "team":
            ctx = self._team_or_fail()
            saved = teamplay.publish(ctx["folder"], ctx["team"], ctx["me"], play)
        elif to == "mine":
            saved = self.play_save(play)
        else:
            raise inbox.InboxError("add to mine or team")
        inbox.decide(self.inbox_store, item_id, index, to)
        return saved

    def inbox_discard(self, body: dict) -> dict:
        from .. import inbox
        return inbox.decide(self.inbox_store, str(body.get("item_id") or ""), int(body.get("index", -1)),
                            "new" if body.get("undo") else "discarded")

    def inbox_remove(self, item_id: str) -> bool:
        from .. import inbox
        return inbox.remove(self.inbox_store, item_id)

    # --- Home: the last match ------------------------------------------------------------
    def home(self, mode: str | None = None) -> dict:
        """The last match played and the session around it, for the Home tab. A match with only
        a replay (not recorded) shows limited data."""
        rows = self._history_matches()
        linked, alone = self._links(rows)
        items = [("scan", datetime.fromisoformat(linked[m["id"]]["started"]) if m["id"] in linked
                  else played_at(m), m) for m in rows] + \
                [("replay", datetime.fromisoformat(r["started"]), r) for r in alone]
        if not items:
            return {"match": None}
        items.sort(key=lambda x: x[1])
        kind, at, last = items[-1]
        session = [items[-1]]                 # matches played back to back with it (gaps under 3 h)
        for x in reversed(items[:-1]):
            if (session[0][1] - x[1]).total_seconds() > SESSION_GAP_S:
                break
            session.insert(0, x)

        def sess(x):
            k, t, m = x
            if k == "scan":
                return {"id": m["id"], "map": map_title(m["map"]), "at": t.isoformat(timespec="minutes"),
                        "score": _json(Path(m["prefix"] + "_meta.json")).get("total"),
                        "result": _result(linked.get(m["id"]))}
            row = _replay_row(m)
            return {"id": row["id"], "map": row["map"], "at": row["at"], "score": None, "result": row["result"]}
        out_session = [sess(x) for x in session]
        if kind == "replay":
            row = _replay_row(last)
            return {"match": {**row, "best": None, "fights": None},
                    "rounds": [{"round": str(x["round"]), "side": x["side"], "total": None, "fights": None,
                                "won": x["won"], "operator": x["my_operator"], "best": False} for x in last["rounds"]],
                    "moments": [], "calls": {"heard": False, "mine": 0, "team": 0, "complete": 0, "quotes": []},
                    "session": out_session}
        d = self.match_detail(last["id"], mode=mode)
        moments = _moments(d["plays"], d["items"], mode=d["callouts"])
        best = next((x for x in moments if x["score"] > 0 and x["kind"] == "fight"), None)
        rounds = d["rounds"]
        top = max((r["total"] or 0 for r in rounds), default=0)
        rep = {str(x["round"]): x for x in (d.get("replay") or [])} if len(d.get("replay") or []) == len(rounds) else {}
        return {"match": {"id": d["id"], "map": d["map"], "at": at.isoformat(timespec="minutes"),
                          "score": d["score"], "rounds": len(rounds), "fights": last["fights"],
                          "sides": _sides(last["prefix"]), "video": d["video"], "report": d["report"],
                          "best": best, "limited": False, "result": d["result"]},
                "rounds": [{**r, "best": top > 0 and r["total"] == top,
                            "won": rep.get(str(r["round"]), {}).get("won", r.get("won")),
                            "operator": rep.get(str(r["round"]), {}).get("my_operator")} for r in rounds],
                "moments": moments,
                "calls": _calls(last["prefix"] + "_callouts.csv", mode=d["callouts"]),
                "session": out_session}

    def thumbnail(self, match_id: int, t: float) -> Path | None:
        """A still from the match's recording at t seconds (cached), for the Home card."""
        video = self.match_file(match_id, "video")
        if video is None:
            return None
        t = max(0.0, round(float(t), 1))
        out = self.scans_dir / "thumbs" / f"{video.stem}_{t:.1f}.jpg"
        if out.exists():
            return out
        try:
            import av
            out.parent.mkdir(parents=True, exist_ok=True)
            with av.open(str(video)) as c:
                st = c.streams.video[0]
                c.seek(int(t / st.time_base), stream=st)
                for f in c.decode(st):
                    if f.time is not None and f.time >= t:
                        img = f.to_image()
                        img.thumbnail((960, 540))
                        img.save(out, quality=82)
                        return out
        except Exception:                       # noqa: BLE001 - a missing still only hides the picture
            return None
        return None

    # --- what the page shows ----------------------------------------------------------------
    def status(self) -> dict:
        with self.lock:
            state, info, settings = self.state, dict(self.info), dict(self.settings)
            log = list(self.log)[-12:]
            scans = [{"video": Path(j["video"]).name, "started": j["started"],
                      "done": j["proc"].poll() is not None, "ok": j["proc"].poll() in (None, 0)} for j in self.scans]
            scans += [{"video": Path(v).name, "started": None, "done": False, "ok": True, "queued": True}
                      for v in self.waiting_scans]
        if self.shell_records:                      # Overwolf's recorder, as the shell reports it
            sr = dict(self.shell_recorder)
            state = "recording" if sr.get("siege") else "waiting"
            info = {"mode": "match", "in_match": bool(sr.get("in_match")), "recorder": "overwolf",
                    **({"started": sr["started"]} if sr.get("in_match") and sr.get("started") else {}),
                    "last_saved": info.get("last_saved")}
        if state == "recording" and info.get("started"):
            info["elapsed_s"] = int((datetime.now() - datetime.fromisoformat(info["started"])).total_seconds())
        replays = Path(settings["replays"])
        disk = shutil.disk_usage(replays if replays.exists() else replays.anchor or ROOT)
        return {"recorder": {"state": state, **info}, "game_running": game_running(),
                "disk_free_gb": round(disk.free / 1e9, 1), "recordings": recordings(replays),
                "scans": scans[-5:], "log": log, "settings": settings, "time": time.time(), "voice": VOICE, "shell": self.shell is not None,
                "edition": "overwolf" if self.overwolf else "desktop",
                "messages_unread": self.unread_messages}


def message_note(msgs: list[dict]) -> tuple[str, str]:
    """A Windows notification for new messages: (title, text)."""
    what = {"plan": "sent a play", "guide": "sent a guide", "link": "sent a link"}
    if len(msgs) == 1:
        m = msgs[0]
        body = m.get("text") or (m.get("play") or {}).get("name") or (m.get("source") or {}).get("title") \
            or m.get("title") or m.get("url") or ""
        title = f"{m.get('by') or 'A teammate'} {what.get(m.get('kind'), 'sent a message')}"
        return title, body[:200]
    who = list(dict.fromkeys(m.get("by") or "?" for m in msgs))
    return f"{len(msgs)} new team messages", "From " + ", ".join(who[:4]) + ("…" if len(who) > 4 else "")


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _csv(path: str) -> list[dict]:
    import csv
    try:
        with open(path, encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except OSError:
        return []


def _num(v):
    try:
        f = float(v)
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return None


def _sides(prefix: str) -> str:
    """'3 defense, 2 attack' from the rounds file."""
    from collections import Counter
    c = Counter(r.get("side") or "?" for r in _csv(prefix + "_rounds.csv"))
    return ", ".join(f"{n} {k}" for k, n in c.most_common())


SESSION_GAP_S = 3 * 3600


def _unknown(r: dict | None) -> dict | None:
    """A new queue or map in a match's replay that you can name (r6playbook.replays)."""
    from ..callouts import MAP_NAMES
    from ..replays import QUEUE_NAMES
    if not r:
        return None
    out = {}
    if not r.get("queue_known", True) and r.get("queue_key"):
        out["queue"] = {"key": r["queue_key"], "name": r.get("match_type"), "type": r.get("match_type_id"),
                        "playlist": r.get("playlist"), "season": r.get("season"), "choices": list(QUEUE_NAMES)}
    if not r.get("map") and r.get("map_id"):
        out["map"] = {"id": r["map_id"], "choices": list(MAP_NAMES)}
    return out or None


def _result(r: dict | None) -> dict | None:
    """The match result from its replay: won/lost, the final score (yours first), the type."""
    if not r:
        return None
    return {"won": r.get("won"), "final": r.get("final"), "match_type": r.get("match_type"),
            "season": r.get("season"), "queue_known": r.get("queue_known", True)}


def _stats_line(r: dict | None) -> dict | None:
    """A match list row's stats from its match report (K/D/A, HS, openings, operators)."""
    if not r:
        return None
    x = match_stats.match_line(r)
    return {k: x[k] for k in ("kills", "deaths", "assists", "kd", "hs_pct", "opening", "plants", "sides", "intel")} |         {"operators": [o["name"] for o in x["operators"][:3]]}


def _replay_rounds(r: dict | None) -> list[dict]:
    if not r:
        return []
    return [{"round": x["round"], "won": x["won"], "side": x["side"], "my_operator": x["my_operator"],
             "score_after": x["score_after"], "team_operators": x["team_operators"],
             "enemy_operators": x["enemy_operators"]} for x in r["rounds"]]


def say(text, mode: str | None, escaped: bool = False):
    """A text with callout transcripts in it ('"Game room." at 1:57: location Game Room ...'), as
    the callouts setting shows it: full: as is; minimal: the transcript left out (the callout
    words the reasons list stay); hidden/off: only that there was a callout ("Callout at 1:57").
    escaped: the text is HTML (the report), where the quotes are &quot;."""
    import re
    if not text or mode in (None, "full"):
        return text
    pat = r"&quot;(?:(?!&quot;)[^<]){0,400}?&quot;" if escaped else r'"[^"<]{0,400}?"'
    if mode == "minimal":
        return re.sub(pat, "Callout", text)
    return re.sub(pat + r"( (?:at \d+:\d\d|in prep))?(?::[^<]*)?", r"Callout\1", text)


def call_words(reasons: str) -> str:
    """The callout words a scored call's reasons list ('location Game Room, action rotate')."""
    import re
    rest = re.sub(r'^"[^"]*"', "", reasons or "")
    x = re.search(r"(?:at \d+:\d\d|in prep):\s*(.*?)(?: \((?:missing|all four).*\))?$", rest)
    words = [re.sub(r"^(operator|location|action|health) ", "", p.strip()) for p in (x.group(1) if x else "").split(",")]
    return " · ".join(w for w in words if w and "ping only" not in w)


def _clock_txt(c, prep=False) -> str:
    if prep == "ban":
        return "ban phase"
    if prep:
        return "prep"
    try:
        c = int(float(c))
    except (TypeError, ValueError):
        return ""
    return f"{c // 60}:{c % 60:02d}"


def _scan_rows(prefix: str, mode: str) -> dict:
    """What the scan read, per round: fights, scored moments, your kill pop-ups and deaths, and
    your callouts (as the callouts setting shows them)."""
    from ..tips import stage_tag
    rounds: dict = {}
    fights = {str(f.get("fight") or ""): f for f in _csv(prefix + "_fights.csv")}
    for p in _csv(prefix + "_plays.csv"):
        k = p.get("kills") or "0"
        tag = stage_tag(fights.get(str(p.get("fight") or ""), {}))
        rounds.setdefault(str(p["round"]), []).append({
            "src": "scan", "kind": "play", "t": _num(p.get("fight_start_s") or p.get("start_s")),
            "clock": _clock_txt(p.get("clock")), "pts": _num(p.get("score")),
            "what": f"Fight · {p.get('outcome') or '?'} · {p.get('room') or 'room ?'}"
                    + (f" · {k} kill{'s' if k != '1' else ''}" if k not in ("", "0") else "")
                    + (f" · {tag}" if tag else ""),
            "detail": p.get("reasons") or ""})
    for it in _csv(prefix + "_items.csv"):
        call = it.get("item") == "callout"
        if call and mode == "off":
            continue
        rounds.setdefault(str(it["round"]), []).append({
            "src": "scan", "kind": "call" if call else "item", "t": _num(it.get("video_s")),
            "clock": _clock_txt(it.get("clock"), "in prep" in (it.get("reasons") or "")),
            "pts": _num(it.get("score")), "what": say(it.get("reasons") or "", mode), "detail": ""})
    scored = {round(r["t"] or 0, 1) for v in rounds.values() for r in v if r["kind"] == "call"}
    for e in _csv(prefix + "_events.csv"):
        rnd, t = str(e.get("round") or ""), _num(e.get("video_s"))
        row = None
        if e.get("event") == "popup" and e.get("detail") in ("Kill", "Down"):
            row = {"kind": "kill" if e["detail"] == "Kill" else "down",
                   "what": "Your kill" if e["detail"] == "Kill" else "Your knock-down",
                   "detail": "corrected by the match report" if e.get("source") == "replay" else ""}
        elif e.get("event") == "death":
            row = {"kind": "death", "what": (e.get("detail") or "You died").replace("killed by", "Killed by"),
                   "detail": "added from the match report" if e.get("source") == "replay" else ""}
        elif (e.get("event") == "callout" and e.get("source") == "mic" and mode in ("full", "minimal")
              and round(t or 0, 1) not in scored):
            said = (e.get("detail") or "").split(":", 1)[-1].strip()
            words = (e.get("value") or "").replace("|", " · ")
            if mode == "minimal" and not words:
                continue
            row = {"kind": "said", "detail": "",
                   "what": f"You said “{said}”" if mode == "full" else f"You called: {words}"}
        if row:
            rounds.setdefault(rnd, []).append({"src": "scan", "t": t, "pts": None, "fixed": e.get("source") == "replay",
                                               "clock": _clock_txt(e.get("clock_s"), e.get("phase") == "prep"), **row})
    if mode != "off":
        plan_t = set()
        for p in _csv(prefix + "_plans.csv"):
            t = _num(p.get("video_s"))
            plan_t.add(round(t or 0, 1))
            rounds.setdefault(str(p.get("round") or ""), []).append({
                "src": "scan", "kind": "plan", "t": t, "pts": None, "detail": "",
                "clock": _clock_txt(p.get("clock_s"), "ban" if p.get("phase") == "ban" else p.get("phase") == "prep"), "what": plan_text(p, mode)})
        for v in rounds.values():
            v[:] = [r for r in v if not (r["kind"] == "said" and round(r["t"] or 0, 1) in plan_t)]
    return rounds


def plan_text(p: dict, mode: str) -> str:
    """A strategy call as the callouts setting shows it."""
    who = {"self": "you", "teammate": "to a teammate", "team": "to the team"}.get(p.get("who"), "")
    if mode == "full":
        return f'You called “{(p.get("text") or "").strip()}” · plan: {p.get("kind")}'
    if mode == "minimal":
        return f'Plan: {p.get("kind")} · “{p.get("match") or ""}”' + (f" ({who})" if who else "")
    return f'Plan call: {p.get("kind")}'


def _round_plans(prefix: str | None, mode: str) -> dict:
    """Round -> its strategy calls for the play list's "Round plan" line."""
    out: dict = {}
    if not prefix or mode == "off":
        return out
    for p in _csv(prefix + "_plans.csv"):
        out.setdefault(str(p.get("round") or ""), []).append(
            {"kind": p.get("kind"), "who": p.get("who"),
             "clock": _clock_txt(p.get("clock_s"), "ban" if p.get("phase") == "ban" else p.get("phase") == "prep")})
    return out


def _same_moment(e: dict) -> set:
    """The scan rows a replay event of yours can be the same moment as."""
    if e["type"] in ("kill", "death") and e["on_me"]:
        return {"death"}
    if e["type"] in ("kill", "down") and e["by_me"]:
        return {"kill", "down"}
    return set()


def _playlist(prefix: str | None, intel_rounds: list[dict], checks: list[dict], mode: str,
              match_type: str | None = None) -> list[dict]:
    """The match's play list, round by round: what the scan read and what the replay recorded, in
    the order they happened. A replay kill or death of yours that the scan also read is folded
    into the scan's row ("confirmed"); corrections made from the replay are marked. With a scan,
    the ban phase before a round (r6playbook.rounds.breaks) is its own entry ("break": True) with
    what was said and read in it, ahead of the round."""
    rounds = _scan_rows(prefix, mode) if prefix else {}
    plans = _round_plans(prefix, mode)
    intel = {str(x["round"]): x for x in intel_rounds}
    check = {str(c["round"]): c for c in checks}
    totals = {str(r.get("round")): r for r in (_csv(prefix + "_rounds.csv") if prefix else [])}
    out = []
    for rnd in sorted((set(rounds) | set(intel)) - {""}, key=lambda r: int(r) if r.isdigit() else 99):
        rows = rounds.get(rnd, [])
        x = intel.get(rnd) or {}
        for e in x.get("events", []):
            t = e.get("video_s")
            kinds = _same_moment(e)
            near = [r for r in rows if r["src"] == "scan" and r["kind"] in kinds and not r.get("confirmed")
                    and t is not None and r["t"] is not None and abs(r["t"] - t) <= 4]
            if near:
                min(near, key=lambda r: abs(r["t"] - t))["confirmed"] = e
            else:
                rows.append({"src": "replay", "t": t, "clock": e.get("clock") or "", "kind": e["type"], "ev": e})
        rows.sort(key=lambda r: (r["t"] is None, r["t"] or 0))
        tot = totals.get(rnd, {})
        out.append({"round": rnd, "side": x.get("role") or tot.get("side"), "total": _num(tot.get("total")),
                    "won": x.get("won"), "win_condition": x.get("win_condition"), "site": x.get("site"),
                    "me": x.get("me"), "check": check.get(rnd), "recorded": rnd in rounds, "rows": rows,
                    "plans": plans.get(rnd, [])})
    return _with_breaks(out, prefix, match_type) if prefix else out


def _with_breaks(out: list[dict], prefix: str, match_type: str | None) -> list[dict]:
    from ..rounds import break_at, breaks
    brs = breaks(_csv(prefix + "_frames.csv"), match_type)
    if not brs:
        return out
    held: dict = {}
    for r in out:
        keep = []
        for x in r["rows"]:
            b = break_at(brs, x.get("t"))
            (held.setdefault(b["before"], []) if b else keep).append(x)
        r["rows"] = keep
    res = []
    for r in out:
        b = next((b for b in brs if str(b["before"]) == str(r["round"])), None)
        if b:
            rows = sorted(held.get(b["before"], []), key=lambda x: x["t"])
            for x in rows:
                d = max(0, int(x["t"] - b["start"]))
                x["clock"] = f"+{d // 60}:{d % 60:02d}"
            res.append({"break": True, "round": str(b["before"]), "kind": b["kind"], "name": b["name"],
                        "start": b["start"], "secs": round(b["end"] - b["start"]), "rows": rows})
        res.append(r)
    return res


def _intel(r: dict | None, prefix: str | None) -> dict:
    """The replay's round intel for a match page. With a scan (prefix): each event's time in the
    recording, and the scan's kills and deaths checked against the replay's, round by round."""
    from .. import dissect
    intel = (r or {}).get("intel")
    if not intel:
        return {"intel": [], "team_stats": [], "checks": []}
    rounds = [dict(x, events=[dict(e) for e in x["events"]]) for x in intel["rounds"]]
    checks = []
    if prefix:
        rows = _csv(prefix + "_frames.csv")
        by_round: dict = {}
        for row in rows:
            by_round.setdefault(str(row.get("round") or ""), []).append(row)
        for x in rounds:
            for e, v in zip(x["events"], dissect.place(x["events"], by_round.get(str(x["round"]), []))):
                e["video_s"] = v
        checks = dissect.check(intel["rounds"], _csv(prefix + "_fights.csv"),
                               scanned=[r.get("round") for r in _csv(prefix + "_rounds.csv")])
    return {"intel": rounds, "team_stats": intel.get("team_stats") or [], "checks": checks}


def _replay_row(r: dict) -> dict:
    """A replay-only match as a row of the match list."""
    from collections import Counter
    sides = Counter(x["side"] or "?" for x in r["rounds"])
    return {"id": "r" + r["key"], "name": r["key"], "map": r.get("map") or "Unknown map",
            "played": r["started"][:10], "at": r["started"][:16], "rounds": len(r["rounds"]), "score": None,
            "fights": None, "sides": ", ".join(f"{n} {k}" for k, n in sides.most_common()),
            "video": False, "report": False, "limited": True, "result": _result(r)}


from ..maplinks import stratbook  # noqa: E402  (the map's floor plans on Stratbook)


def map_title(slug) -> str:
    """'calypsocasino' -> 'Calypso Casino' (the game's spelling when it's a known map)."""
    from ..callouts import MAP_NAMES, map_slug
    if not slug:
        return "Unknown map"
    return next((n for n in MAP_NAMES if map_slug(n) == map_slug(slug)), str(slug).title())
MULTI = {1: "Kill", 2: "Double kill", 3: "Triple kill", 4: "Four kills", 5: "Ace"}


def ends_named(m: dict) -> bool:
    """Outplayed names its recordings by the time they ended ("Rainbow 6 Siege_11-21-2026_6-16-45-988"
    holds the match that started at 5:53); the app's own are named by their start."""
    v = str(m.get("video") or "")
    return "outplayed" in v.lower() or Path(v or m["prefix"]).stem.startswith("Rainbow 6 Siege_")


def played_at(m: dict) -> datetime:
    """When a match was played: from the recording's name (R6Playbook_MM-DD-YYYY_HH-MM-SS), else the
    video's time, else the day in the history."""
    import re
    name = Path(m.get("video") or m["prefix"]).stem
    y = re.search(r"(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})", name)       # "2026-11-27_22-31 Outback"
    if y:
        try:
            return datetime(*map(int, y.groups()))
        except ValueError:
            pass
    x = re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})_(\d{1,2})-(\d{1,2})-(\d{1,2})", name)
    if x:
        mo, d, y, h, mi, se = map(int, x.groups())
        try:
            return datetime(y, mo, d, h, mi, se)
        except ValueError:
            pass
    if m.get("video") and Path(m["video"]).exists():
        return datetime.fromtimestamp(Path(m["video"]).stat().st_mtime)
    try:
        return datetime.fromisoformat(str(m.get("played")))
    except ValueError:
        return datetime(1970, 1, 1)


def _checks(reasons: str) -> list[tuple[int, str]]:
    """[(points, short text)] of a play's scored checks, biggest first ('shot first', ...)."""
    import re
    out = []
    for part in (reasons or "").split("; "):
        x = re.match(r"\s*[\w ]+? ([+-]\d+): (.*)", part)
        if x and int(x.group(1)):
            txt = x.group(2).replace("kill(s)", "kills")
            bits = [b.strip() for b in re.sub(r"\s*\(.*?\)", "", txt).split(": ")]
            # 'caught: took damage before firing' -> the detail; a one-word label alone says little
            txt = bits[1] if len(bits) > 1 and len(bits[0].split()) == 1 and bits[1] else bits[0]
            txt = re.sub(r"\b1 (clean )?kills\b", r"1 \1kill", txt)
            out.append((int(x.group(1)), txt))
    return sorted(out, key=lambda c: -abs(c[0]))


def _clock(c) -> str:
    n = _num(c)
    return f"{int(n) // 60}:{int(n) % 60:02d}" if n is not None else ""


def _moments(plays: list[dict], items: list[dict], best: int = 3, worst: int = 2, mode: str = "full") -> list[dict]:
    """The match's best and worst moments: fights, and the player's own scored calls."""
    import re
    out = []
    for p in plays:
        if p["score"] is None:
            continue
        checks = _checks(p["reasons"])
        kills = re.search(r"(\d+) (?:clean )?kill", p["reasons"] or "")
        k = int(kills.group(1)) if kills else 0
        room = p["room"] or "an unknown room"
        if p["outcome"] == "died":
            title = f"Died in {room}"
        elif k:
            title = f"{MULTI.get(k, f'{k} kills')} in {room}"
        else:
            title = f"{(p['outcome'] or 'fight').capitalize()} in {room}"
        same = [t for pts, t in checks if (pts > 0) == (p["score"] > 0)]
        why = ", ".join(same[:2])
        out.append({"kind": "fight", "score": p["score"], "t": p["start_s"], "round": p["round"],
                    "title": title,
                    "sub": " · ".join(x for x in (f"R{p['round']}", _clock(p["clock"]), why) if x)})
    for it in items:
        x = re.match(r'"(.+?)" (?:at (\d+:\d\d)|in prep)', it["reasons"] or "")
        if not x or not it["score"]:
            continue
        if mode == "off":
            continue
        said = {"full": f"“{x.group(1)}”", "minimal": call_words(it["reasons"])}.get(mode, "")
        out.append({"kind": "call", "score": it["score"], "t": it["video_s"], "round": it["round"],
                    "title": "Your call" if it["score"] > 0 else "Unclear call",
                    "sub": " · ".join(s for s in (f"R{it['round']}", x.group(2) or "prep", said) if s)})
    good = sorted((m for m in out if m["score"] > 0), key=lambda m: -m["score"])[:best]
    bad = sorted((m for m in out if m["score"] < 0), key=lambda m: m["score"])[:worst]
    return good + bad


def _calls(path: str, quotes: int = 2, mode: str = "full") -> dict:
    """Counts of the match's callouts and the player's most complete calls (as the callouts
    setting shows them: the words said, only the callout words, or none)."""
    if mode == "off":
        return {"heard": False, "mine": 0, "team": 0, "complete": 0, "quotes": []}
    rows = [r for r in _csv(path) if r.get("kind") == "call"]
    mine = [r for r in rows if r.get("source") == "mic"]
    parts = ("operators", "locations", "actions", "health")

    def has(r):
        return [k for k in parts if r.get(k)]
    full = [r for r in mine if {"operators", "locations", "actions"} <= set(has(r))]
    ranked = sorted((r for r in mine if r.get("text") and len(has(r)) >= 2), key=lambda r: -len(has(r)))
    return {"heard": Path(path).exists(), "mine": len(mine),
            "team": sum(r.get("source") == "team" for r in rows), "complete": len(full),
            "quotes": [] if mode == "hidden" else
                      [{"text": r["text"].strip() if mode == "full" else (r.get("value") or "").replace("|", " · "),
                        "t": _num(r.get("video_s")), "parts": has(r)} for r in ranked[:quotes]]}


def _last_error(log: str) -> str:
    """The last meaningful line of a scan log (why it failed)."""
    try:
        lines = [x.strip() for x in Path(log).read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
    except OSError:
        return ""
    for x in reversed(lines):
        if "Error" in x or "error" in x:
            return x[:300]
    return lines[-1][:300] if lines else ""


def kill_tree(pid: int) -> None:
    """End a process and every process it started (Windows taskkill /T)."""
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def game_running() -> bool:
    try:
        from ..capture import procs
        return procs.game() is not None
    except Exception:                   # noqa: BLE001
        return False


def recordings(folder: Path, n: int = 8) -> list[dict]:
    """The latest MP4s in the replays folder, newest first."""
    if not folder.exists():
        return []
    files = sorted(folder.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)[:n]
    return [{"name": f.name, "size_gb": round(f.stat().st_size / 1e9, 2),
             "saved": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="minutes")} for f in files]


def tips_summary(db: Path = DB, top: int = 3, ops: dict | None = None, profile: dict | None = None,
                 skip: set | None = None) -> dict:
    """The top tips and watched patterns from the match history (r6playbook.tips), for the page.
    ops: {(match prefix, round): (side, operator, roles)}; profile: role ids to rank tips for."""
    if not db.exists():
        return {"matches": 0, "fights": 0, "tips": [], "watching": []}
    from .. import history, tips
    con = history.connect(db)
    try:
        rows = [r for r in history.fights(con) if r.get("_match") not in (skip or set())]     # scrims left out
        for r in rows:
            side, op, roles = (ops or {}).get((r.get("_match"), str(r.get("round"))), (None, None, None))
            if op and side == r.get("side"):
                r["_operator"], r["_roles"] = op, roles
        found = tips.find_tips(rows, profile) if profile else tips.find_tips(rows)
        matches = history.match_count(con)
        ids = {m["prefix"]: m["id"] for m in history.matches(con)}
    finally:
        con.close()

    def links(texts, refs):
        """Each example fight with the match to open and where to jump (None: no link)."""
        out = []
        for i, text in enumerate(texts):
            prefix, t = refs[i] if i < len(refs) else (None, None)
            out.append({"text": text, "id": ids.get(prefix), "t": t})
        return out

    def d(t):
        return {"id": t.id, "title": t.title, "evidence": t.evidence, "advice": t.advice, "n": t.n,
                "sure": t.sure, "saved": t.saved, "bad": links(t.bad_examples, t.bad_refs),
                "good": links(t.good_examples, t.good_refs), "good_label": t.good_label, "role": t.role}
    return {"matches": matches, "fights": sum(map(tips.contact, rows)),
            "tips": [d(t) for t in found if t.status == "tip"][:top],
            "watching": [d(t) for t in found if t.status == "watching"]}


def devices() -> dict:
    """Microphones and monitors for the settings."""
    out = {"mics": [], "monitors": []}
    try:
        from ..capture import wasapi
        out["mics"] = [{"name": n, "default": d} for n, d in wasapi.microphones()]
    except Exception as e:              # noqa: BLE001
        out["mics_error"] = str(e)
    try:
        from ..capture import displays
        ordered = sorted(displays.outputs(), key=lambda o: (not o.primary, o.left, o.top))
        out["monitors"] = [{"number": i, "name": o.name, "size": f"{o.right - o.left}x{o.bottom - o.top}",
                            "main": o.primary} for i, o in enumerate(ordered, 1)]
    except Exception as e:              # noqa: BLE001
        out["monitors_error"] = str(e)
    return out
