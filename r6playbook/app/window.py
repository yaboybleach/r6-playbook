"""The app's window, in its own process (`r6playbook window`), started and stopped by the app
(r6playbook.app.main).

The window is a WebView2 (Edge) browser: several processes and a few hundred MB, drawing on the
same graphics card as Siege. In its own process it can go away completely:
- Closing the window ends the process: every WebView2 process goes with it (the app keeps
  running in the tray). Opening it from the tray starts a fresh one in a second or two.
- Minimized while Siege is running, it closes itself the same way.
- Opened while Siege is running, it draws without the graphics card (--disable-gpu): the page
  is mostly text, and the game keeps the card to itself.
- Minimized while Siege isn't running, it rests (r6playbook.app.rest): no drawing, no timers.

The app talks to it on its stdin, one word a line: "show" (bring it to the front), "quit".
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

TITLE = "R6 Playbook"
GAME_POLL_S = 3.0
NO_GPU_ARGS = "--disable-features=ElasticOverscroll --disable-gpu"   # pywebview's own flag, kept


def browser_env(no_gpu: bool, env: dict | None = None) -> dict:
    """The environment for the window process. WebView2 takes this variable over the arguments
    pywebview passes, so it carries pywebview's flag too."""
    env = dict(os.environ if env is None else env)
    if no_gpu:
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = NO_GPU_ARGS
    else:
        env.pop("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", None)
    return env


def should_close(minimized: bool, game: bool) -> bool:
    return minimized and game


# ---- in the app: start, show and stop the window process ------------------------------------

class WindowProcess:
    """The window as seen from the app. cmd(url, minimized, monitor) is the command line that
    starts a window process (r6playbook.paths.cli_cmd("window", ...))."""

    def __init__(self, url: str, monitor=None, game_running=lambda: False, on_exit=None, cmd=None, log=print):
        self.url, self.monitor = url, monitor
        self.game_running, self.on_exit, self.log = game_running, on_exit, log
        self._cmd = cmd or default_cmd
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def open(self, minimized: bool = False) -> None:
        """Bring the window up: to the front if it's there, else a new window process."""
        with self._lock:
            if self.alive():
                self._send("show")
                return
            no_gpu = bool(self.game_running())
            self.proc = subprocess.Popen(self._cmd(self.url, minimized, self.monitor, no_gpu),
                                         stdin=subprocess.PIPE, env=browser_env(no_gpu),
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            proc = self.proc
        if no_gpu:
            self.log("window opened without the graphics card (Siege is running)")
        threading.Thread(target=self._watch, args=(proc,), name="r6playbook-window-watch", daemon=True).start()

    def _watch(self, proc):
        proc.wait()
        if self.on_exit and proc is self.proc:
            self.on_exit(proc.returncode)

    def _send(self, word: str) -> None:
        try:
            self.proc.stdin.write((word + "\n").encode())
            self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            pass

    def close(self, wait: float = 5.0) -> None:
        with self._lock:
            proc = self.proc
            self.proc = None                # on_exit isn't called for a close the app asked for
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.stdin.write(b"quit\n")
            proc.stdin.flush()
            proc.wait(wait)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            from .service import kill_tree
            kill_tree(proc.pid)             # WebView2's processes too


def default_cmd(url: str, minimized: bool, monitor, no_gpu: bool) -> list[str]:
    from ..paths import cli_cmd
    args = ["window", url]
    if minimized:
        args.append("--minimized")
    if monitor:
        args += ["--monitor", str(monitor)]
    return cli_cmd(*args)


# ---- in the window process -------------------------------------------------------------------

def run(url: str, minimized: bool = False, monitor=None, game_running=None) -> None:
    import webview

    from . import rest
    from .main import window_screen
    if game_running is None:
        from .service import game_running
    win = webview.create_window(TITLE, url, width=1180, height=800, min_size=(760, 520),
                                screen=window_screen(monitor), minimized=minimized)
    state = {"minimized": minimized}

    def on_minimized(*_):
        state["minimized"] = True
        if not game_running():
            rest.set_resting(win, True)

    def on_restored(*_):
        state["minimized"] = False
        rest.set_resting(win, False)

    win.events.minimized += on_minimized
    win.events.restored += on_restored
    win.events.maximized += on_restored

    def commands():                     # the app's words on stdin
        if sys.stdin is None:           # no pipe (started by hand from the windowed exe): the window just stays
            return
        for line in sys.stdin:
            word = line.strip()
            if word == "show":
                rest.set_resting(win, False)
                win.show()
                win.restore()
            elif word == "quit":
                break
        win.destroy()                   # "quit", or the app went away (stdin closed)

    def game_watch():                   # minimized while Siege runs: close, freeing everything
        while True:
            time.sleep(GAME_POLL_S)
            if should_close(state["minimized"], game_running()):
                win.destroy()
                return

    def started():
        threading.Thread(target=commands, name="r6playbook-window-cmds", daemon=True).start()
        threading.Thread(target=game_watch, name="r6playbook-window-game", daemon=True).start()
        if minimized and not game_running():
            rest.set_resting(win, True)

    webview.start(started)
