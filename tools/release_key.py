"""The release signing key (r6playbook.updates): made once, on the publisher's PC.

    python tools/release_key.py            # make the key (refuses if there is one)
    python tools/release_key.py --check    # the private key matches the public key in the app

The private key goes to %USERPROFILE%\\.r6playbook\\release_key.pem (or R6PLAYBOOK_RELEASE_KEY):
never in the code folder, never in Drive, never in git. Back it up somewhere safe (a password
manager, a USB stick). The public key goes to r6playbook/data/release_key.pub, into the app.

Lose the private key and the apps out there can't take another update from the updater: each
player would have to install one new version by hand (with the new public key in it).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "r6playbook" / "data" / "release_key.pub"


def private_path() -> Path:
    env = os.environ.get("R6PLAYBOOK_RELEASE_KEY")
    return Path(env) if env else Path.home() / ".r6playbook" / "release_key.pem"


def public_of(private_pem: bytes) -> bytes:
    from cryptography.hazmat.primitives import serialization
    key = serialization.load_pem_private_key(private_pem, password=None)
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def same_key(private_pem: bytes, public_pem: bytes) -> bool:
    """The public key file matches the private key (line endings don't matter: git may change them)."""
    def norm(b: bytes) -> bytes:
        return b.replace(bytes([13, 10]), bytes([10])).strip()
    return norm(public_of(private_pem)) == norm(public_pem)


def make(private: Path, public: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if private.exists():
        raise SystemExit(f"there's a key already ({private}): a new one would stop every installed app "
                         "taking updates. Keep it.")
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    private.parent.mkdir(parents=True, exist_ok=True)
    private.write_bytes(pem)
    public.write_bytes(public_of(pem))
    print(f"private key: {private}\n  back it up somewhere safe; never put it in Drive or git")
    print(f"public key:  {public} (goes into the app)")


def check(private: Path, public: Path) -> bool:
    if not private.exists():
        print(f"no private key at {private}: run python tools/release_key.py")
        return False
    if not public.exists() or not same_key(private.read_bytes(), public.read_bytes()):
        print(f"the private key doesn't match {public}")
        return False
    print("the release key matches the app's public key")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        sys.exit(0 if check(private_path(), PUBLIC) else 1)
    make(private_path(), PUBLIC)


if __name__ == "__main__":
    main()
