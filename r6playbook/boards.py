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

Blueprints: your own map pictures, one per floor, imported in bulk (<data>/blueprints, with an
index.json). A new board on a map starts with its blueprints as floors; an old one can take them
with "Use blueprints". A board names a blueprint's file like its own screenshots, and the file is
copied next to the board when it's saved, so a team board carries it to the squad.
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


def save(folder: Path, board: dict, by: str | None = None, images_from=None) -> dict:
    """Write a (cleaned) board. images_from: the folder the board was read from (or several, such
    as the blueprints), so another editor's screenshots and your blueprints come along."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    srcs = images_from if isinstance(images_from, (list, tuple)) else [images_from]
    for fl in board["floors"]:
        if not fl["image"] or (folder / fl["image"]).exists():
            continue
        for d in srcs:
            if d and Path(d) != folder and (Path(d) / fl["image"]).is_file():
                shutil.copy2(Path(d) / fl["image"], folder / fl["image"])
                break
    board = {**board, "updated": _now(), "by": by}
    f = folder / f"{key(board['play_id'], board['map'])}.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(board, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)
    return board


def _store_image(folder: Path, stem: str, data_url: str, max_w: int = IMAGE_W) -> dict:
    """A picture sent by the page (a data: URL), resized to max_w wide at most and kept as JPEG
    named <stem>_<random>.jpg. Returns {image, w, h}."""
    from PIL import Image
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
    if img.width > max_w:
        img = img.resize((max_w, round(img.height * max_w / img.width)), Image.LANCZOS)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{stem[:140]}_{secrets.token_hex(3)}.jpg"
    img.save(folder / name, "JPEG", quality=88, optimize=True)
    return {"image": name, "w": img.width, "h": img.height}


def save_image(folder: Path, play_id: str, map_name: str | None, floor_id: str, data_url: str) -> dict:
    """A screenshot for one floor (a data: URL from the page): resized to IMAGE_W wide at most and
    kept as JPEG. Returns {image, w, h}."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,12}", floor_id or ""):
        raise BoardError("no such floor")
    return _store_image(folder, f"{key(play_id, map_name)}__{floor_id}", data_url)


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


# --- blueprints: your own map pictures, imported in bulk --------------------------------------------
BLUEPRINT_W = 2560
BP_INDEX = "index.json"
FLOOR_ORDER = ("Basement", "1F", "2F", "3F", "Roof")
_FLOOR_WORDS = [                        # (the name's leftover words, floor)
    (r"(b|bsmt|basement|cellar|underground|-1|b1|0f|minus 1)", "Basement"),
    (r"(1|1f|1st|f1|first|ground|ground floor|floor 1|1st floor|first floor|level 1|l1|gf)", "1F"),
    (r"(2|2f|2nd|f2|second|floor 2|2nd floor|second floor|level 2|l2)", "2F"),
    (r"(3|3f|3rd|f3|third|floor 3|3rd floor|third floor|level 3|l3)", "3F"),
    (r"(r|roof|rooftop|roofs)", "Roof"),
]
MAP_ALIASES = {"kafe": "Kafe Dostoyevsky", "cafe": "Kafe Dostoyevsky", "casino": "Calypso Casino",
               "nighthaven": "Nighthaven Labs", "hereford": "Hereford Base", "plane": "Presidential Plane",
               "bartlett": "Bartlett University", "emerald": "Emerald Plains"}


def map_names() -> list[str]:
    from .replays import MAP_IDS
    return sorted(set(MAP_IDS.values()))


