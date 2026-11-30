import subprocess
import sys
import time

from r6playbook.app import window


def test_no_gpu_only_while_siege_runs():
    env = window.browser_env(True, {"PATH": "x"})
    assert "--disable-gpu" in env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"]
    assert "ElasticOverscroll" in env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"]     # pywebview's flag kept
    assert "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS" not in window.browser_env(False, env)


def test_closes_itself_only_minimized_with_siege_running():
    assert window.should_close(True, True)
    assert not window.should_close(False, True) and not window.should_close(True, False)


def _fake(script):
    """A stand-in window process: a Python one-liner reading the app's words on stdin."""
    return lambda url, minimized, monitor, no_gpu: [sys.executable, "-c", script]


ECHO = ("import sys,os\n"
        "print('gpu-off' if os.environ.get('WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS') else 'gpu-on', flush=True)\n"
        "for l in sys.stdin:\n"
        "    if l.strip()=='quit': break\n")


def test_window_process_opens_once_shows_and_closes():
    exits = []
    w = window.WindowProcess("http://x/", game_running=lambda: True, on_exit=exits.append,
                             cmd=_fake(ECHO), log=lambda *_: None)
    w.open()
    first = w.proc
    assert w.alive()
    w.open()                                              # already open: "show", not a second process
    assert w.proc is first
    w.close()
    assert first.poll() is not None and not w.alive()
    time.sleep(0.2)
    assert exits == []                                    # a close the app asked for isn't "the user closed it"


def test_window_closed_by_itself_is_reported():
    exits = []
    w = window.WindowProcess("http://x/", on_exit=exits.append, cmd=_fake("pass"), log=lambda *_: None)
    w.open()
    w.proc.wait(10)
    for _ in range(50):
        if exits:
            break
        time.sleep(0.05)
    assert exits == [0]
    w.open()                                              # opens again from the tray: a new process
    assert w.alive() or w.proc.poll() is not None
    w.close()


def test_window_geometry_is_kept(tmp_path):
    from r6playbook.app import window as w
    p = tmp_path / "window.json"
    screens = [(0, 0, 2560, 1440)]
    assert w.load_geometry(p, None, screens) is None                                   # nothing saved
    w.save_geometry(p, {"x": 100, "y": 50, "width": 1300, "height": 900, "maximized": False}, None)
    assert w.load_geometry(p, None, screens) == {"x": 100, "y": 50, "width": 1300, "height": 900, "maximized": False}
    assert w.load_geometry(p, 2, screens) is None                                      # monitor setting changed
    w.save_geometry(p, {"x": 3000, "y": 50, "width": 1300, "height": 900}, None)       # on a monitor that's gone
    assert w.load_geometry(p, None, screens) is None
    assert w.load_geometry(p, None, screens + [(2560, 0, 1920, 1080)])["x"] == 3000
    w.save_geometry(p, {"x": 10, "y": 10, "width": 200, "height": 100}, None)          # too small: the minimum
    g = w.load_geometry(p, None, screens)
    assert (g["width"], g["height"]) == (w.MIN_W, w.MIN_H)
    p.write_text("not json")
    assert w.load_geometry(p, None, screens) is None
