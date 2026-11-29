"""Strategy calls in the player's own words: round plans and decisions, as opposed to enemy info
("Ash in Bar"), which r6playbook.audio's callout parser reads.

A plan needs an intent (a family of plan words) and, for most kinds, a sign that it's an
instruction or a decision: let's / we should / you guys / I'm gonna / an imperative at the start.
Precision first: a phrase that's only maybe a plan is left out (it's talk), because a wrong
strategy tip is worse than none. Rules, no model; checked against the player's own labels
(datasets/phrases/labels.json, tools/eval_strategy.py).

Kinds (the labelling set, docs/phrase_labelling.md): pick / ban, site / hit, setup / hold,
tempo, rotate / retake, plant / defuse, utility, role, together / numbers.

    parse_strategy("Do a garage hold.")  ->  {"kind": "setup / hold", "who": "team", ...}

With the match's map, a site of that map named with an instruction is a site / hit call
("let's do kitchen"), and every call says which site it names. Each call also gets a detail
when it uses one of the research plan terms (r6playbook/data/strategy_terms.json: "split", "fake",
"post plant"...), the same names the play library tags creators' chapters with.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

TERMS = Path(__file__).resolve().parent / "data" / "strategy_terms.json"

# an instruction or a decision (at the start of a clause)
DIRECTIVE = re.compile(
    r"(^|[,.!?]\s*|\b(?:ok(?:ay)?|alright|all right|yeah|so|and|actually|nevermind|never mind|also|here|uh|um|maybe|probably|i think)\s*,?\s*|(?=\bjust\b))"
    r"(let'?s|lets|let us|we (?:wanna|want to|should|can|could|need to|gotta|have to|gonna|are gonna|'re gonna)|"
    r"we're gonna|you guys|guys|everyone|you (?:should|can|could|need to|gotta|have to)|we should be|"
    r"i'?m (?:gonna|going to)|i'?ll|i (?:can|will|wanna|want to)|"
    r"go|do|just|don'?t|play|hold|rotate|get|use|save|keep|focus|wait|take|push|plant|flash|frag|smoke it)\b", re.I)
NAME_THEN_YOU = re.compile(r"^\s*[A-Z][a-z]+,?\s+(you|go|do|don'?t|rotate|hold|take|use|keep|save|wait)\b")

RULES: list[tuple[str, re.Pattern, bool]] = [
    # (kind, pattern, needs a directive)
    ("pick / ban", re.compile(r"\b((?:get|getting) rid of|we need (?:an? )?(?:hard breach(?:er)?|breacher|roamer|anchor|"
                              r"flex|entry|support|intel)|ban|banning|we'?ll ban|i'?ll (?:keep|play|go|pick|take) (?!it\b|that\b|him\b|them\b)\w+|"
                              r"get \w+ out of here|i'?ll (?:actually |just )?keep \w+|time to go \w+|go mirror|go mira|"
                              r"pick \w+)\b", re.I), False),
    ("tempo", re.compile(r"\b(slow (?:them|it|this) down|play (?:for )?time|buy time|by time|take (?:our|your) time|"
                         r"don'?t (?:push|peek|swing|rush)|let (?:him|them) (?:jump|come|push|walk) in|wait for (?:him|them|the)|"
                         r"default|go now|send it|just rush|rush (?:it|them|in)|just wait|wait,? wait)\b", re.I), True),
    ("rotate / retake", re.compile(r"\b(rotate (?:to|through|off|on|over|right|left|back|the \w+)|just rotate|"
                                   r"(?:i'?m gonna|let'?s|you can|you should) rotate|(?:you can|let'?s|just) go through \w+|retake|fall back|"
                                   r"let'?s (?:run|go) (?:down|up)stairs|(?:not|don'?t) contest)\b", re.I), True),
    ("plant / defuse", re.compile(r"\b(plant (?:it|now|the|for|in|on|default)|go plant|get (?:the )?(?:defuser|diffuser)|"
                                  r"(?:defuser|diffuser) (?:down|now)|tap (?:it|the defuser)|stop the (?:defuse|diffuse))\b", re.I), True),
    # before site / hit and setup: "I'm gonna take armory" is a role
    ("role", re.compile(r"\b(i'?m (?:gonna|going to) (?:take|roam|anchor|play|hold) \w+|i can (?:burrow|roam|anchor)|"
                        r"i'?ll (?:roam|anchor|take) \w+|go through \w+ side|you (?:roam|anchor))\b", re.I), True),
    ("setup / hold", re.compile(r"\b((?:do|play|try and|try an?) (?:an? )?\w+ hold\b|hold (?:it|this|that|the same|\w+ (?:room|site)|window|"
                                r"[a-z]+ (?:a little|aggressive))|we hold|reinforce\w*|walls? (?:that|we)|anchor(?:ing)? (?:site|it))\b", re.I), True),
    # Whisper often writes "sight"; "take" counts only with a place ("a bunker take"), not "take it out"
    ("site / hit", re.compile(r"\b(hit (?:site|sight|the site|\w+ site)|(?:play|go) (?:main|backside|site|sight|the site|\w+ side)|"
                              r"(?:a|the|for an?) \w+ take\b|normal (?:site|sight)|same (?:site|sight)|"
                              r"(?:go|take) (?:top|bottom) floor)", re.I), True),
    ("utility", re.compile(r"\b(save (?:your |those |the )?(?:drones?|utility|util|flash(?:es)?|frags?|smokes?|nades?|gadgets?)|"
                           r"(?:small|hard|soft) breach(?! charge)|frag (?:that|the|it|him|them)|flash (?:it|that|them)|smoke (?:it|that|the)|nade (?:it|that)|"
                           r"(?:use|save|keep) (?:your|those|that|the) (?:utility|util|flash|frag|smoke|gadgets?|traps?|nades?|those)|"
                           r"traps? for)\b", re.I), True),
    ("utility", re.compile(r"\b(?:rotate|shotgun|murder) hole\b", re.I), False),     # a hole plan, said any way
    # specific enough to be a plan said any way (research terms, checked against the labels)
    ("site / hit", re.compile(r"\bsmoke plant\b", re.I), False),       # you label it a hit plan
    ("utility", re.compile(r"\b((?:doing|do|a|the) (?:small|soft|hard) breach|open (?:this|that|the) wall|"
                           r"play vert(?:ical)?|air ?jab \w+)\b", re.I), False),
    ("plant / defuse", re.compile(r"\b(play (?:the )?post[- ]plant|deny the (?:defuse|diffuse)|(?:we|they) have (?:the )?(?:defuse|diffuse))\b", re.I), False),
    # said about the enemy too ("they're same site", "enough people to split push"): needs an instruction
    ("site / hit", re.compile(r"\b((?:let'?s|we(?:'ll| should| can| could| gonna| are gonna|'re gonna)?) (?:do (?:a |the )?)?split (?:hit|push|it)"
                              r"|(?:fake|execute) (?:it|site|the site|\w+ site))\b", re.I), True),
    ("tempo", re.compile(r"\b((?:you guys|we) (?:got|have) time|by time)\b", re.I), False),
    ("together / numbers", re.compile(r"\b(play together|stick together|trade (?:me|him|each other)|"
                                      r"we'?re (?:up|down)? ?\d ?v ?\d|we have (?:the )?numbers)\b", re.I), True),
]
NOT_PLANS = re.compile(r"\b(hold on|let'?s go+[!.]?\s*$|let'?s gooo|gg|nice|why (?:do|did|are|you)|"
                       r"(?:he|she|they) (?:rotated|roamed|pushed|planted|held))\b", re.I)


def who(text: str) -> str:
    t = text.strip()
    if re.search(r"\b(you guys|you all|y'?all|everyone|guys)\b", t, re.I):
        return "team"
    if NAME_THEN_YOU.match(t) or re.match(r"^\s*(you|you should|you can|you gotta)\b", t, re.I):
        return "teammate"
    if re.search(r"\b(i'?m (?:gonna|going to)|i'?ll|i can|i will|i want)\b", t, re.I) and not re.search(r"\b(let'?s|we)\b", t, re.I):
        return "self"
    return "team"


# the research's plan kinds -> ours (their finer names become the detail)
KIND_OF = {"hit": "site / hit", "site": "site / hit", "setup": "setup / hold", "hold": "setup / hold",
           "rotate": "rotate / retake", "retake": "rotate / retake", "plant": "plant / defuse",
           "defuse": "plant / defuse", "together": "together / numbers", "numbers": "together / numbers",
           "tempo": "tempo", "role": "role", "utility": "utility", "pick / ban": "pick / ban"}
MAP_KEYS = {"kafe": "kafe dostoyevsky", "nighthaven": "nighthaven labs", "nighthavenlabs": "nighthaven labs",
            "calypso": "calypso casino"}
# site names too common to say a site on their own
GENERIC_SITE = {"top", "bottom", "basement", "base", "1f", "2f", "3f", "b", "open", "service", "blue", "train",
                "games", "main", "show", "stage", "pool", "cooking", "waiting", "supply", "meeting", "security",
                "downstairs", "upstairs", "top floor", "bottom floor", "a site", "b site", "red", "green"}
SITE_VERB = r"(?:do|hit|drone|go|play|push|take|attack|execute|clear|try)"


def map_key(map_name: str | None) -> str | None:
    if not map_name:
        return None
    k = map_name.strip().lower().replace("_", " ")
    return MAP_KEYS.get(k.replace(" ", ""), MAP_KEYS.get(k, k))


@lru_cache(maxsize=1)
def _terms() -> dict:
    try:
        return json.loads(TERMS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"sites": {}, "plans": []}


@lru_cache(maxsize=None)
def _site_names(mk: str) -> tuple[tuple[str, str], ...]:
    """(spoken name, site) for a map, longest first; common words left out."""
    out = []
    for s in _terms()["sites"].get(mk, []):
        for n in s.get("names", []):
            if n.lower() not in GENERIC_SITE and len(n) >= 3:
                out.append((n.lower(), s["site"]))
    return tuple(sorted(set(out), key=lambda x: -len(x[0])))


def site_in(text: str, map_name: str | None) -> tuple[str, str] | None:
    """(the words, the site) of the first of the map's sites a phrase names."""
    mk = map_key(map_name)
    if not mk:
        return None
    low = text.lower()
    for n, site in _site_names(mk):
        m = re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", low)
        if m:
            return n, site
    return None