def _letters(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def floor_name(words: str) -> str | None:
    """A floor from what's left of a file name: '2nd floor' -> 2F, 'bsmt' -> Basement."""
    w = " ".join(re.sub(r"[_.]+|(?<!\S)-(?!\d)|-(?=\s)", " ", words).lower().split())
    if not w:
        return None
    for pat, name in _FLOOR_WORDS:
        if re.fullmatch(pat, w):
            return name
    return " ".join(x.upper() if re.search(r"\d", x) else x.capitalize() for x in w.split())[:20]


# Each map's floors from the bottom up, for blueprint packs numbered 1, 2, 3... instead of named
# ("r6-maps-oregon-blueprint-4.jpg" is Oregon's 3F). A pack whose count doesn't fit is left to you.
MAP_FLOORS = {
    "Bank": ("Basement", "1F", "2F", "Roof"), "Border": ("1F", "2F", "Roof"),
    "Calypso Casino": ("Basement", "1F", "2F", "Roof"), "Chalet": ("Basement", "1F", "2F", "Roof"),
    "Clubhouse": ("Basement", "1F", "2F", "Roof"), "Coastline": ("1F", "2F", "Roof"),
    "Consulate": ("Basement", "1F", "2F", "Roof"), "Fortress": ("1F", "2F", "Roof"),
    "Kafe Dostoyevsky": ("1F", "2F", "3F", "Roof"), "Nighthaven Labs": ("Basement", "1F", "2F", "Roof"),
    "Oregon": ("Basement", "1F", "2F", "3F", "Roof"), "Outback": ("1F", "2F", "Roof"),
    "Skyscraper": ("1F", "2F", "Roof"), "Theme Park": ("1F", "2F", "Roof"),
    "Villa": ("Basement", "1F", "2F", "Roof"),
}
_NOISE = {"r6", "r6s", "rainbow", "six", "siege", "rainbowsix", "maps", "map", "blueprint", "blueprints",
          "floorplan", "floorplans", "layout", "layouts", "y11"}
_NUMBERED = re.compile(r"(?:^|[\s_.-])(?:blueprint|bp|floorplan|map|layout)s?[\s_.-]*(\d{1,2})$", re.I)


def junk_file(path: str) -> bool:
    """macOS leftovers in zip files (__MACOSX, ._name) and other hidden files."""
    parts = [p for p in re.split(r"[\\/]", str(path or "")) if p]
    return not parts or any(p == "__MACOSX" for p in parts) or parts[-1].startswith(".")


def match_name(path: str, maps: list[str] | None = None) -> dict:
    """{map, floor, index} from a file's name and the folders above it: 'Bank 2F.png',
    'bank_basement.jpg', 'Bank/1st floor.png', 'Kafe - Roof.webp', 'R6S_Maps_CalypsoCasino_1F.png'.
    A numbered pack ('r6-maps-border-blueprint-2.jpg') gives index 2 and no floor: match_names sets
    the floor from the map's floors. map or floor is None when the name doesn't say."""
    maps = maps or map_names()
    parts = [p for p in re.split(r"[\\/]", str(path or "")) if p]
    if not parts:
        return {"map": None, "floor": None, "index": None}
    stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", parts[-1])
    num = _NUMBERED.search(stem)
    index = int(num.group(1)) if num else None
    if num:
        stem = stem[:num.start()]
    by_slug = {_letters(m): m for m in maps}
    by_slug.update({k: v for k, v in MAP_ALIASES.items() if v in maps})
    slugs = sorted(by_slug, key=len, reverse=True)           # longest first: "stadiumbravo" before "stadium"

    def words_of(text: str) -> list[str]:
        ws = [w for w in re.split(r"[\s_.]+|\s*-\s*", text.strip()) if w]
        return [w for w in ws if w.lower() not in _NOISE]

    def lead(text: str):
        """(map, the rest of text) when text starts with a map's name (after R6S, Maps...)."""
        words = words_of(text)
        for n in range(len(words), 0, -1):                   # the most words that still name a map
            if _letters("".join(words[:n])) in by_slug:
                return by_slug[_letters("".join(words[:n]))], " ".join(words[n:])
        s = _letters("".join(words))
        for sl in slugs:                                       # "bank2f": the letters run together
            if s.startswith(sl) and len(s) > len(sl):
                return by_slug[sl], s[len(sl):]
        return None, text
    m, rest = lead(stem)
    if m is None:                                              # the map in a folder: Bank/2F.png
        for folder in reversed(parts[:-1]):
            fm, frest = lead(folder)
            if fm and not frest.strip():
                m, rest = fm, stem
                break
    if index is not None:
        return {"map": m, "floor": None, "index": index}
    return {"map": m, "floor": floor_name(" ".join(words_of(rest)) if m else rest), "index": None}


def match_names(names: list[str], maps: list[str] | None = None) -> list[dict]:
    """match_name for a whole import, skipping junk files: a numbered pack gets its floors from
    MAP_FLOORS when the pack's highest number is the map's floor count."""
    maps = maps or map_names()
    out = [{"name": n, **match_name(n, maps)} for n in names if not junk_file(n)]
    top: dict = {}
    for r in out:
        if r["map"] and r["index"]:
            top[r["map"]] = max(top.get(r["map"], 0), r["index"])
    for r in out:
        fl = MAP_FLOORS.get(r["map"] or "")
        if r["index"] and fl and top.get(r["map"]) == len(fl) and 1 <= r["index"] <= len(fl):
            r["floor"] = fl[r["index"] - 1]
    return out


def _floor_rank(name: str) -> tuple:
    return (FLOOR_ORDER.index(name) if name in FLOOR_ORDER else len(FLOOR_ORDER), name.lower())


def bp_load(folder: Path) -> dict:
    """{map: {floor: {image, w, h}}}"""
    try:
        d = json.loads((Path(folder) / BP_INDEX).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _bp_write(folder: Path, d: dict) -> None:
    Path(folder).mkdir(parents=True, exist_ok=True)
    f = Path(folder) / BP_INDEX
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def blueprints(folder: Path, map_name: str | None) -> list[dict]:
    """[{name, image, w, h}] for one map, floors in order (Basement, 1F, 2F, 3F, Roof, others)."""
    floors = bp_load(folder).get(map_name or "") or {}
    return [{"name": n, **floors[n]} for n in sorted(floors, key=_floor_rank)]


def bp_add(folder: Path, map_name: str, floor: str, data_url: str) -> dict:
    """Add (or replace) one floor's blueprint. Returns {map, floor, image, w, h, replaced}."""
    if map_name not in map_names():
        raise BoardError(f"no such map: {map_name}")
    floor = _txt(floor, 20)
    if not floor:
        raise BoardError("which floor?")
    folder = Path(folder)
    r = _store_image(folder, "bp_" + key(map_name, floor), data_url, BLUEPRINT_W)
    d = bp_load(folder)
    old = (d.get(map_name) or {}).get(floor)
    d.setdefault(map_name, {})[floor] = r
    _bp_write(folder, d)
    if old and old.get("image") != r["image"]:
        (folder / old["image"]).unlink(missing_ok=True)    # boards that used it kept their own copy
    return {"map": map_name, "floor": floor, **r, "replaced": bool(old)}


def bp_remove(folder: Path, map_name: str, floor: str | None = None) -> None:
    """Remove one floor's blueprint, or (floor None) all of a map's."""
    folder = Path(folder)
    d = bp_load(folder)
    floors = d.get(map_name) or {}
    for n in [floor] if floor else list(floors):
        o = floors.pop(n, None)
        if o:
            (folder / o["image"]).unlink(missing_ok=True)
    if not floors:
        d.pop(map_name, None)
    _bp_write(folder, d)


def from_blueprints(play_id: str, map_name: str | None, bps: list[dict]) -> dict:
    """A new board whose floors are the map's blueprints."""
    b = empty(play_id, map_name)
    if bps:
        b["floors"] = [{"id": f"f{i + 1}", "name": x["name"], "image": x["image"], "w": x["w"], "h": x["h"]}
                       for i, x in enumerate(bps[:MAX_FLOORS])]
    return b
