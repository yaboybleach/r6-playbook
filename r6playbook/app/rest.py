"""The window rests while nobody's looking at it (r6playbook.app.main).

The app's window is a WebView2 (Edge) browser. Minimized, it still counts as visible to
WebView2, so the page keeps drawing and its timers keep running on the same graphics card as
Siege. Hidden in the tray, it stays in memory. Resting tells WebView2 the window can't be seen
(it stops drawing and slows the page's timers right down), asks it to use as little memory as it
can, and suspends the page (its timers stop until the window is shown again). Showing the window
undoes all of that; the page picks up where it was.

Everything here is best effort: if WebView2 or pywebview change, the app works as before.
"""
from __future__ import annotations


def webview2(win):
    """The window's WebView2 control (WinForms), or None (another platform, not created yet)."""
    form = getattr(win, "native", None)
    return getattr(form, "webview", None) if form is not None else None


def set_resting(win, resting: bool, log=print) -> bool:
    """Rest (True) or wake (False) the window's browser. False when it couldn't."""
    form = getattr(win, "native", None)
    wv = webview2(win)
    if form is None or wv is None:
        return False

    def apply():
        try:
            core = wv.CoreWebView2
            if core is None:
                return
            from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level
            wv.Visible = not resting                 # WebView2 follows the control: not drawn while resting
            core.MemoryUsageTargetLevel = Level.Low if resting else Level.Normal
            if resting:
                core.TrySuspendAsync()               # wakes by itself when the control is visible again
        except Exception as e:                       # noqa: BLE001 - best effort
            log(f"window {'rest' if resting else 'wake'}: {type(e).__name__}: {e}")

    try:
        from System import Action
        form.Invoke(Action(apply))                   # WinForms: on the window's own thread
        return True
    except Exception as e:                           # noqa: BLE001
        log(f"window {'rest' if resting else 'wake'}: {type(e).__name__}: {e}")
        return False


def attach(win, start_hidden: bool, log=print) -> None:
    """Rest when the window is minimized (or opens minimized / in the tray), wake when it's
    restored or maximized. The tray's show and hide call set_resting themselves."""
    win.events.minimized += lambda *_: set_resting(win, True, log)
    win.events.restored += lambda *_: set_resting(win, False, log)
    win.events.maximized += lambda *_: set_resting(win, False, log)
    if start_hidden:
        win.events.loaded += lambda *_: set_resting(win, True, log)
