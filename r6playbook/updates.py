"""Updates for the beta: new installers go into the team's shared Drive folder, not GitHub (the
players don't need accounts). tools/build.py puts each release in <team folder>/Releases:

    R6PlaybookSetup-1.0.0b2.exe       the installer (run it over the old version: data stays)
    r6playbook-1.0.0b2-source.zip     the source code of that version (the AGPL: whoever gets the
                                      app can get its source)
    latest.json                       {"version", "installer", "source", "notes", "date",
                                       "size", "sha256", "signature"}

The updater (r6playbook.app.service runs it in the background):
1. check(): latest.json names a newer version, and its signature is good. The signature is
   Ed25519 over the rest of latest.json, made by `tools/build.py` with a private key that stays
   on the publisher's PC (tools/release_key.py). The public key is in the app
   (r6playbook/data/release_key.pub). Anyone else who can write to the Drive folder can't make
   a latest.json the app accepts, and the installer's SHA-256 is in the signed part.
2. prepare(): copies the installer out of Drive into <data>/updates (this also makes Drive
   download it, when Drive streams files on demand), checks its size and SHA-256, and only
   then names it .exe. The app does this only while Siege isn't running.
3. install(): starts the installer silently (/SILENT, relaunching the app when it's done), out
   of the app's process job so it outlives the app; the app then quits the normal way (any
   recording is finished first). Inno Setup waits for the app to close, updates it, keeps the
   data, and starts the new version.
Nothing installs without a click on "Install now".
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import __version__

RELEASES = "Releases"
PUBLIC_KEY = Path(__file__).resolve().parent / "data" / "release_key.pub"
SIGNED = ("version", "installer", "source", "notes", "date", "size", "sha256")
CHUNK = 4 * 1024 * 1024
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


class UpdateError(RuntimeError):
    pass


def version_key(v: str) -> tuple:
    """'1.0.0b1' < '1.0.0b2' < '1.0.0rc1' < '1.0.0' < '1.0.1'."""
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:(a|b|rc)(\d+))?", (v or "").strip())
    if not m:
        return (-1,)
    major, minor, patch, pre, n = m.groups()
    rank = {"a": 0, "b": 1, "rc": 2, None: 3}[pre]
    return (int(major), int(minor), int(patch), rank, int(n or 0))


# ---- signatures ------------------------------------------------------------------------------

def signed_bytes(latest: dict) -> bytes:
    """What the signature covers: the signed fields, in one fixed form."""
    return json.dumps({k: latest.get(k) for k in SIGNED}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode()


def sign(latest: dict, private_pem: bytes) -> str:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    key = load_pem_private_key(private_pem, password=None)
    return base64.b64encode(key.sign(signed_bytes(latest))).decode()


def verify(latest: dict, public_pem: bytes | None = None) -> bool:
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.serialization import load_pem_public_key
        key = load_pem_public_key(public_pem if public_pem is not None else PUBLIC_KEY.read_bytes())
        key.verify(base64.b64decode(str(latest.get("signature") or "")), signed_bytes(latest))
        return True
    except (InvalidSignature, OSError, ValueError, TypeError):
        return False


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


# ---- 1. is there a newer version? ---------------------------------------------------------------

def check(team_folder: Path | None, current: str = __version__, public_pem: bytes | None = None) -> dict:
    """{"current", "available": newer version or None, "installer", "folder", "notes", "latest",
    "error"}. A newer latest.json whose signature doesn't check out is refused (error says so)."""
    out = {"current": current, "available": None, "installer": None, "folder": None, "notes": "", "latest": None,
           "error": None}
    if not team_folder:
        return out
    folder = Path(team_folder) / RELEASES
    try:
        latest = json.loads((folder / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if not isinstance(latest, dict):
        return out
    v = str(latest.get("version") or "")
    name = Path(str(latest.get("installer") or "")).name          # a file in Releases, nothing else
    inst = folder / name
    if version_key(v) <= version_key(current) or not name:
        return out
    if not verify(latest, public_pem):
        out["error"] = f"the update to {v} isn't signed by the app's publisher: it was ignored"
        return out
    if inst.is_file():
        out.update(available=v, installer=str(inst), folder=str(folder), notes=str(latest.get("notes") or "")[:500],
                   latest=latest)
    return out


# ---- 2. copy it out of Drive and check it --------------------------------------------------------

def prepared_path(latest: dict, updates_dir: Path) -> Path:
    return Path(updates_dir) / Path(str(latest["installer"])).name


def is_prepared(latest: dict, updates_dir: Path) -> bool:
    p = prepared_path(latest, updates_dir)
    try:
        return p.is_file() and p.stat().st_size == int(latest["size"])
    except (OSError, KeyError, TypeError, ValueError):
        return False


def prepare(installer: Path, latest: dict, updates_dir: Path, progress=None, should_stop=None, pause=0.0) -> Path:
    """Copy the installer to updates_dir and check it against the signed size and SHA-256.
    progress(done_bytes, total); should_stop() True pauses it (it starts over next time).
    Returns the checked copy. Older copies are deleted."""
    updates_dir = Path(updates_dir)
    updates_dir.mkdir(parents=True, exist_ok=True)
    dest = prepared_path(latest, updates_dir)
    if is_prepared(latest, updates_dir):
        return dest
    total = int(latest["size"])
    part = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    done = 0
    try:
        with open(installer, "rb") as src, open(part, "wb") as out:
            for block in iter(lambda: src.read(CHUNK), b""):
                if should_stop and should_stop():
                    raise UpdateError("paused")
                out.write(block)
                h.update(block)
                done += len(block)
                if progress:
                    progress(done, total)
                if pause:
                    time.sleep(pause)               # gentle on the disk and Drive
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    if done != total or h.hexdigest() != str(latest.get("sha256") or "").lower():
        part.unlink(missing_ok=True)
        raise UpdateError("the installer doesn't match the signed release (still syncing, or changed): "
                          "it'll be tried again later")
    os.replace(part, dest)
    for old in updates_dir.glob("*.exe"):           # finished with
        if old != dest:
            old.unlink(missing_ok=True)
    return dest


# ---- 3. hand over to the installer ---------------------------------------------------------------

def install_cmd(installer: Path, log: Path) -> list[str]:
    """The silent update: no questions, the app restarted at the end (/RELAUNCH=1, the installer's
    script)."""
    return [str(installer), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1", f"/LOG={log}"]


def install(installer: Path, latest: dict, updates_dir: Path, popen=subprocess.Popen) -> subprocess.Popen:
    """Check the copy once more and start it, outside the app's process job so it keeps running
    after the app quits. The caller quits the app next."""
    installer = Path(installer)
    if not installer.is_file() or sha256(installer) != str(latest.get("sha256") or "").lower():
        raise UpdateError("the downloaded update doesn't match the signed release: it'll be fetched again")
    flags = 0
    if sys.platform == "win32":
        flags = CREATE_BREAKAWAY_FROM_JOB | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    return popen(install_cmd(installer, Path(updates_dir) / "install.log"), creationflags=flags, close_fds=True,
                 cwd=str(installer.parent))
