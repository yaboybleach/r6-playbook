"""Snap noisy OCR reads of the room callout to the real room names of a map.

Room lists live in r6playbook/maps/<map>.txt (one in-game callout per line, e.g. "1F Kitchen").
They are learned from footage with tools/learn_callouts.py, because community callout lists
use nicknames rather than the exact names the game prints.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

MAP_DIR = Path(__file__).parent / "maps"

# Map pool (timesaver.gg maps list, Nov 2026). The file name of a room list is the name
# lower-cased without spaces ("Club House" on screen -> clubhouse).
MAP_NAMES = ["Bank", "Border", "Calypso Casino", "Chalet", "Close Quarter", "Clubhouse", "Coastline",
             "Consulate", "Emerald Plains", "Favela", "Fortress", "Hereford Base", "House",
             "Kafe Dostoyevsky", "Kanal", "Lair", "Nighthaven Labs", "Oregon", "Outback",
             "Presidential Plane", "Skyscraper", "Stadium Alpha", "Stadium Bravo", "Theme Park",
             "Tower", "Villa", "Yacht"]


def map_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def match_map_name(raw: str) -> str | None:
    """Map slug for an OCR read of the map name on the operator-select screen."""
    r = map_slug(raw or "")
    if len(r) < 3:
        return None
    score, slug = max((SequenceMatcher(None, r, map_slug(n)).ratio(), map_slug(n)) for n in MAP_NAMES)
    return slug if score >= 0.8 else None
MIN_SCORE = 0.82
AMBIGUOUS_MARGIN = 0.05

# Floor prefixes as the game prints them, and how OCR tends to garble them.
_PREFIX_FIXES = [
    (r"^(?:[1IlT|!]F|1E)\b", "1F"),
    (r"^(?:[2Z]F)\b", "2F"),
    (r"^(?:3F)\b", "3F"),
    (r"^(?:E\s?XT|[EFB]XT|EAT|EKT|XT)\b", "EXT"),
    (r"^(?:B81|8[1lI]|B[lI|])\b", "B1"),
]
PREFIX_RE = re.compile(r"^(?:B\d?|1F|2F|3F|EXT|ROOF)\b")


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
    return sorted(p.stem for p in MAP_DIR.glob("*.txt") if not p.stem.startswith("_"))


# ---- word-level spelling (used when learning new room names) ------------------------------
WORD_SCORE = 0.8


@lru_cache(maxsize=1)
def load_words() -> dict[str, str]:
    """Known room-name words, lower-case -> written form. From maps/_words.txt plus every
    word of every room list."""
    words: dict[str, str] = {}
    sources = [MAP_DIR / "_words.txt"] + [MAP_DIR / f"{m}.txt" for m in available_maps()]
    for p in sources:
        if not p.exists():
            continue
        for ln in p.read_text(encoding="utf-8").splitlines():
            for w in re.findall(r"[A-Za-z0-9']+", ln.split("#", 1)[0]):
                words.setdefault(w.lower(), w)
    return words


def correct_word(tok: str, words: dict[str, str] | None = None) -> tuple[str, bool]:
    """(word, known). A known word comes back in its written form; an unknown one is
    replaced by the closest known word if it's close enough ("Kennets" -> "Kennels"),
    otherwise returned unchanged with known=False."""
    words = load_words() if words is None else words
    low = tok.lower()
    if low in words:
        return words[low], True
    if len(low) < 3:
        return tok, False
    best, score = None, 0.0
    for w in words:
        if abs(len(w) - len(low)) <= 2:
            s = SequenceMatcher(None, low, w).ratio()
            if s > score:
                best, score = w, s
    return (words[best], True) if best and score >= WORD_SCORE else (tok, False)


def consensus(reads: dict[str, int] | list[str]) -> tuple[str, bool]:
    """Build one name from several reads of the same callout by voting word by word.

    Each read is cleaned and split into words; reads with the most common word count vote,
    position by position, after each word is spell-corrected against the dictionary. Returns
    (name, confirmed): confirmed is False when any chosen word isn't a known word, i.e. the
    name needs a human look before it goes into a room list."""
    counts = reads if isinstance(reads, dict) else {r: 1 for r in reads}
    toks = {}
    words = load_words()
    for raw, n in counts.items():
        t = clean(raw).split()
        # OCR often adds a short junk word at the end ("EXT Trash on", "EXT Trash A")
        keep = 2 if PREFIX_RE.match(t[0] if t else "") else 1  # never strip down to a bare prefix
        while len(t) > keep and len(t[-1]) <= 3 and t[-1].lower() not in words:
            t.pop()
        if t:
            toks[tuple(t)] = toks.get(tuple(t), 0) + n
    if not toks:
        return "", False
    lengths: dict[int, int] = {}
    for t, n in toks.items():
        lengths[len(t)] = lengths.get(len(t), 0) + n
    size = max(lengths, key=lambda k: (lengths[k], k))
    out, confirmed = [], True
    for i in range(size):
        raw_votes: dict[str, int] = {}
        votes: dict[tuple[str, bool], int] = {}
        for t, n in toks.items():
            if len(t) != size:
                continue
            tok = t[i]
            raw_votes[tok] = raw_votes.get(tok, 0) + n
            cand = (tok, True) if (i == 0 and PREFIX_RE.match(tok)) else correct_word(tok)
            votes[cand] = votes.get(cand, 0) + n
        # If most reads spell this word the same way, trust them even when the dictionary
        # doesn't know the word: correcting it would turn a real but unlisted word into a
        # different real one ("Billiards" -> "Pillar", "Motel" -> "Model"). Flag it instead.
        # Only for a spelling that's capitalised (room names are Title Case; garbled reads
        # usually aren't: "reunge", "vommand") and that at least 5 reads agree on.
        top, top_n = max(raw_votes.items(), key=lambda kv: kv[1])
        if (top_n >= 5 and top_n * 2 >= sum(raw_votes.values()) and len(top) >= 4
                and top[0].isupper() and top.lower() not in words
                and not (i == 0 and PREFIX_RE.match(top))):
            out.append(top)
            confirmed = False
            continue
        # otherwise vote on spell-corrected words: a known word beats an unknown one,
        # then more votes wins
        (word, known), _ = max(votes.items(), key=lambda kv: (kv[0][1], kv[1]))
        out.append(word)
        confirmed &= known
    if len(out) == 1 and PREFIX_RE.match(out[0]):
        return out[0], False  # a floor prefix alone isn't a room
    return " ".join(out), confirmed


def match(raw: str, rooms) -> tuple[str | None, float]:
    """Best room for a read, or (None, score) when nothing is close enough. Cached: a match
    repeats the same few reads thousands of times."""
    if not raw or not rooms:
        return None, 0.0
    return _match(raw, tuple(rooms))


@lru_cache(maxsize=50000)
def _match(raw: str, rooms: tuple[str, ...]) -> tuple[str | None, float]:
    # rank by the junk-tolerant score (rounded so near-ties count as ties), then by how well
    # the whole read matches, so "1F Kitchen Entrance" beats "1F Kitchen" for that read
    ranked = sorted(((round(similarity(raw, n), 2), full_similarity(raw, n), n) for n in rooms),
                    reverse=True)
    score, full, name = ranked[0]
    if score < MIN_SCORE:
        return None, score
    # Ambiguous: a second room is about as close on both scores ("EXT Easter Roof" is 0.89 to
    # "EXT Western Roof" and 0.87 to "EXT Eastern Subroof"). Better no callout than a wrong one;
    # neighbouring frames usually read it cleanly.
    if len(ranked) > 1:
        s2, f2, _ = ranked[1]
        if s2 >= score - AMBIGUOUS_MARGIN and f2 >= full - AMBIGUOUS_MARGIN:
            return None, score
    return name, score


def best_of(reads: list[str], rooms) -> tuple[str | None, float]:
    """Several reads of the same frame (different preprocessing): keep the best match."""
    results = [match(r, rooms) for r in reads if r]
    return max(results, key=lambda x: x[1]) if results else (None, 0.0)


def resolve_rows(rows: list[dict], map_name: str | None = None) -> str | None:
    """Fill each row's 'callout' from its raw reads ('callout_raw', '|'-separated).

    With a room list (given map, or the auto-detected one) a read becomes the matching room
    name, or '' when nothing matches. Without one, a cleaned read is kept only if it starts
    with a floor prefix, which drops most junk. Returns the map used."""
    all_reads = [x for r in rows if not r.get("lineup") for x in (r.get("callout_raw") or "").split("|") if x]
    if map_name is None:
        # the operator-select screen names the map; trust it over room-name votes
        seen = [r["map_name"] for r in rows if r.get("map_name")]
        if seen:
            map_name = max(set(seen), key=seen.count)
    if map_name is None:
        map_name, _ = detect_map(all_reads)
    rooms = load_rooms(map_name) if map_name else ()
    for r in rows:
        # the lineup screen prints the round's objective ("2F Party Room / 2F Office") where
        # the callout reader looks; it's not where the player is
        reads = [] if r.get("lineup") else [x for x in (r.get("callout_raw") or "").split("|") if x]
        if rooms:
            name, score = best_of(reads, rooms)
            r["callout"], r["callout_score"] = name or "", round(score, 2)
        else:
            cleaned = [clean(x) for x in reads]
            r["callout"] = next((c for c in cleaned if PREFIX_RE.match(c) and len(c) > 5), "")
    return map_name


def round_sites(rows: list[dict], map_name: str | None) -> dict[int, tuple[str, ...]]:
    """Round -> the bomb site's two rooms, from the objective bar of the lineup screen before
    it. Defense only: on attack the bar shows each player's spawn, never two rooms in that
    spot. The bar shows the team's current location vote, so the last site read in each
    screen counts (seen at least twice, so one misread frame can't win). Like the lineup, the
    screen shows between rounds, so it belongs to the next round that starts."""
    from .lineup import EPISODE_GAP
    rooms = load_rooms(map_name) if map_name else ()
    if not rooms:
        return {}
    episodes: list[tuple[float, list[tuple[str, str]]]] = []
    last = None
    for r in rows:
        obj = r.get("objective") or ""
        if not obj.strip("|"):
            continue
        if last is None or r["video_s"] - last > EPISODE_GAP:
            episodes.append((r["video_s"], []))
        last = r["video_s"]
        names = [match(raw, rooms)[0] for raw in obj.split("|")[:2]]
        if len(names) == 2 and all(names) and names[0] != names[1]:   # a bomb site is two rooms
            episodes[-1][1].append(tuple(names))
    starts: dict[int, float] = {}
    for r in rows:
        if r.get("round"):
            starts.setdefault(r["round"], r["video_s"])
    out: dict[int, tuple[str, ...]] = {}
    for t0, sites in episodes:
        final = next((s for s in reversed(sites) if sites.count(s) >= 2), None)
        later = [rnd for rnd, s in starts.items() if s >= t0 - 1]
        if final and later:
            out[min(later, key=lambda k: starts[k])] = final
    return out


def detect_map(reads: list[str], maps: list[str] | None = None) -> tuple[str | None, dict[str, int]]:
    """The map whose room list matches the most reads."""
    def same_floor(read, room):
        # for picking the map, a read that clearly names a floor must match a room on that
        # floor ("B Server Room" isn't Kanal's "2F Server Room": that picked the wrong map
        # once). Not used for rooms within a known map: there OCR floor misreads are common
        # and the cross-floor match is usually right.
        fl = PREFIX_RE.match(clean(read))
        return not fl or room.split(" ", 1)[0] == fl.group(0)
    votes = {}
    for m in (maps or available_maps()):
        rooms = load_rooms(m)
        votes[m] = sum(1 for r in reads if (n := match(r, rooms)[0]) is not None and same_floor(r, n))
    if not votes or max(votes.values()) == 0:
        return None, votes
    return max(votes, key=votes.get), votes
