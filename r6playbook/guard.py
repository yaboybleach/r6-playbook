"""Hard block: detecting players (operators, enemies) in the game view runs on recordings only,
never while playing.

Spotting players on screen during a match is what ESP cheats do, so the live tool must never
do it, not even by accident after a later change. Three layers:
  1. `r6playbook live` marks the process as live (enter_live), and sets R6PLAYBOOK_LIVE=1 so any
     program it starts is live too.
  2. Player detection (r6playbook.players) has one way in, which calls require_recording(): it
     refuses in a live process, and it only takes a recording file, never a screen frame.
  3. tests/test_guard.py fails if the live code, or anything it imports from r6playbook (cli,
     pipeline, reader...), ever imports the player detection, even inside a function. So a
     player-detection command goes in its own entry point (a tools/ script), not in cli.py.
HUD reading (your own health, ammo, pop-ups...) isn't affected: it's your own screen info.
"""
from __future__ import annotations

import os
from pathlib import Path

LIVE_ENV = "R6PLAYBOOK_LIVE"
_live = False


class LiveModeError(RuntimeError):
    """Player detection was asked for while live, or for something that isn't a recording."""


def enter_live() -> None:
    """Mark this process (and programs it starts) as live. There is no way back: a live
    process stays live."""
    global _live
    _live = True
    os.environ[LIVE_ENV] = "1"


def is_live() -> bool:
    return _live or os.environ.get(LIVE_ENV) == "1"


def require_recording(path) -> Path:
    """The only door to player detection: a recording file, in a process that isn't live."""
    if is_live():
        raise LiveModeError("player detection is blocked while r6playbook live is running: it only reads recordings "
                            "after the match")
    if not isinstance(path, (str, Path)):
        raise LiveModeError("player detection only takes a recording file, not frames")
    p = Path(path)
    if not p.is_file():
        raise LiveModeError(f"player detection only reads recording files: {p} isn't one")
    return p
