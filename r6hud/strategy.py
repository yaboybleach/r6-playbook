"""Strategy calls in the player's own words: round plans and decisions, as opposed to enemy info
("Ash in Bar"), which r6hud.audio's callout parser reads.

A plan needs an intent (a family of plan words) and, for most kinds, a sign that it's an
instruction or a decision: let's / we should / you guys / I'm gonna / an imperative at the start.
Precision first: a phrase that's only maybe a plan is left out (it's talk), because a wrong
strategy tip is worse than none. Rules, no model; checked against the player's own labels
(datasets/phrases/labels.json, tools/eval_strategy.py).

Kinds (the labelling set, docs/phrase_labelling.md): pick / ban, site / hit, setup / hold,
tempo, rotate / retake, plant / defuse, utility, role, together / numbers.

    parse_strategy("Do a garage hold.")  ->  {"kind": "setup / hold", "who": "team", ...}
"""
from __future__ import annotations

import re

# an instruction or a decision (at the start of a clause)
DIRECTIVE = re.compile(
    r"(^|[,.!?]\s*|\b(?:ok(?:ay)?|alright|all right|yeah|so|and|actually|nevermind|never mind|also|here|uh|um)\s*,?\s*|(?=\bjust\b))"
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


def parse_strategy(text: str) -> dict | None:
    """The plan in a phrase, or None. {'kind', 'who' (team / teammate / self), 'match'}."""
    t = " ".join((text or "").split())
    if not t or NOT_PLANS.search(t) and not re.search(r"reinforc", t, re.I):
        return None
    directed = bool(DIRECTIVE.search(t) or NAME_THEN_YOU.match(t))
    for kind, rx, needs in RULES:
        m = rx.search(t)
        if m and (directed or not needs):
            return {"kind": kind, "who": who(t), "match": m.group(0)}
    return None


DEDUPE_S = 10.0          # the same kind of plan said again within this long is one call


def round_plans(phrases: list[dict], rows: list[dict]) -> list[dict]:
    """The strategy calls in the player's mic phrases (the scan's _phrases.csv), each placed in
    its round: {round, phase, clock_s, video_s, kind, who, text, match}. Phrases outside the
    scanned rows (another match of the recording) and between rounds are left out; the same kind
    said again within DEDUPE_S keeps the first (it's the call; the rest repeat it)."""
    import bisect
    timed = sorted((float(r["video_s"]), r) for r in rows if r.get("round") not in (None, ""))
    if not timed:
        return []
    ts = [t for t, _ in timed]
    out, last = [], {}
    for p in sorted(phrases, key=lambda p: float(p.get("video_s") or 0)):
        try:
            t = float(p["video_s"])
        except (KeyError, TypeError, ValueError):
            continue
        if t < ts[0] - 1 or t > ts[-1] + 1:
            continue
        got = parse_strategy(p.get("text") or "")
        if got is None:
            continue
        row = timed[max(0, bisect.bisect_right(ts, t) - 1)][1]
        rnd = row.get("round")
        if row.get("phase") not in ("prep", "action"):
            continue
        key = (rnd, got["kind"])
        if key in last and t - last[key] <= DEDUPE_S:
            continue
        last[key] = t
        out.append({"round": rnd, "phase": row.get("phase"), "clock_s": row.get("clock_s"), "video_s": round(t, 2),
                    "kind": got["kind"], "who": got["who"], "match": got["match"], "text": (p.get("text") or "").strip()})
    return out
