"""The link to the desktop shell (the ow-electron app in desktop/) when the app runs headless.

On Overwolf, Electron owns the window, the tray and notifications, and this Python app runs as
its helper (`r6playbook app --headless`):

- Electron makes the token and passes it in R6PLAYBOOK_TOKEN, so it can call the API too.
- What the helper wants from the window side (show the window, open the play caller, a
  notification, "I'm quitting") is queued here. Electron collects it with
  POST /api/shell/events, which waits up to `wait` seconds for the first event (a long poll).
  A frozen windowed exe has no stdout or stdin, so the link is the API, not pipes.
- Electron asks the helper to quit with POST /api/shell/quit.
- If Electron disappears (a crash, a kill), watch_parent() quits the helper too, so it never
  keeps recording on its own.
"""
from __future__ import annotations

import queue
import sys
import threading

TOKEN_ENV = "R6PLAYBOOK_TOKEN"


class Shell:
    """Events for the desktop shell, in order. Thread-safe."""

    def __init__(self) -> None:
        self._q: queue.Queue[dict] = queue.Queue()

    def emit(self, kind: str, **data) -> None:
        self._q.put({"kind": kind, **data})

    def take(self, wait: float = 25.0, limit: int = 50) -> list[dict]:
        """Every queued event, waiting up to `wait` seconds for the first one."""
        out = []
        try:
            out.append(self._q.get(timeout=max(0.0, wait)) if wait > 0 else self._q.get_nowait())
        except queue.Empty:
            return out
        while len(out) < limit:
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                break
        return out


def watch_parent(pid: int, on_gone, poll: float = 2.0) -> threading.Thread | None:
    """Call on_gone() once when process `pid` ends. None when it can't be watched."""
    if not pid or pid <= 0:
        return None

    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.windll.kernel32
        SYNCHRONIZE = 0x00100000
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not h:
            on_gone()                   # already gone (or never existed): nothing to serve
            return None

        def wait():
            k32.WaitForSingleObject(ctypes.c_void_p(h), 0xFFFFFFFF)
            k32.CloseHandle(ctypes.c_void_p(h))
            on_gone()
    else:
        import os
        import time

        def alive() -> bool:
            try:
                os.kill(pid, 0)
                return True
            except OSError:
                return False

        def wait():
            while alive():
                time.sleep(poll)
            on_gone()

    t = threading.Thread(target=wait, name="r6playbook-parent", daemon=True)
    t.start()
    return t
