import sys

from r6playbook import launcher
from r6playbook.paths import DATA


def test_windowed_exe_prints_to_the_log(monkeypatch):
    """No console (the windowed exe): output goes to <data>/logs/app.log, not an error dialog."""
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    launcher._log_output()
    try:
        print("hello from the test", file=sys.stderr)
        assert "hello from the test" in (DATA / "logs" / "app.log").read_text(encoding="utf-8")
    finally:
        sys.stderr.close()
