"""`r6playbook app`: one program for the recorder, the reports and the tips.

- A background service (r6playbook.app.service): the recorder, scans, settings.
- A local page on http://localhost:8766 (r6playbook.app.server), shown in a native window
  (pywebview, which uses Windows' built-in WebView2) that runs in its own process
  (r6playbook.app.window), so closing it frees all of its memory and graphics.
- A tray icon (pystray): grey when idle, blue while waiting for Siege, red while recording.
  Closing the window keeps the app in the tray; Quit there finishes any recording first.

The window is a normal app window: nothing is drawn over the game.
"""
from __future__ import annotations

import threading

from . import service as svc
from .server import make_server

TITLE = "R6 Playbook"
COLOURS = {"off": (138, 146, 156), "starting": (61, 90, 128), "waiting": (61, 90, 128),
           "recording": (200, 85, 61), "finishing": (200, 150, 61)}
TRAY_TEXT = {"off": f"{TITLE}: recorder off", "starting": f"{TITLE}: starting", "waiting": f"{TITLE}: waiting for Siege",
             "recording": f"{TITLE}: recording", "finishing": f"{TITLE}: saving the recording"}


def icon_image(state: str, unread: int = 0):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=COLOURS.get(state, COLOURS["off"]) + (255,))
    d.ellipse((22, 22, 42, 42), fill=(255, 255, 255, 255) if state == "recording" else (255, 255, 255, 140))
    if unread:                          # new team messages: an orange dot
        d.ellipse((40, 0, 64, 24), fill=(255, 160, 70, 255), outline=(11, 13, 16, 255), width=3)
    return img


def window_screen(number):
    """pywebview's screen for monitor `number` (numbered like the recorder's: 1 = main, then left
    to right), None for the default or a monitor that isn't there any more."""
    if not number:
        return None
    try:
        import webview
        from ..capture import displays
        ordered = sorted(displays.outputs(), key=lambda o: (not o.primary, o.left, o.top))
        o = ordered[int(number) - 1]
        return next((s for s in webview.screens if (s.x, s.y) == (o.left, o.top)), None)
    except Exception:                   # noqa: BLE001 - fall back to the main monitor
        return None


def window_options(settings: dict, tray: bool) -> dict:
    """How the window opens: on which monitor, and normal / minimized / not at all (in the tray)."""
    start = settings.get("window_start") or "normal"
    if start == "tray" and not tray:    # no tray icon to open it from: show it minimized instead
        start = "minimized"
    return {"monitor": settings.get("window_monitor"), "minimized": start == "minimized", "hidden": start == "tray"}


ALREADY_RUNNING = 3                     # exit code: another copy has the app (the desktop shell says so)


