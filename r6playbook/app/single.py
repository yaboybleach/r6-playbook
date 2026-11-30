"""One R6 Playbook at a time (r6playbook.app.main).

Starting the app again (the Start menu, the desktop shortcut, "start with Windows" plus a
click) used to start a second copy: a second recorder, a second tray icon and a second window,
on the same port (Windows lets two servers share one when address reuse is on).

Now the first copy holds a named mutex for as long as it runs, and writes how to reach it
(<data>/instance.json: its port and the token its page uses). A second start finds the mutex,
asks the first copy to show its window, and exits.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

MUTEX = "Local\\R6PlaybookApp"
ERROR_ALREADY_EXISTS = 183


class Instance:
    """The running app's claim. acquire() is False when another copy already has it."""

    def __init__(self, name: str = MUTEX, info_path: Path | None = None):
        from ..paths import data
        self.name = name
        self.info_path = Path(info_path) if info_path else data("instance.json")
        self.handle = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = ctypes.c_void_p
        h = k32.CreateMutexW(None, False, self.name)
        if not h:
            return True                     # couldn't make one: don't stop the app over it
        if k32.GetLastError() == ERROR_ALREADY_EXISTS:
            k32.CloseHandle(ctypes.c_void_p(h))
            return False
        self.handle = h                     # held until the process ends
        return True

    def publish(self, port: int, token: str) -> None:
        self.info_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.info_path.with_name(self.info_path.name + ".part")
        tmp.write_text(json.dumps({"pid": os.getpid(), "port": port, "token": token}), encoding="utf-8")
        os.replace(tmp, self.info_path)

    def release(self) -> None:
        try:
            info = json.loads(self.info_path.read_text(encoding="utf-8"))
            if info.get("pid") == os.getpid():
                self.info_path.unlink()
        except (OSError, ValueError):
            pass
        if self.handle and sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None

    def show_running(self, timeout: float = 5.0) -> bool:
        """Ask the copy that's running to show its window. False when it can't be reached."""
        try:
            info = json.loads(self.info_path.read_text(encoding="utf-8"))
            req = urllib.request.Request(f"http://127.0.0.1:{int(info['port'])}/api/window/open", data=b"{}",
                                         headers={"Content-Type": "application/json",
                                                  "X-R6PLAYBOOK-Token": str(info["token"]),
                                                  "Host": f"127.0.0.1:{int(info['port'])}"}, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status == 200
        except (OSError, ValueError, KeyError):
            return False
