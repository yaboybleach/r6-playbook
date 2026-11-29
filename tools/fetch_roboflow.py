"""Download a public Roboflow Universe dataset in YOLO format, for pretraining the player model.

The API key is read from the ROBOFLOW_API_KEY environment variable (a free Roboflow account's key,
from roboflow.com -> Settings -> API Keys); it's never written anywhere.

    python tools/fetch_roboflow.py w-work/yolo-siegev2-3heix
    python tools/fetch_roboflow.py w-work/yolo-siegev2-3heix --version 2 --out datasets/public

Prints the project's licence, classes and versions first; --info stops there.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

API = "https://api.roboflow.com"


def get(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "r6playbook-dataset-fetch"}),
                                timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def safe_extract(zf: zipfile.ZipFile, dest: Path) -> int:
    """Unzip, refusing any entry that would land outside dest."""
    dest = dest.resolve()
    n = 0
    for m in zf.infolist():
        target = (dest / m.filename).resolve()
        if dest != target and dest not in target.parents:
            raise SystemExit(f"refusing unsafe path in the zip: {m.filename}")
        zf.extract(m, dest)
        n += 1
    return n


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("project", help="workspace/project, as in the Universe URL")
    ap.add_argument("--version", type=int, help="dataset version (default: the newest)")
    ap.add_argument("--format", default="yolov8")
    ap.add_argument("--out", default="datasets/public")
    ap.add_argument("--info", action="store_true", help="only show the project's details")
    a = ap.parse_args(argv)

    key = os.environ.get("ROBOFLOW_API_KEY")
    if not key and sys.platform == "win32":     # set with setx: open programs don't see it until restarted
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = winreg.QueryValueEx(k, "ROBOFLOW_API_KEY")[0]
        except OSError:
            pass
    if not key:
        raise SystemExit("set ROBOFLOW_API_KEY first (roboflow.com -> Settings -> API Keys)")
    q = "?" + urllib.parse.urlencode({"api_key": key})
    ws, proj = a.project.strip("/").split("/")[:2]

    info = get(f"{API}/{ws}/{proj}{q}")
    p = info.get("project", {})
    versions = sorted(int(str(v["id"]).rsplit("/", 1)[-1]) for v in info.get("versions", []))
    print(f"project:  {p.get('name')} ({ws}/{proj})")
    print(f"licence:  {p.get('license') or 'not stated'}")
    print(f"images:   {p.get('images')}")
    print(f"classes:  {json.dumps(p.get('classes'))}")
    print(f"versions: {versions}")
    if a.info:
        return
    if not versions:
        raise SystemExit("no versions to download")
    ver = a.version or versions[-1]

    for _ in range(60):                         # Roboflow may need to build the export first
        e = get(f"{API}/{ws}/{proj}/{ver}/{a.format}{q}")
        link = (e.get("export") or {}).get("link")
        if link:
            break
        print("waiting for Roboflow to prepare the export...", file=sys.stderr)
        time.sleep(5)
    else:
        raise SystemExit("the export wasn't ready after 5 minutes")

    dest = Path(a.out) / f"{proj}-v{ver}"
    dest.mkdir(parents=True, exist_ok=False)    # a new, empty folder for downloaded data
    zpath = dest.with_suffix(".zip")
    print(f"downloading version {ver} -> {zpath}")
    urllib.request.urlretrieve(link, zpath)
    with zipfile.ZipFile(zpath) as zf:
        n = safe_extract(zf, dest)
    zpath.unlink()
    imgs = sum(1 for _ in dest.rglob("*") if _.suffix.lower() in (".jpg", ".jpeg", ".png"))
    print(f"{n} files, {imgs} images -> {dest}")


if __name__ == "__main__":
    main()
