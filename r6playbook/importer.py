"""Import operator loadouts and icons without game footage.

- Loadouts, uniques and operator icons: Ubisoft's official operator pages
  (ubisoft.com/en-us/game/rainbow-six/siege/game-info/operators/<slug>). They are server
  rendered and carry each operator's data (name, side, gadget list, badge icon) in the page.
- Gadget icons: danielwerg/r6data (github, MIT), whose simple gadget glyphs look like the HUD's
  white G-row icons. Its loadout data lags the game (checked 2026-11-24: no Rauora/Skopos/Solid
  Snake, pre-rework uniques, Hibana without her Claymore), so it isn't used for loadouts.

What stays ours:
- Gadget categories and each unique's category (our scoring judgement). A new operator gets
  unique_category null and is listed so the team can set it.
- Operators the source doesn't list are kept, never deleted.
- r6playbook/data/operator_overrides.json, the team's corrections, is applied every time the table
  loads (operators.load), so an import can't undo it.

    r6playbook import-operators                    # show what would change
    r6playbook import-operators --write            # write operators.json
    r6playbook import-operators --write --icons    # and the starter icon templates
"""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from .operators import DATA, slug

UBI = "https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/operators"
R6DATA = "https://raw.githubusercontent.com/danielwerg/r6data/master/src/"
GADGET_ICON_URL = R6DATA + "assets/gadgets/simple/pngs/{}.png"
GADGET_ICON_FILES = {"impact_emp_grenade": "emp_impact_grenade"}   # r6data's file name differs
STARTER_OPS = Path(__file__).parent / "templates" / "operator_icons_starter.npz"
STARTER_GADGETS = Path(__file__).parent / "templates" / "gadgets_starter.npz"
BADGE = 64            # starter operator badges are stored at this size (square, unstretched)


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (r6playbook operator importer)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


# ---- Ubisoft operator pages ------------------------------------------------------------------

def parse_index(html: str) -> list[str]:
    """Operator page slugs from the operators index page."""
    return sorted(set(re.findall(r"/game-info/operators/([a-z0-9-]+)", html)))


def parse_operator_page(html: str, gadget_names: list[str]) -> dict:
    """{'name','side','gadgets','unique','icon','unknown'} from one operator page.
    Gadget titles are matched case-insensitively to our gadget names ('Bulletproof camera',
    'HARD BREACH CHARGE'); any that don't match are returned in 'unknown'."""
    import html as H
    head = re.search(r'"header":\{"operatorName":"([^"]+)".*?"side":(true|false).*?"operatorIcon":\{"url":"([^"]+)"',
                     html, re.S)
    if not head:
        raise ValueError("no operator header in the page (layout changed?)")
    titles = re.findall(r'"title":"([^"]+)","subtitle":(?:null|"[^"]*"),"weaponType":"gadget"', html)
    canon = {g.lower(): g for g in gadget_names}
    gadgets, unknown = [], []
    for g in dict.fromkeys(H.unescape(x) for x in titles):
        (gadgets if g.lower() in canon else unknown).append(canon.get(g.lower(), g))
    # the loadout section: '<h2 ...category__title"><span>Unique Ability</span></h2>' then <p>
    uniq = re.search(r'category__title[^>]*>(?:\s|<[^>]+>)*Unique Ability(?:\s|<[^>]+>)*</h2>.*?<p>([^<]+)</p>',
                     html, re.S)
    return {"name": H.unescape(head.group(1)), "side": "attack" if head.group(2) == "true" else "defense",
            "icon": head.group(3), "gadgets": gadgets, "unknown": unknown,
            "unique": _tidy(H.unescape(uniq.group(1))) if uniq else None}


def _tidy(name: str) -> str:
    """Unique names as the table keeps them: 'E.G.S. Disruptor (Electronic Gear Scanner
    Disruptor)' -> 'E.G.S. Disruptor'; all-caps 'G52-TACTICAL SHIELD' -> 'G52-Tactical Shield'
    (short letter runs like MK or III stay capitals)."""
    name = re.sub(r"\s*\([^)]*\)\s*$", "", name.strip())
    if name.isupper():
        name = re.sub(r"[A-Z]{4,}", lambda m: m.group(0).capitalize(), name)
    return name


def fetch_ubisoft(gadget_names: list[str], log=print, jobs: int = 8) -> dict[str, dict]:
    """{our slug: operator} for every operator on Ubisoft's index page."""
    from concurrent.futures import ThreadPoolExecutor
    pages = parse_index(fetch(UBI).decode("utf-8"))
    log(f"  {len(pages)} operators on the index page")

    def one(page):
        try:
            return page, parse_operator_page(fetch(f"{UBI}/{page}").decode("utf-8"), gadget_names)
        except Exception as e:      # one bad page shouldn't stop the import
            return page, e
    ops = {}
    with ThreadPoolExecutor(jobs) as pool:
        for page, op in pool.map(one, pages):
            if isinstance(op, Exception):
                log(f"  {page}: skipped ({op})")
            else:
                ops[slug(page)] = op
    return ops


# ---- merging into our table ------------------------------------------------------------------

