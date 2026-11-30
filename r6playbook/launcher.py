"""The installed app's entry point ("R6 Playbook.exe", built by tools/build.py).

    R6 Playbook.exe                 the app (window and tray)
    R6 Playbook.exe cli scan ...    the command line (r6playbook.cli): the app starts its scans this way
    R6 Playbook.exe --version

In the source tree the same things are `r6playbook app` and `python -m r6playbook.cli ...`.
"""
from __future__ import annotations

import multiprocessing
import sys


def _log_output() -> None:
    """The windowed exe has no console: sys.stdout and sys.stderr are None, and anything printed
    (an error's traceback above all) would crash with "'NoneType' object has no attribute
    'write'" in an error dialog. Send them to <data>/logs/app.log instead. Child processes (the
    recorder's video) come through here too."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        from r6playbook.paths import DATA
        logs = DATA / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        f = open(logs / "app.log", "a", encoding="utf-8", buffering=1, errors="replace")
    except OSError:
        import os
        f = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def main(argv: list[str] | None = None) -> int:
    _log_output()
    multiprocessing.freeze_support()          # the recorder's video process starts from this exe too
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--version"]:
        from r6playbook import __version__
        print(__version__)
        return 0
    from r6playbook import cli
    if argv[:1] == ["cli"]:
        return cli.main(argv[1:]) or 0
    return cli.main(["app", *argv]) or 0


if __name__ == "__main__":
    sys.exit(main())
