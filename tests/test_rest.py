from r6playbook.app import rest


class Ev:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, f):
        self.handlers.append(f)
        return self


class Win:
    native = None

    class events:
        pass


def test_rest_is_harmless_without_webview2():
    """Another platform, or the window not made yet: nothing happens, nothing breaks."""
    w = Win()
    assert rest.set_resting(w, True) is False and rest.webview2(w) is None


def test_attach_listens_for_minimize_and_restore():
    w = Win()
    for e in ("minimized", "restored", "maximized", "loaded"):
        setattr(w.events, e, Ev())
    rest.attach(w, start_hidden=True)
    assert all(len(getattr(w.events, e).handlers) == 1 for e in ("minimized", "restored", "maximized", "loaded"))