def merge(table: dict, ops: dict[str, dict]) -> tuple[dict, list[str]]:
    """New table and a list of human-readable changes ('+' new operator, '~' changed, '!'
    needs a look, '=' kept). Our names (with accents), categories and operators the source
    doesn't list are kept."""
    table = json.loads(json.dumps(table))       # deep copy
    changes = []
    for key, op in sorted(ops.items()):
        if op["unknown"]:
            changes.append(f"! {op['name']}: gadgets not in our list, left out: {op['unknown']}")
        side = "attackers" if op["side"] == "attack" else "defenders"
        other = "defenders" if side == "attackers" else "attackers"
        if key in table[other]:
            changes.append(f"! {op['name']}: the page says {op['side']}, our table has the other side")
            continue
        cur = table[side].get(key)
        if cur is None:
            name = op["name"].title() if op["name"].isupper() else op["name"]
            table[side][key] = {"name": name, "unique": op["unique"], "unique_category": None,
                                "gadgets": op["gadgets"]}
            changes.append(f"+ {name} ({op['side']}): {', '.join(op['gadgets'])}; unique {op['unique']} "
                           f"(set its unique_category)")
            continue
        if sorted(cur["gadgets"]) != sorted(op["gadgets"]) and op["gadgets"]:
            added = sorted(set(op["gadgets"]) - set(cur["gadgets"]))
            removed = sorted(set(cur["gadgets"]) - set(op["gadgets"]))
            changes.append(f"~ {cur['name']} gadgets: " + ", ".join(
                [f"+{g}" for g in added] + [f"-{g}" for g in removed]))
            cur["gadgets"] = op["gadgets"]
        if op["unique"] and _norm(op["unique"]) != _norm(cur.get("unique") or ""):
            changes.append(f"~ {cur['name']} unique: {cur.get('unique')} -> {op['unique']}")
            cur["unique"] = op["unique"]
    for side in ("attackers", "defenders"):
        missing = sorted(k for k in table[side] if k not in ops)
        if missing:
            changes.append(f"= kept, not on Ubisoft's pages ({side}): {', '.join(missing)}")
    return table, changes


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", slug(s))


def write_table(table: dict, path: Path = DATA) -> None:
    """operators.json in its one-operator-per-line style."""
    def block(d: dict, indent="    ") -> str:
        return ",\n".join(f'{indent}{json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}'
                          for k, v in d.items())
    parts = []
    for k, v in table.items():
        if isinstance(v, dict) and v and all(isinstance(x, dict) for x in v.values()):
            parts.append(f'  {json.dumps(k)}: {{\n{block(dict(sorted(v.items())))}\n  }}')
        else:
            parts.append(f"  {json.dumps(k)}: " + json.dumps(v, ensure_ascii=False, indent=2).replace("\n", "\n  "))
    path.write_text("{\n" + ",\n".join(parts) + "\n}\n", encoding="utf-8")


# ---- starter icon templates ------------------------------------------------------------------

def _decode(data: bytes, bg: int = 40) -> tuple[np.ndarray, np.ndarray | None]:
    """(BGR composited on a dark background, alpha or None)."""
    im = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if im.ndim == 2:
        return cv2.cvtColor(im, cv2.COLOR_GRAY2BGR), None
    if im.shape[2] == 4:
        a = im[..., 3:4] / 255.0
        return (im[..., :3] * a + bg * (1 - a)).astype(np.uint8), im[..., 3]
    return im, None


def fetch_icons(ops: dict[str, dict], gadget_names: list[str], log=print) -> tuple[dict, dict]:
    """Starter operator badges ({slug: BADGE x BADGE BGR}, Ubisoft's badge images: the same
    artwork as the in-game roster) and gadget glyph masks ({name: mask shaped like
    lineup.icon_mask's}, from r6data)."""
    from concurrent.futures import ThreadPoolExecutor
    from .lineup import ICON_SIZE
    badges, glyphs = {}, {}

    def badge(item):
        key, op = item
        try:
            img, _ = _decode(fetch(op["icon"]))
            return key, cv2.resize(img, (BADGE, BADGE), interpolation=cv2.INTER_AREA)
        except Exception as e:      # one missing image shouldn't stop the import
            log(f"  no icon for {op['name']}: {e}")
            return key, None
    with ThreadPoolExecutor(8) as pool:
        for key, img in pool.map(badge, sorted(ops.items())):
            if img is not None:
                badges[key] = img
    for name in gadget_names:
        gslug = name.lower().replace(" ", "_")
        try:
            _, alpha = _decode(fetch(GADGET_ICON_URL.format(GADGET_ICON_FILES.get(gslug, gslug))))
        except Exception as e:
            log(f"  no icon for {name}: {e}")
            continue
        if alpha is None:
            continue
        m = (alpha > 127).astype(np.uint8)
        ys, xs = np.nonzero(m)
        m = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
        glyphs[name] = (cv2.resize(m, ICON_SIZE, interpolation=cv2.INTER_AREA) > 0.5).astype(np.uint8)
    return badges, glyphs


def save_icons(badges: dict, glyphs: dict) -> None:
    np.savez_compressed(STARTER_OPS, **badges)
    np.savez_compressed(STARTER_GADGETS, **glyphs)


def run(write: bool = False, icons: bool = False, log=print) -> list[str]:
    table = json.loads(DATA.read_text(encoding="utf-8"))
    gadget_names = list(table["gadgets"]) + list(table["defender_gadgets"])
    log("reading Ubisoft's operator pages...")
    ops = fetch_ubisoft(gadget_names, log)
    new, changes = merge(table, ops)
    for c in changes:
        log(c)
    if not any(c[0] in "+~" for c in changes):
        log("operators.json already matches Ubisoft's pages")
    if write:
        write_table(new)
        log(f"-> {DATA} (team corrections in {DATA.parent.name}/operator_overrides.json still apply on top)")
    if icons:
        badges, glyphs = fetch_icons(ops, gadget_names, log)
        save_icons(badges, glyphs)
        log(f"{len(badges)} starter operator icons -> {STARTER_OPS.name}, "
            f"{len(glyphs)} gadget icons -> {STARTER_GADGETS.name}")
    return changes