@lru_cache(maxsize=1)
def _details() -> tuple[tuple[re.Pattern, str, str], ...]:
    """(pattern, our kind, detail) for each research plan term said in at least two words, or as
    one long word that isn't everyday talk ("crossfire", "retake")."""
    out = []
    for p in _terms()["plans"]:
        kind = KIND_OF.get(p["kind"])
        words = [v for v in [p["term"]] + p.get("variants", [])
                 if " " in v.strip() and len(v) > 6 or len(v) >= 7 and v.isalpha()]
        if kind and words and p["term"] not in kind:      # "hold" on a setup / hold call says nothing new
            rx = re.compile(r"(?<![a-z])(" + "|".join(re.escape(w.lower()) for w in sorted(words, key=len, reverse=True))
                            + r")(?![a-z])", re.I)
            out.append((rx, kind, p["term"]))
    return tuple(out)


def detail(text: str, kind: str) -> str | None:
    """The finer plan name ("split", "post-plant") of a call of this kind, if it uses one."""
    for rx, k, term in _details():
        if k == kind and rx.search(text):
            return term
    return None


def parse_strategy(text: str, map_name: str | None = None) -> dict | None:
    """The plan in a phrase, or None. {'kind', 'who' (team / teammate / self), 'match', 'site',
    'detail'}: site is the map's site it names (with map_name), detail the finer plan name."""
    t = " ".join((text or "").split())
    if not t or NOT_PLANS.search(t) and not re.search(r"reinforc", t, re.I):
        return None
    directed = bool(DIRECTIVE.search(t) or NAME_THEN_YOU.match(t))
    named = site_in(t, map_name)
    got = None
    for kind, rx, needs in RULES:
        m = rx.search(t)
        if m and (directed or not needs):
            got = {"kind": kind, "match": m.group(0)}
            break
    if got is None and named and directed:      # "let's do kitchen", "drone kitchen", "a CEO take"
        n = re.escape(named[0])
        m = re.search(rf"\b{SITE_VERB}\s+(?:[\w']+,?\s+){{0,3}}?{n}\b|\b{n}\s+(?:take|hit|push|site|sight)\b", t, re.I)
        if m:
            got = {"kind": "site / hit", "match": m.group(0)}
    if got is None:
        return None
    return {**got, "who": who(t), "site": named[1] if named else "", "detail": detail(t, got["kind"]) or ""}


