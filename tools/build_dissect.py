"""Build the replay decoder (r6playbook/bin/r6-dissect.exe) from source.

r6-dissect (MIT, github.com/redraskal/r6-dissect) reads Siege's .rec files; the ImAAhmad fork
reads Y11 replays. This clones the fork at a pinned commit, applies r6playbook's fixes
(tools/r6-dissect.patch: a crash on a player missing from the list, and the same output on
every run: Go's random map order decided which player a kill was credited to), and builds it.
Needs Go (go.dev) and git.

    python tools/build_dissect.py                 # clones into ../r6-dissect
    python tools/build_dissect.py --src <folder>  # an existing clone

The built program only reads replay files: it makes no network calls (the operator-list
download in dissect/genops.go is a code generator, excluded from the build).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/ImAAhmad/r6-dissect"
COMMIT = "a0c4ca9"                        # "Add Y11S3 map ID for Outback" + Noor (2026-11-25)
PATCH = ROOT / "tools" / "r6-dissect.patch"
OUT = ROOT / "r6playbook" / "bin" / "r6-dissect.exe"


def run(cmd, cwd=None):
    print(">", " ".join(str(c) for c in cmd))
    subprocess.run([str(c) for c in cmd], cwd=cwd, check=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(ROOT.parent / "r6-dissect"))
    ap.add_argument("--go", default=shutil.which("go") or "go")
    a = ap.parse_args(argv)
    src = Path(a.src)
    if not (src / "go.mod").exists():
        run(["git", "clone", REPO, src])
    run(["git", "checkout", "-q", COMMIT, "--", "."], cwd=src)          # back to the pinned source
    run(["git", "apply", PATCH], cwd=src)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    run([a.go, "build", "-trimpath", "-o", OUT, "."], cwd=src)
    print(f"built {OUT}")


if __name__ == "__main__":
    sys.exit(main())
