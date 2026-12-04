"""Where R6 Playbook keeps its files.

DATA: the app's own data (settings, match history, scans, playbook, profile, phone pairings,
stored match reports). %LOCALAPPDATA%\\R6 Playbook on Windows, or R6PLAYBOOK_DATA when set
(the tests set it). Recordings are big and go where Settings says (VIDEOS by default).

Before 1.0 the data lived in out/ inside the code folder. migrate() copies it over once, the
first time the app starts without data of its own, and rewrites the paths the match history
keeps; the old folder is left in place (with a note) as a backup.

The code's own files (models, maps, layouts, r6-dissect.exe) stay next to the code: PACKAGE.
"""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

APP_NAME = "R6 Playbook"
PACKAGE = Path(__file__).resolve().parent
SOURCE_ROOT = PACKAGE.parent                 # the repo (or the installed app folder)
OLD_DATA = SOURCE_ROOT / "out"               # where data lived before 1.0


def _data() -> Path:
    env = os.environ.get("R6PLAYBOOK_DATA")
    if env:
        return Path(env)
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / APP_NAME
    return Path.home() / ".local" / "share" / "r6playbook"


def _videos() -> Path:
    if sys.platform == "win32":
        try:                                  # the user's Videos folder, wherever they moved it
            import ctypes
            import uuid
            buf = ctypes.c_wchar_p()
            # FOLDERID_Videos, as the GUID's bytes in memory order
            fid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("18989B1D-99B5-455B-841C-AB7C74E4DDFC").bytes_le)
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                p = Path(buf.value)
                ctypes.windll.ole32.CoTaskMemFree(buf)
                return p / APP_NAME
        except Exception:                     # noqa: BLE001
            pass
    return Path.home() / "Videos" / APP_NAME


DATA = _data()
VIDEOS = _videos()
FROZEN = bool(getattr(sys, "frozen", False))      # the installed app (PyInstaller)


def _voice() -> bool:
    from importlib.util import find_spec
    try:
        return find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


# Voice recognition (callouts) is in this build. The Overwolf build leaves it out to stay under
# Overwolf's 400 MB (tools/build.py --overwolf): callouts are then off and their sections hidden.
VOICE = _voice()


def cli_cmd(*args: str) -> list[str]:
    """The command line that runs r6playbook.cli with args, from the source tree or the
    installed app (which has no `python -m`: its exe takes "cli" first, r6playbook.launcher)."""
    if FROZEN:
        return [sys.executable, "cli", *args]
    return [sys.executable, "-m", "r6playbook.cli", *args]


def data(*parts: str) -> Path:
    """A path inside DATA."""
    return DATA.joinpath(*parts)


def migrate(old: Path = OLD_DATA, new: Path | None = None, log=print) -> bool:
    """Copy the pre-1.0 data folder (out/) to DATA once. True if it copied."""
    new = Path(new or DATA)
    if not (old / "app_settings.json").exists() or (new / "app_settings.json").exists():
        return False
    if old.resolve() == new.resolve():
        return False
    log(f"moving R6 Playbook's data from {old} to {new}")
    new.mkdir(parents=True, exist_ok=True)
    shutil.copytree(old, new, dirs_exist_ok=True)
    _rewrite_history(new / "history.db", old, new)
    (old / "MOVED.txt").write_text(
        f"R6 Playbook's data moved to {new} on {datetime.now():%Y-%m-%d %H:%M}.\n"
        "This folder is the copy from before the move: the app doesn't use it any more.\n", encoding="utf-8")
    return True


def _rewrite_history(db: Path, old: Path, new: Path) -> None:
    """The history keeps each scan's prefix as a full path: point the ones inside old at new."""
    if not db.exists():
        return
    import sqlite3
    olds = {str(old), str(old.resolve())}
    con = sqlite3.connect(db)
    try:
        rows = con.execute("SELECT id, prefix FROM matches").fetchall()
        for mid, prefix in rows:
            for o in olds:
                if prefix and (prefix == o or prefix.startswith(o + "\\") or prefix.startswith(o + "/")):
                    con.execute("UPDATE matches SET prefix = ? WHERE id = ?", (str(new) + prefix[len(o):], mid))
                    break
        con.commit()
    finally:
        con.close()