def run(port: int = 8766, window: bool = True, tray: bool = True, service: svc.Service | None = None,
        headless: bool = False, parent_pid: int | None = None, token: str | None = None,
        recorder: bool = True, gep_import: bool = True) -> int:
    """The app. headless: the helper of the desktop shell (desktop/, ow-electron), which owns the
    window, tray and notifications; see r6playbook.app.shell. recorder False: the shell records
    (Overwolf's recorder), so this app's own recorder doesn't start by itself or by its hotkey.
    Returns an exit code."""
    from .confine import confine_children
    from .single import Instance
    from .window import WindowProcess
    if headless:
        window = tray = False
    instance = Instance()
    if not instance.acquire():          # already running: show that copy's window instead of a second app
        if headless:
            print(f"{TITLE} is already running: quit it first", flush=True)
            return ALREADY_RUNNING
        if instance.show_running():
            print(f"{TITLE} is already running: showing its window", flush=True)
        else:
            print(f"{TITLE} is already running (look for its icon in the tray)", flush=True)
        return ALREADY_RUNNING          # (cmd_app ends with os._exit: unflushed output would be lost)
    if not confine_children():          # from here on, nothing the app starts can outlive it
        print("note: couldn't tie child processes to the app; scans are still stopped on Quit")
    if service is None:
        from ..paths import migrate
        try:
            migrate()                   # data from before 1.0 (out/ in the code folder): copied once
        except OSError as e:
            print(f"couldn't move the old data folder: {e}")
        service = svc.Service()
    shell = None
    if headless:                        # the desktop shell shows windows and notifications: set up
        from .shell import Shell        # before the server answers, so its first call finds it
        shell = Shell()
        service.shell = shell
        service.shell_records = not recorder        # Overwolf's recorder, in the shell
        service.gep_import = gep_import             # False: the shell builds matches from game events
        service.open_window = lambda: shell.emit("show")
        service.open_caller = lambda: shell.emit("caller")
        service.notify_fn = lambda title, text: shell.emit("notify", title=title, text=text)
    srv = make_server(service, port, token=token)
    url = f"http://localhost:{port}/"
    instance.publish(port, srv.token)
    print(f"{TITLE}: {url}")
    if service.settings.get("watch") and recorder:
        service.start_recorder(now=False)

    def first_sync():                   # scans made while the app was closed, scans left unfinished
        try:
            service.fix_recordings()    # Overwolf recordings the player can't seek yet (r6playbook.remux)
        except Exception as e:          # noqa: BLE001 - never stops the start
            service._log(f"recordings: {type(e).__name__}: {e}")
        n = service.sync_history()
        if n:
            service._log(f"added {n} scanned match{'es' if n != 1 else ''} to your matches")
        k = service.resume_scans()
        if k:
            service._log(f"{k} recording{'s' if k != 1 else ''} still to scan: queued")
        if service.gpu_status()["stale"] and not service._game_running():     # new install or version
            try:
                service.gpu_recheck()
            except (OSError, ValueError) as e:
                service._log(f"graphics card check: {e}")
    threading.Thread(target=first_sync, name="r6playbook-sync", daemon=True).start()
    service.watch_replays()             # Siege's match replays: every finished match, recorded or not
    service.watch_messages()            # team messages: the unread count and notifications
    if not headless:                    # the Overwolf app updates through Overwolf (Appstore only)
        service.watch_updates()         # a newer signed release in the team folder: fetched and checked
    if service.settings.get("phone") and not headless:   # phone access over Tailscale (not on Overwolf)
        service.phone.apply(True, service.settings.get("phone_port") or 8767)
        if service.phone.error:
            print(f"phone access: {service.phone.error}")

    quitting = threading.Event()
    service.quit_fn = lambda: threading.Thread(target=quit_app, name="r6playbook-quit", daemon=True).start()
    win = None
    caller_win = None
    icon = None
    hk = None
    if headless and parent_pid:         # the shell gone (crashed, killed): don't carry on alone
        from .shell import watch_parent
        watch_parent(parent_pid, service.quit_fn)

    def quit_app(*_):
        if quitting.is_set():
            return
        quitting.set()
        if shell is not None:
            shell.emit("quit")          # the shell knows this exit is meant (an update's hand-over too)
        print("quitting: finishing any recording first")
        service.stop_watching_replays()
        service.stop_watching_messages()
        service.stop_watching_updates()
        service.phone.stop()
        if hk is not None:
            hk.stop()
        service.stop_recorder(wait=120)
        n = service.stop_scans()
        if n:
            print(f"stopped {n} scan{'s' if n != 1 else ''}; it runs again next time the app starts")
        if icon is not None:
            icon.stop()
        if win is not None:
            win.close()
        if caller_win is not None:
            caller_win.close()
        srv.shutdown()
        instance.release()

    def show(*_):
        if win is not None:
            win.url, win.monitor = url, service.settings.get("window_monitor")
            win.open()
        elif shell is not None:
            shell.emit("show")

    def open_caller(*_):
        if caller_win is not None:
            caller_win.open()
        elif shell is not None:
            shell.emit("caller")

    def tray_call(slot):
        try:
            c = service.caller_call(n=slot, source="tray")
            if icon is not None and not service._game_running() and getattr(icon, "HAS_NOTIFICATION", True):
                icon.notify(f"{c['play']} ({c['side']})", "Play called")
        except (ValueError, OSError) as e:
            service._log(f"call: {e}")

    if tray:
        import pystray

        def call_menu():                # rebuilt with the menu (on each change): the slots follow your stars
            try:
                v = service.caller_view()
            except Exception as e:      # noqa: BLE001 - a menu that can't be built mustn't break the tray
                return [pystray.MenuItem(f"Can't list plays: {type(e).__name__}", None, enabled=False)]
            side = v["side"]
            items = [pystray.MenuItem("Attack", lambda *_: service.caller_side("attack"), radio=True,
                                      checked=lambda i: service.settings.get("caller_side", "attack") == "attack"),
                     pystray.MenuItem("Defense", lambda *_: service.caller_side("defense"), radio=True,
                                      checked=lambda i: service.settings.get("caller_side") == "defense"),
                     pystray.Menu.SEPARATOR]
            slots = v["slots"][side]
            if not slots:
                items.append(pystray.MenuItem("Star plays in the Playbook to list them here", None, enabled=False))
            for p in slots:
                items.append(pystray.MenuItem(f"{p['n']}  {p['name']}", (lambda n: lambda *_: tray_call(n))(p["n"])))
            if v["last"]:
                items += [pystray.Menu.SEPARATOR,
                          pystray.MenuItem(f"Take back: {v['last']['play']}", lambda *_: service.caller_undo())]
            items += [pystray.Menu.SEPARATOR, pystray.MenuItem("Open the play caller", open_caller, visible=window)]
            return items

        def rec_on(item):
            return service.running

        icon = pystray.Icon("r6playbook", icon_image(service.state), TRAY_TEXT.get(service.state, TITLE), menu=pystray.Menu(
            pystray.MenuItem(f"Open {TITLE}", show, default=True, visible=window),
            pystray.MenuItem("Call play", pystray.Menu(call_menu)),
            pystray.MenuItem("Watch for Siege", lambda *_: service.start_recorder(now=False), enabled=lambda i: not service.running),
            pystray.MenuItem("Record now", lambda *_: service.start_recorder(now=True), enabled=lambda i: not service.running),
            pystray.MenuItem("Stop recording", lambda *_: service.stop_recorder(), enabled=rec_on),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", quit_app)))

        def update_icon():
            icon.icon = icon_image(service.state, service.unread_messages)
            n = service.unread_messages
            saving = service.state == "recording" and (service.info or {}).get("saving")
            icon.title = (f"{TITLE}: match over, saving it" if saving else TRAY_TEXT.get(service.state, TITLE)) \
                + (f" · {n} new message{'s' if n != 1 else ''}" if n else "")
            icon.update_menu()
        service.listeners.append(update_icon)
        icon.run_detached()

        def notify(title, text):
            if getattr(icon, "HAS_NOTIFICATION", True):
                icon.notify(text, title)
        service.notify_fn = notify

    if window:
        opts = window_options(service.settings, tray)

        def window_closed(code):        # closed by the user, or by itself (minimized while Siege runs)
            if not tray and not quitting.is_set():
                quit_app()              # no tray to come back to: closing the window quits
        win = WindowProcess(url, opts["monitor"], game_running=service._game_running, on_exit=window_closed,
                            log=service._log)
        service.open_window = lambda: win.open()        # a second start asks for the window (r6playbook.app.single)
        caller_win = WindowProcess(url + "?view=caller", None, game_running=service._game_running, log=service._log,
                                   kind="caller")
        service.open_caller = lambda: caller_win.open()
        if not opts["hidden"]:
            win.open(minimized=opts["minimized"])

    def on_key(name):                   # a hotkey (r6playbook.app.hotkeys); a tone says it worked
        from .hotkeys import beep
        vol = service.settings.get("sound_volume", 35)
        sound = (lambda k: beep(k, vol)) if service.settings.get("call_sound", True) else (lambda k: None)
        if name == "record":
            sound(service.record_toggle())
        elif name == "match":
            r = service.mark_match("toggle")
            sound({"start": "on", "end": "off"}.get(r, "error"))
        elif name == "window":
            show()
        elif name == "caller":
            open_caller()
        elif name == "scan":
            r = service.scan_toggle()
            sound({"stopped": "off", "started": "on"}.get(r, "error"))
        elif name == "side":
            sound(service.caller_side())
        elif name == "undo":
            sound("back" if service.caller_undo() else "error")
        elif name.startswith("slot"):
            try:
                service.caller_call(n=int(name[4:]), source="hotkey")
                sound("ok")
            except (ValueError, OSError) as e:
                service._log(f"call: {e}")
                sound("error")

    from .hotkeys import Hotkeys
    hk = Hotkeys(on_key, numpad_on=service.numpad_wanted, log=service._log)
    hk.start(service.hotkey_bindings())
    service.hotkeys = hk
    try:
        quitting.wait()
    except KeyboardInterrupt:
        quit_app()
