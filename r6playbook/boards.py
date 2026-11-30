"""Strat boards: a drawing for a play on one map, step by step, over your own screenshots.

A board belongs to a play on a map (plays can fit any map; the screenshots can't). It has floors
(tabs, each with a screenshot you took in the game: the app never ships the game's map art),
steps (prep, set, hit, plant...) and items drawn on a floor for a step: operator paths, operator
markers, drones, breaches, smokes, holds, notes and freehand lines. Points are stored as fractions
of the screenshot (0-1), so they stay put at any size.

Where boards live:
- your own plays: <data>/boards/<key>.json and the screenshots beside it;
- team plays ("t-..."): the IGL's or a backup's own player folder in the team folder
  (<team>/<player>/boards/), like the team plays themselves (r6playbook.teamplay); every app reads
  all the editors' folders and the newest board wins. Everyone else sees it, read-only.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path

KINDS = ("path", "op", "drone", "breach", "smoke", "hold", "note", "draw")
MAX_FLOORS, MAX_STEPS, MAX_ITEMS, MAX_POINTS = 6, 12, 400, 400
MAX_IMAGE_BYTES = 15_000_000
IMAGE_W = 1920
_IMG = re.compile(r"^[A-Za-z0-9_-]{1,160}\.jpg$")


class BoardError(ValueError):
    pass


def key(play_id: str, map_name: str | None) -> str:
    raw = f"{play_id}__{map_name or 'any'}"
    return re.sub(r"[^A-Za-z0-9_-]", "_", raw)[:120]


def empty(play_id: str, map_name: str | None) -> dict:
    return {"play_id": play_id, "map": map_name or "", "floors": [{"id": "f1", "name": "1F", "image": None}],
            "steps": [{"id": "s1", "title": "Prep", "text": ""}], "items": [], "updated": None, "by": None}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _txt(v, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


def clean(board: dict, play_id: str, map_name: str | None) -> dict:
    """A board as sent by the page, checked: sizes, kinds, points between 0 and 1."""
    if not isinstance(board, dict):
        raise BoardError("not a board")
    floors = []
    for f in (board.get("floors") or [])[:MAX_FLOORS]:
        fid = _txt(f.get("id"), 12)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,12}", fid or "") or any(x["id"] == fid for x in floors):
            continue
        img = f.get("image")
        floors.append({"id": fid, "name": _txt(f.get("name"), 20) or fid,
                       "image": img if isinstance(img, str) and _IMG.match(img) else None,
                       "w": int(f.get("w") or 0) or None, "h": int(f.get("h") or 0) or None})
    if not floors:
        floors = empty(play_id, map_name)["floors"]
    steps = []
    for s in (board.get("steps") or [])[:MAX_STEPS]:
        sid = _txt(s.get("id"), 12)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,12}", sid or "") or any(x["id"] == sid for x in steps):
            continue
        steps.append({"id": sid, "title": _txt(s.get("title"), 40), "text": str(s.get("text") or "").strip()[:300]})
    if not steps:
        steps = empty(play_id, map_name)["steps"]
    fids, sids = {f["id"] for f in floors}, {s["id"] for s in steps}
    items = []
    for it in (board.get("items") or [])[:MAX_ITEMS]:
        if not isinstance(it, dict) or it.get("kind") not in KINDS or it.get("floor") not in fids:
            continue
        pts = []
        for p in (it.get("pts") or [])[:MAX_POINTS]:
            try:
                x, y = float(p[0]), float(p[1])
            except (TypeError, ValueError, IndexError):
                continue
            pts.append([round(min(1.0, max(0.0, x)), 4), round(min(1.0, max(0.0, y)), 4)])
        if not pts or (it["kind"] in ("path", "draw") and len(pts) < 2):
            continue
        items.append({"id": _txt(it.get("id"), 16) or secrets.token_hex(4), "kind": it["kind"], "floor": it["floor"],
                      "step": it.get("step") if it.get("step") in sids else None, "pts": pts,
                      "label": _txt(it.get("label"), 30)})
    return {"play_id": play_id, "map": map_name or "", "floors": floors, "steps": steps, "items": items}


def load(folder: Path, play_id: str, map_name: str | None) -> dict | None:
    f = Path(folder) / f"{key(play_id, map_name)}.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def save(folder: Path, board: dict, by: str | None = None, images_from: Path | None = None) -> dict:
    """Write a (cleaned) board. images_from: the folder the board was read from, so another
    editor's screenshots come along when you save their board into your own folder."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if images_from and Path(images_from) != folder:
        for fl in board["floors"]:
            src = Path(images_from) / (fl["image"] or "")
            if fl["image"] and src.is_file() and not (folder / fl["image"]).exists():
                shutil.copy2(src, folder / fl["image"])
    board = {**board, "updated": _now(), "by": by}
    f = folder / f"{key(board['play_id'], board['map'])}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(board, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)
    return board


def save_image(folder: Path, play_id: str, map_name: str | None, floor_id: str, data_url: str) -> dict:
    """A screenshot for one floor (a data: URL from the page): resized to IMAGE_W wide at most and
    kept as JPEG. Returns {image, w, h}."""
    from PIL import Image
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,12}", floor_id or ""):
        raise BoardError("no such floor")
    m = re.match(r"^data:image/(png|jpeg|jpg|webp|bmp);base64,(.+)$", data_url or "", re.S)
    if not m:
        raise BoardError("that isn't a picture (PNG, JPEG, WebP or BMP)")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except (binascii.Error, ValueError) as e:
        raise BoardError("the picture couldn't be read") from e
    if len(raw) > MAX_IMAGE_BYTES:
        raise BoardError("the picture is too big (15 MB at most)")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception as e:                      # noqa: BLE001  (any decoder error)
        raise BoardError("the picture couldn't be read") from e
    img = img.convert("RGB")
    if img.width > IMAGE_W:
        img = img.resize((IMAGE_W, round(img.height * IMAGE_W / img.width)), Image.LANCZOS)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{key(play_id, map_name)}__{floor_id}_{secrets.token_hex(3)}.jpg"
    img.save(folder / name, "JPEG", quality=85, optimize=True)
    return {"image": name, "w": img.width, "h": img.height}


def image_file(folder: Path, name: str) -> Path | None:
    if not isinstance(name, str) or not _IMG.match(name):
        return None
    f = Path(folder) / name
    return f if f.is_file() else None


def team_board(folder: Path | None, editor_dirs: list[Path], play_id: str, map_name: str | None):
    """(board, the folder it was read from): the newest of the editors' copies, or (None, None)."""
    best, where = None, None
    for d in editor_dirs:
        b = load(d, play_id, map_name)
        if b and (best is None or (b.get("updated") or "") > (best.get("updated") or "")):
            best, where = b, d
    return best, where


def has_board(dirs: list[Path], play_id: str, map_name: str | None) -> bool:
    k = f"{key(play_id, map_name)}.json"
    return any((Path(d) / k).is_file() for d in dirs)
