"""The installed app's entry point ("R6 Playbook.exe", built by tools/build.py).

    R6 Playbook.exe                 the app (window and tray)
    R6 Playbook.exe cli scan ...    the command line (r6playbook.cli): the app starts its scans this way
    R6 Playbook.exe --version

In the source tree the same things are `r6playbook app` and `python -m r6playbook.cli ...`.
"""
from __future__ import annotations

import multiprocessing
import sys


def main(argv: list[str] | None = None) -> int:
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
