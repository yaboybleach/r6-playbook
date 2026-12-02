"""Global hotkeys (Settings > Hotkeys): start/stop recording, show the window, start/stop scans,
open the play caller, and call plays from the numpad while you play.

They use Windows' RegisterHotKey, the same call Discord, OBS and media players use. Windows hands
the app the key press as a message. There's no keyboard hook, nothing reads other keys, and
nothing touches the game (r6playbook.guard / the anti-cheat rules: no injection, no overlay).

A registered key belongs to the app while it's registered: the game doesn't see it. So:
- the combos need a modifier (Ctrl, Alt, Shift or Win), except keys games rarely use (F13-F24,
  Pause, Scroll Lock, Insert and the numpad);
- the numpad play keys (1-9 call, 0 takes the last call back, . switches attack/defense) are
  only held while Siege is running, unless the setting says always (or off).
A combo another app already holds can't be registered: status() says which.
"""
from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes as w

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_TIMER, WM_APP, WM_QUIT = 0x0312, 0x0113, 0x8000, 0x0012
MODS = {"ctrl": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
MOD_ORDER = ("Ctrl", "Alt", "Shift", "Win")

KEYS: dict[str, int] = {}
KEYS.update({chr(c): c for c in range(ord("A"), ord("Z") + 1)})
KEYS.update({str(d): 0x30 + d for d in range(10)})
KEYS.update({f"F{n}": 0x6F + n for n in range(1, 25)})
KEYS.update({f"Numpad{d}": 0x60 + d for d in range(10)})
KEYS.update({"Numpad*": 0x6A, "NumpadPlus": 0x6B, "Numpad-": 0x6D, "Numpad.": 0x6E, "Numpad/": 0x6F,
             "Pause": 0x13, "ScrollLock": 0x91, "Insert": 0x2D, "Delete": 0x2E, "Home": 0x24, "End": 0x23,
             "PageUp": 0x21, "PageDown": 0x22, "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27,
             "Space": 0x20, "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, ";": 0xBA, "'": 0xDE,
             ",": 0xBC, ".": 0xBE, "/": 0xBF, "\\": 0xDC})
ALONE_OK = {k for k in KEYS if k.startswith("Numpad") or k in ("Pause", "ScrollLock", "Insert")} | \
    {f"F{n}" for n in range(13, 25)}

ACTIONS = {                         # name: (label, default combo)
    "record": ("Start / stop recording", "Ctrl+Alt+R"),
    "window": ("Show the R6 Playbook window", "Ctrl+Alt+W"),
    "scan": ("Start / stop scans", "Ctrl+Alt+S"),
    "caller": ("Open the play caller", "Ctrl+Alt+P"),
    "match": ("Mark a match start / match over (save it now)", "Ctrl+Alt+M"),
}
NUMPAD_MODES = ("game", "always", "off")
NUMPAD = {f"slot{d}": f"Numpad{d}" for d in range(1, 10)} | {"undo": "Numpad0", "side": "Numpad."}


class HotkeyError(ValueError):
    pass


def parse(combo: str) -> tuple[int, int]:
    """'Ctrl+Alt+R' -> (modifiers, virtual key). Raises HotkeyError for one it won't register."""
    parts = [p.strip() for p in str(combo or "").split("+") if p.strip()]
    if not parts:
        raise HotkeyError("no key")
    *mods, key = parts
    key = key if key in KEYS else key.upper() if key.upper() in KEYS else key.capitalize()
    if key not in KEYS:
        raise HotkeyError(f"unknown key: {key}")
    m = 0
    for x in mods:
        if x.lower() not in MODS:
            raise HotkeyError(f"unknown modifier: {x}")
        m |= MODS[x.lower()]
    if not m and key not in ALONE_OK:
        raise HotkeyError("add Ctrl, Alt, Shift or Win: on its own the key would stop working in games")
    return m, KEYS[key]


def normal(combo: str) -> str:
    """The combo written one way: 'alt+ctrl+r' -> 'Ctrl+Alt+R'. '' stays '' (off)."""
    if not str(combo or "").strip():
        return ""
    m, vk = parse(combo)
    key = next(k for k, v in KEYS.items() if v == vk)
    return "+".join([n for n in MOD_ORDER if m & MODS[n.lower()]] + [key])


def clean(hotkeys) -> dict:
    """Settings' hotkeys: every action, each a valid combo or '' (off); no combo twice."""
    out, seen = {}, set()
    src = hotkeys if isinstance(hotkeys, dict) else {}
    for name, (_, default) in ACTIONS.items():
        v = src.get(name, default)
        try:
            v = normal(v)
        except HotkeyError:
            v = ""
        if v and (v in seen or v in NUMPAD.values()):
            v = ""
        seen.add(v)
        out[name] = v
    return out


# ---- the thread that holds the keys ----------------------------------------------------------

class Hotkeys:
    """Registers the bindings on its own thread (RegisterHotKey delivers to the thread that
    registered) and calls on_fire(name) for each press, on a short-lived thread so a slow action
    never holds up the next key. numpad_on() is asked every POLL_MS whether the numpad keys
    should be held (Siege running, or the setting is "always")."""

    POLL_MS = 2000

    def __init__(self, on_fire, numpad_on=lambda: False, log=print):
        self.on_fire, self.numpad_on, self.log = on_fire, numpad_on, log
        self.bindings: dict[str, str] = {}
        self._status: dict[str, str] = {}
        self._ids: dict[int, str] = {}
        self._numpad_held = False
        self._tid = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self.thread = None

    def start(self, bindings: dict) -> None:
        self.bindings = dict(bindings)
        if sys.platform != "win32":
            self._status = {k: "hotkeys need Windows" for k, v in self.bindings.items() if v}
            return
        self.thread = threading.Thread(target=self._run, name="r6playbook-hotkeys", daemon=True)
        self.thread.start()
        self._ready.wait(5)

    def rebind(self, bindings: dict) -> None:
        with self._lock:
            self.bindings = dict(bindings)
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_APP, 0, 0)

    def recheck_numpad(self) -> None:
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_APP + 1, 0, 0)

    def stop(self) -> None:
        if self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)

    def status(self) -> dict:
        """{action: "ok" | why it isn't held}, plus "numpad": "held" | "not held"."""
        with self._lock:
            out = dict(self._status)
        out["numpad"] = "held" if self._numpad_held else "not held"
        return out

    # on the hotkey thread
    def _register(self, hid: int, name: str, combo: str) -> str:
        u = ctypes.windll.user32
        try:
            m, vk = parse(combo)
        except HotkeyError as e:
            return str(e)
        if not u.RegisterHotKey(None, hid, m | MOD_NOREPEAT, vk):
            return "another app already uses this combo"
        self._ids[hid] = name
        return "ok"

    def _unregister_range(self, lo: int, hi: int) -> None:
        for hid in [h for h in self._ids if lo <= h < hi]:
            ctypes.windll.user32.UnregisterHotKey(None, hid)
            self._ids.pop(hid, None)

    def _bind_actions(self) -> None:
        self._unregister_range(1, 100)
        status = {}
        with self._lock:
            items = list(self.bindings.items())
        for i, (name, combo) in enumerate(items, start=1):
            if combo:
                status[name] = self._register(i, name, combo)
                if status[name] != "ok":
                    self.log(f"hotkey {combo} ({name}) not set: {status[name]}")
        with self._lock:
            self._status = status

    def _bind_numpad(self) -> None:
        try:
            want = bool(self.numpad_on())
        except Exception:                   # noqa: BLE001
            want = False
        if want == self._numpad_held:
            return
        self._unregister_range(100, 200)
        if want:
            bad = [k for i, (name, key) in enumerate(NUMPAD.items(), start=100)
                   if self._register(i, name, key) != "ok"]
            if bad:
                self.log(f"numpad play keys: {len(bad)} key(s) held by another app")
        self._numpad_held = want

    def _run(self):
        u = ctypes.windll.user32
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = w.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)        # make the thread's message queue
        self._bind_actions()
        self._bind_numpad()
        timer = u.SetTimer(None, 0, self.POLL_MS, None)
        self._ready.set()
        try:
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    name = self._ids.get(int(msg.wParam))
                    if name:
                        threading.Thread(target=self._fire, args=(name,), daemon=True).start()
                elif msg.message == WM_APP:
                    self._bind_actions()
                elif msg.message in (WM_TIMER, WM_APP + 1):
                    self._bind_numpad()
        finally:
            u.KillTimer(None, timer)
            self._unregister_range(0, 1000)
            self._numpad_held = False

    def _fire(self, name: str) -> None:
        try:
            self.on_fire(name)
        except Exception as e:              # noqa: BLE001
            self.log(f"hotkey {name}: {type(e).__name__}: {e}")


def beep(kind: str = "ok") -> None:
    """A short tone for a key pressed in game (no overlay: the ear tells you it worked).
    ok: high, back: low, attack/defense: a rising or falling pair, error: two lows."""
    if sys.platform != "win32":
        return
    import winsound
    tones = {"ok": [(1175, 70)], "back": [(587, 90)], "attack": [(880, 60), (1320, 60)],
             "defense": [(1320, 60), (880, 60)], "error": [(330, 80), (330, 80)], "on": [(988, 60), (1319, 80)],
             "off": [(1319, 60), (988, 80)]}
    for f, ms in tones.get(kind, tones["ok"]):
        try:
            winsound.Beep(f, ms)
        except RuntimeError:
            return