DEDUPE_S = 10.0          # the same kind of plan said again within this long is one call


def place_phrases(phrases: list[dict], rows: list[dict], brs: list[dict] | None = None) -> list[dict]:
    """The player's mic phrases (the scan's _phrases.csv) placed in their round: {round, phase,
    clock_s, video_s, text}. Phrases outside the scanned rows (another match of the recording) are
    left out. brs: the ban phases (r6playbook.rounds.breaks); what's said in one is about the round
    that follows, so it goes to that round with phase 'ban'. Without them, phrases between
    rounds are left out."""
    import bisect
    from .rounds import break_at
    timed = sorted((float(r["video_s"]), r) for r in rows if r.get("round") not in (None, ""))
    if not timed:
        return []
    ts = [t for t, _ in timed]
    out = []
    for p in sorted(phrases, key=lambda p: float(p.get("video_s") or 0)):
        try:
            t = float(p["video_s"])
        except (KeyError, TypeError, ValueError):
            continue
        b = break_at(brs or [], t)
        if b is not None:
            out.append({"round": b["before"], "phase": "ban", "clock_s": None,
                        "video_s": round(t, 2), "text": (p.get("text") or "").strip()})
            continue
        if t < ts[0] - 1 or t > ts[-1] + 1:
            continue
        row = timed[max(0, bisect.bisect_right(ts, t) - 1)][1]
        if row.get("phase") not in ("prep", "action"):
            continue
        out.append({"round": row.get("round"), "phase": row.get("phase"), "clock_s": row.get("clock_s"),
                    "video_s": round(t, 2), "text": (p.get("text") or "").strip()})
    return out


def round_plans(phrases: list[dict], rows: list[dict], map_name: str | None = None,
                brs: list[dict] | None = None) -> list[dict]:
    """The strategy calls in the player's mic phrases (the scan's _phrases.csv), each placed in
    its round (place_phrases): {round, phase, clock_s, video_s, kind, who, site, detail, text,
    match}. The same kind said again within DEDUPE_S keeps the first (it's the call; the rest
    repeat it)."""
    out, last = [], {}
    for p in place_phrases(phrases, rows, brs):
        got = parse_strategy(p["text"], map_name)
        if got is None:
            continue
        key = (p["round"], got["kind"])
        if key in last and p["video_s"] - last[key] <= DEDUPE_S:
            continue
        last[key] = p["video_s"]
        out.append({"round": p["round"], "phase": p["phase"], "clock_s": p["clock_s"], "video_s": p["video_s"],
                    "kind": got["kind"], "who": got["who"], "site": got["site"], "detail": got["detail"],
                    "match": got["match"], "text": p["text"]})
    return out
