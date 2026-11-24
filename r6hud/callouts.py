"""Snap noisy OCR reads of the room callout to the real room names of a map.

Room lists live in r6hud/maps/<map>.txt (one in-game callout per line, e.g. "1F Kitchen").
They are learned from footage with tools/learn_callouts.py, because community callout lists
use nicknames rather than the exact names the game prints.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

MAP_DIR = Path(__file__).parent / "maps"
MIN_SCORE = 0.82

# Floor prefixes as the game prints them, and how OCR tends to garble them.
_PREFIX_FIXES = [
    (r"^(?:[1IlT|!]F|1E)\b", "1F"),
    (r"^(?:[2Z]F)\b", "2F"),
    (r"^(?:3F)\b", "3F"),
    (r"^(?:E\s?XT|[EFB]XT|EAT|EKT|XT)\b", "EXT"),
]
PREFIX_RE = re.compile(r"^(?:B|1F|2F|3F|EXT|ROOF)\b")


def clean(raw: str) -> str:
    """Drop junk before the floor prefix, fix garbled prefixes, tidy spaces."""
    s = re.sub(r"[^A-Za-z0-9' ]", " ", raw or "")
    s = re.sub(r"\s+", " ", s).strip()
    toks = s.split(" ")
    # skip up to two short junk tokens in front of a prefix-like token ("a EXT Kennels")
    for i in range(min(3, len(toks))):
        cand = " ".join(toks[i:])
        fixed = _fix_prefix(cand)
        if PREFIX_RE.match(fixed):
            return fixed
    return _fix_prefix(s)


def _fix_prefix(s: str) -> str:
    for pat, rep in _PREFIX_FIXES:
        s2 = re.sub(pat, rep, s)
        if s2 != s:
            return s2
    return s


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def full_similarity(a: str, b: str) -> float:
    """Whole-string similarity (0..1) of two callouts after cleaning."""
    x, y = _norm(clean(a)), _norm(clean(b))
    return SequenceMatcher(None, x, y).ratio() if x and y else 0.0


def similarity(raw: str, name: str) -> float:
    """Similarity of an OCR read to a room name, tolerant of junk after the name
    ("EXT Kennels agi"). Because that tolerance also lets a short name match the start of
    a longer one ("1F Kitchen" in "1F Kitchen Entrance"), match() breaks ties with
    full_similarity."""
    r, n = _norm(clean(raw)), _norm(name)
    if not r or not n:
        return 0.0
    best = SequenceMatcher(None, r, n).ratio()
    for k in range(max(1, len(n) - 2), min(len(r), len(n) + 2) + 1):
        best = max(best, SequenceMatcher(None, r[:k], n).ratio())
    return best


@lru_cache(maxsize=None)
def load_rooms(map_name: str) -> tuple[str, ...]:
    p = MAP_DIR / f"{map_name}.txt"
    if not p.exists():
        return ()
    lines = (ln.split("#", 1)[0].strip() for ln in p.read_text(encoding="utf-8").splitlines())
    return tuple(ln for ln in lines if ln)


def available_maps() -> list[str]:
    return sorted(p.stem for p in MAP_DIR.glob("*.txt"))


def match(raw: str, rooms) -> tuple[str | None, float]:
    """Best room for a read, or (None, score) when nothing is close enough."""
    if not raw or not rooms:
        return None, 0.0
    # rank by the junk-tolerant score (rounded so near-ties count as ties), then by how well
    # the whole read matches, so "1F Kitchen Entrance" beats "1F Kitchen" for that read
    score, _, name = max((round(similarity(raw, n), 2), full_similarity(raw, n), n) for n in rooms)
    return (name, score) if score >= MIN_SCORE else (None, score)


def best_of(reads: list[str], rooms) -> tuple[str | None, float]:
    """Several reads of the same frame (different preprocessing): keep the best match."""
    results = [match(r, rooms) for r in reads if r]
    return max(results, key=lambda x: x[1]) if results else (None, 0.0)


def resolve_rows(rows: list[dict], map_name: str | None = None) -> str | None:
    """Fill each row's 'callout' from its raw reads ('callout_raw', '|'-separated).

    With a room list (given map, or the auto-detected one) a read becomes the matching room
    name, or '' when nothing matches. Without one, a cleaned read is kept only if it starts
    with a floor prefix, which drops most junk. Returns the map used."""
    all_reads = [x for r in rows for x in (r.get("callout_raw") or "").split("|") if x]
    if map_name is None:
        map_name, _ = detect_map(all_reads)
    rooms = load_rooms(map_name) if map_name else ()
    for r in rows:
        reads = [x for x in (r.get("callout_raw") or "").split("|") if x]
        if rooms:
            name, score = best_of(reads, rooms)
            r["callout"], r["callout_score"] = name or "", round(score, 2)
        else:
            cleaned = [clean(x) for x in reads]
            r["callout"] = next((c for c in cleaned if PREFIX_RE.match(c) and len(c) > 5), "")
    return map_name


def detect_map(reads: list[str], maps: list[str] | None = None) -> tuple[str | None, dict[str, int]]:
    """The map whose room list matches the most reads."""
    votes = {m: sum(match(r, load_rooms(m))[0] is not None for r in reads)
             for m in (maps or available_maps())}
    if not votes or max(votes.values()) == 0:
        return None, votes
    return max(votes, key=votes.get), votes
