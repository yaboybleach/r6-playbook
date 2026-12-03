"""Callouts from the recording's audio: what the player and the team said, and announcer lines.

Outplayed (OBS) recordings carry three audio tracks (checked 2026-11-24):
  track 1  the mix of the two below
  track 2  game sound, the teammates' voice chat and the announcer   -> source "team" / "game"
  track 3  the player's own microphone (noise-gated)                   -> source "mic"
r6playbook's own recorder (r6playbook record) adds:
  track 4  Discord (the team's voice call)                               -> source "team"

Speech is transcribed locally with faster-whisper (small.en: on the team track, with gunfire
under it, it beat large-v3-turbo, which merged phrases and invented text). The GPU is used when
there is one (the CUDA libraries come from the nvidia-cublas-cu12 / nvidia-cudnn-cu12 pip
packages). The model is given the map's room names and the operator names as vocabulary.

A callout is one phrase (words split at sentence ends and pauses). A good one has four parts
(the team's definition, 2026-11-24): "Ash inside Hookah pushing Bar, half"
  operator  who: an operator name (it counts in scoring when it's an enemy)
  location  where: a room of the map, "vert"/"vertical" (above or below the site/room), "site"
  action    what they're doing: pushing, peeking, holding, spawn peeking ("speeking"),
            rotating, flanking, planting, roaming (counts only early in the round, see score.py)...
  health    half, one shot, one tap, low, lit, tagged, "<n> hp"...
"On my ping" / "on 1 ping" / "caution ping" points at the in-game ping marker: the phrase
says there's something there, but not who or exactly where. A phrase with a ping and no part
is a ping-only call (scored 0). A phrase that starts with "I"/"we" and names no operator is
the speaker talking about themselves ("I'm holding Bar"), not a callout.

An export with a single (mixed) audio track gives source "mix": whose voice it is can't be told,
and its calls are scored by their parts like the player's own. Kept per phrase: its parts, and its words only for the player's own mic. Teammates' words are
never stored (personal data). Announcer lines: site_found ("your drone has located a bomb":
site_found_own), last_standing.

    r6playbook listen out/batch/<prefix>        # writes <prefix>_callouts.csv; analyze picks it up
"""
from __future__ import annotations

import glob
import os
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

TEAM_TRACK, MIC_TRACK = 1, 2          # indexes among the file's audio streams
DISCORD_TRACK = 3                     # r6playbook record: Discord on its own track
RATE = 16000
CHUNK_S = 300                         # decode and transcribe this many seconds at a time
MODEL = "small.en"
ROOM_MIN, OP_MIN = 0.86, 0.88         # fuzzy match thresholds (short names must match exactly)
EXACT_UPTO = 5                        # names this short or shorter must match exactly ("them" isn't "therm")
PHRASE_GAP = 0.8                      # s of silence between words that ends a phrase
DEDUPE_S = 5.0                        # the same callout again within this is a repeat
MIN_WORD_PROB = 0.35                  # Whisper's confidence in the phrase's words
MAX_CALL_WORDS = 14                   # callouts are short; a longer run of words is talk, not a call
LIVE_GRACE = 3.0                      # s after the round's last HUD frame that still count as the round
FILLERS = {"yeah", "yep", "uh", "um", "uhm", "so", "okay", "ok", "oh", "and", "but", "like", "alright", "no", "yo"}
GENERIC = {"stair", "stairs", "hallway", "corridor", "entrance", "exit", "room", "door", "window",
           "hall", "main", "back", "front", "top", "bottom"}
NOT_AN_OPERATOR_AFTER = {"grenade", "grenades", "nade", "nades", "me", "you", "him", "her", "it",
                         "them", "yourself", "myself", "mic", "button"}
SELF_START = {"i", "im", "i'm", "we", "were", "we're", "my", "me", "let", "lets", "let's", "our"}
ACTION_RX = re.compile(
    r"\b(spawn ?peek\w*|s?peek\w*|speaking|push\w*|hold\w*|roam\w*|rotat\w*|flank\w*|plant\w*|defus\w*|"
    r"rappel\w*|repel\w*|breach\w*|camp\w*|rush\w*|swing\w*|lurk\w*|anchor\w*|running|coming|sitting|watching|"
    r"droning|reinforc\w*|repeek\w*|going (?:up|down|in|out|to|through|into|for|back|around)|playing|"
    r"heading|dropping|drop(?:ped)? (?:in|down|through)|moving|crossing|jumping|climbing|vaulting|"
    r"c4\w*|nading|throwing|shooting|blew up|blowing|hiding|waiting|back ?tracking|retaking|repositioning)\b")
# Operator names as speech-to-text writes them, or as players say them (nicknames).
OPERATOR_VARIANTS = {
    "skopos": ["scopus", "scopos", "skopas", "skopus"], "kaid": ["kade", "cade", "kaide"],
    "jager": ["jaeger", "yeager", "yager", "jagger"], "iana": ["ayana", "ianna"], "nokk": ["nok", "knock"],
    "valkyrie": ["valk"], "mozzie": ["mozzy", "mozi"], "tachanka": ["chanka", "lord tachanka"],
    "montagne": ["monty"], "blackbeard": ["bb"], "zofia": ["sofia", "sophia"], "thunderbird": ["t bird", "tbird"],
    "melusi": ["melusie", "malusi"], "wamai": ["wamy", "wammy"], "fenrir": ["fenrier", "fenris"],
    "solid-snake": ["snake"], "deimos": ["damos", "dimos"], "aruni": ["arooni", "aroony"],
    "capitao": ["capitan", "cap"], "tubarao": ["tubarau", "tubby"], "dokkaebi": ["doki", "dokebi", "dokkebi"],
    "hibana": ["habana", "havana"], "maverick": ["mav"], "thatcher": ["thatch"], "caveira": ["cav", "caviera"],
    "kapkan": ["capkan", "kap kan"], "gridlock": ["grid lock"], "rauora": ["rora", "raora"],
    "denari": ["denarii", "denarri"], "maestro": ["mestro"], "mira": ["mirror"],
    "goyo": ["goya"], "azami": ["azzami"], "sentry": ["century"], "osa": ["ossa"], "flores": ["florez"],
}
HEALTH_RX = re.compile(
    r"\b(half|one ?shot|1 ?shot|one ?tap|1 ?tap|low(?![- ]?key)|lit|weak|hurt|tagged|crispy|dinged|"
    r"full (?:hp|health)|\d+ ?(?:hp|health))\b")
# opinions, plans and instructions: talk, not a report of where an enemy is
TALK_RX = re.compile(r"\b(i feel|i'd|i would|i might|i want|i'll|i'm gonna|im gonna|we should|you should|should we|"
                     r"should i|let's|lets|i wanna|we need to|you need to|we could|you could)\b")
VERT_RX = re.compile(r"\b(vert|vertical)\b")
SITE_RX = re.compile(r"\b(on|in|at) site\b")
PING_RX = re.compile(r"\b(?:on (?:my|\w+) ping|caution ping|pinged|ping)\b")
ANNOUNCER = [
    (re.compile(r"your drone (?:has )?located (?:a|the) (?:bomb|objective|hostage|biohazard)"), "site_found_own"),
    (re.compile(r"located (?:a|the) (?:bomb|objective|hostage|biohazard)"), "site_found"),
    (re.compile(r"last operator standing"), "last_standing"),
]


# ---- GPU and model -----------------------------------------------------------------------------

def _cuda_dlls() -> None:
    """Make the pip-installed CUDA libraries (nvidia-*-cu12) loadable on Windows."""
    import site
    import sys
    roots = site.getsitepackages() + [site.getusersitepackages()]
    if getattr(sys, "frozen", False):         # the installed app: the libraries sit next to its code
        roots.append(str(Path(__file__).resolve().parents[1]))
    for root in roots:
        for d in glob.glob(os.path.join(root, "nvidia", "*", "bin")):
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def _cublas() -> bool:
    """Whether NVIDIA's cuBLAS can be found. The installed app doesn't ship it (736 MB): the CPU
    in float32 hears the same words, at about 10x real time, after the match."""
    import ctypes
    try:
        ctypes.WinDLL("cublas64_12.dll") if os.name == "nt" else ctypes.CDLL("libcublas.so.12")
        return True
    except OSError:
        return False


def load_model(name: str = MODEL, device: str = "auto"):
    """(model, device used). device 'auto' takes the GPU when CUDA and cuBLAS work, else the CPU.
    The CPU runs in float32: int8 is ~20% faster but missed 16% of the words in a test."""
    _cuda_dlls()
    from faster_whisper import WhisperModel
    bundled = Path(__file__).resolve().parent / "models" / f"whisper-{name}"   # the installed app ships it
    if (bundled / "model.bin").exists():
        name = str(bundled)
    if device == "cuda" or (device == "auto" and _cublas()):
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                return WhisperModel(name, device="cuda", compute_type="float16"), "cuda"
        except Exception as e:      # CUDA libraries missing or broken: CPU still works
            if device == "cuda":
                raise
            print(f"GPU not usable ({e}); transcribing on the CPU")
    return WhisperModel(name, device="cpu", compute_type="float32"), "cpu"


# ---- audio ---------------------------------------------------------------------------------

def audio_tracks(path: str) -> int:
    import av
    with av.open(path) as c:
        return len(c.streams.audio)


def decode_chunks(path: str, track: int, chunk_s: float = CHUNK_S):
    """(start seconds, 16 kHz mono float32) chunks of one audio track, in order."""
    import av
    with av.open(path) as c:
        s = c.streams.audio[track]
        rs = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        buf, t0 = [], 0.0
        n = 0
        for fr in c.decode(s):
            for f2 in rs.resample(fr):
                a = f2.to_ndarray().reshape(-1)
                buf.append(a)
                n += len(a)
            if n >= chunk_s * RATE:
                a = np.concatenate(buf)
                yield t0, a
                t0 += len(a) / RATE
                buf, n = [], 0
        if buf:
            yield t0, np.concatenate(buf)


def transcribe(model, path: str, track: int, prompt: str = "", log=print) -> list[dict]:
    """Words with times: [{'t', 'end', 'word', 'p'}]. Kept in memory only."""
    words = []
    for t0, a in decode_chunks(path, track):
        if np.abs(a).max(initial=0) < 1e-3:         # a silent stretch (gated mic): nothing to hear
            continue
        segs, _ = model.transcribe(a, language="en", vad_filter=True, word_timestamps=True,
                                   initial_prompt=prompt or None, condition_on_previous_text=False)
        for s in segs:
            if s.no_speech_prob > 0.6 and s.avg_logprob < -1.0:
                continue
            for w in s.words or []:
                words.append({"t": round(t0 + w.start, 2), "end": round(t0 + w.end, 2),
                              "word": w.word, "p": w.probability})
        log(f"  track {track + 1}: {t0 + len(a) / RATE:.0f} s heard, {len(words)} words")
    return words


# ---- recognising callouts --------------------------------------------------------------------

def _plain(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))


def tokens(text: str) -> list[str]:
    """'Games Room' -> ['game', 'room']: lower case, letters/digits, simple plurals dropped."""
    out = []
    for w in re.findall(r"[a-z0-9]+", _plain(text).lower()):
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def room_aliases(rooms) -> dict[tuple[str, ...], tuple[str, list[str]]]:
    """Spoken form -> (room name without the floor, full room names). Players say 'Games Room',
    not '2F Games Room'; a name on several floors keeps all of them."""
    out: dict = {}
    for r in rooms:
        name = r.split(" ", 1)[1] if re.match(r"^(B\d?|1F|2F|3F|EXT|ROOF)\s", r) else r
        tok = tuple(tokens(name))
        if not tok or (len(tok) == 1 and tok[0] in GENERIC):
            continue
        out.setdefault(tok, (name, []))[1].append(r)
    return out


def operator_aliases() -> dict[tuple[str, ...], str]:
    from .operators import load
    d = load()
    out = {tuple(tokens(v["name"])): k for side in ("attackers", "defenders") for k, v in d[side].items()
           if tokens(v["name"])}
    for k, names in OPERATOR_VARIANTS.items():
        if k in d["attackers"] or k in d["defenders"]:
            out.update({tuple(tokens(n)): k for n in names if tokens(n)})
    return out


def _close(a: str, b: str, minimum: float) -> bool:
    if len(b) <= EXACT_UPTO:
        return a == b
    return SequenceMatcher(None, a, b).ratio() >= minimum


def phrases(words: list[dict]) -> list[list[dict]]:
    """Words grouped into phrases: a new one after a sentence end (. ? !) or a pause."""
    out: list[list[dict]] = []
    for w in words:
        if not out or w["t"] - out[-1][-1]["end"] > PHRASE_GAP or re.search(r"[.?!]\s*$", out[-1][-1]["word"]):
            out.append([])
        out[-1].append(w)
    return out


def names_in(toks: list[str], room_al, op_al) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """(rooms [(spoken name, full names)], operator slugs) named in a token list."""
    rooms, ops = [], []
    i = 0
    while i < len(toks):
        best = None
        for aliases, kind, minimum in ((room_al, "room", ROOM_MIN), (op_al, "operator", OP_MIN)):
            for al, val in aliases.items():
                n = len(al)
                if i + n <= len(toks) and _close(" ".join(toks[i:i + n]), " ".join(al), minimum):
                    if best is None or n > best[0]:
                        best = (n, kind, val)
        if best:
            n, kind, val = best
            nxt = toks[i + n] if i + n < len(toks) else ""
            if kind == "room":
                rooms.append(val)
            elif nxt not in NOT_AN_OPERATOR_AFTER:
                ops.append(val)
            i += n
        else:
            i += 1
    return rooms, ops


def parse_call(text: str, room_al, op_al) -> dict:
    """The parts of one phrase (see top). Operators are all names said; whether they're enemies
    is decided later, when the round's side is known (callout_events)."""
    low = _plain(text).lower()
    rooms, ops = names_in(tokens(text), room_al, op_al)
    locations = [r[0] for r in rooms] + (["vert"] if VERT_RX.search(low) else []) \
        + (["site"] if SITE_RX.search(low) and not rooms else [])
    actions = []
    for m in ACTION_RX.finditer(low):
        a = m.group(1)
        if a == "playing":          # "playing Buck" is picking an operator, not what an enemy does
            nxt = [t for t in tokens(low[m.end():])[:2] if t not in ("a", "an", "the")][:1]
            if nxt and any(al[0] == nxt[0] for al in op_al):
                continue
        actions.append("spawn peeking" if a.startswith(("spawn", "speek", "speak")) else a)
    health = [m.group(1) for m in HEALTH_RX.finditer(low)]
    first = [w for w in re.findall(r"[a-z']+", low) if w not in FILLERS][:1]
    # "I"/"we" talk is about the speaker ("I'm holding Bar", "I called Warden too"), unless it
    # still gives an enemy with more than their name ("I see Ash in Bar")
    talking_about_self = (bool(first and first[0] in SELF_START) and not (ops and (rooms or actions or health))
                          or bool(TALK_RX.search(low)))
    return {"operators": list(dict.fromkeys(ops)), "locations": list(dict.fromkeys(locations)),
            "rooms": list(dict.fromkeys(r for _, full in rooms for r in full)),
            "actions": list(dict.fromkeys(actions)), "health": list(dict.fromkeys(health)),
            "ping": bool(PING_RX.search(low)), "self": talking_about_self}


def find_calls(words: list[dict], source: str, rooms=(), with_announcer: bool = False) -> list[dict]:
    """One row per phrase that names anything (a part or a ping), plus announcer lines."""
    room_al, op_al = room_aliases(rooms), operator_aliases()
    out = []
    for ph in phrases(words):
        p = float(np.mean([w["p"] for w in ph]))
        if p < MIN_WORD_PROB:
            continue
        text = "".join(w["word"] for w in ph).strip()
        t = ph[0]["t"]
        if len(ph) > MAX_CALL_WORDS and not (with_announcer and any(rx.search(" ".join(tokens(text)))
                                                                     for rx, _ in ANNOUNCER)):
            continue
        if with_announcer:
            low = " ".join(tokens(text))
            line = next((name for rx, name in ANNOUNCER if rx.search(low)), None)
            if line:
                out.append({"video_s": t, "source": "game", "kind": "announcer", "value": line,
                            "conf": round(p, 2)})
                continue
        c = parse_call(text, room_al, op_al)
        if not (c["operators"] or c["locations"] or c["actions"] or c["health"] or c["ping"]):
            continue
        out.append({"video_s": t, "source": source, "kind": "call",
                    "value": " · ".join(c["operators"] + c["locations"] + c["actions"] + c["health"]) or "ping",
                    "operators": "|".join(c["operators"]), "locations": "|".join(c["locations"]),
                    "rooms": "|".join(c["rooms"]), "actions": "|".join(c["actions"]),
                    "health": "|".join(c["health"]), "ping": int(c["ping"]), "self": int(c["self"]),
                    # the player's own words only; teammates' speech is not stored
                    "text": text if source == "mic" else "", "conf": round(p, 2)})
    return _dedupe(out)


def _dedupe(calls: list[dict]) -> list[dict]:
    """The same call again within DEDUPE_S s is a repeat ('Ash! Ash, Hookah!'): keep the
    fuller one."""
    out: list[dict] = []
    for c in sorted(calls, key=lambda c: c["video_s"]):
        prev = next((o for o in reversed(out) if o["source"] == c["source"] and o["kind"] == c["kind"]
                     and c["video_s"] - o["video_s"] < DEDUPE_S), None)
        if prev and (c["value"] == prev["value"] or (c["kind"] == "call" and _overlaps(prev, c))):
            if c["kind"] == "call" and len(c["value"]) > len(prev["value"]):
                out[out.index(prev)] = c
            continue
        out.append(c)
    return out


def _overlaps(a: dict, b: dict) -> bool:
    """Same enemy (operator) or same place in both calls."""
    for k in ("operators", "locations"):
        if set(filter(None, a.get(k, "").split("|"))) & set(filter(None, b.get(k, "").split("|"))):
            return True
    return False


def vocabulary(rooms) -> str:
    """Initial prompt: the words Whisper should expect."""
    from .operators import load
    d = load()
    names = sorted({a[0] for a in room_aliases(rooms).values()})
    ops = sorted(v["name"] for side in ("attackers", "defenders") for v in d[side].values())
    return ("Rainbow Six Siege callouts, e.g. 'Ash inside Hookah pushing Bar, half', 'one vert', "
            "'spawn peeking', 'on my ping'. Rooms: " + ", ".join(names) + ". Operators: " + ", ".join(ops) + ", Skopos."
            # plan words, and ones Whisper misheard in the player's labelled phrases ('by time', 'scope post')
            " Plans: default, buy time, play time, rotate, retake, reinforce, anchor, roam, plant, ban, site.")


def mic_phrases(words: list[dict]) -> list[dict]:
    """Every phrase of the player's own mic, kept whole (strategy calls, plans, talk): the
    callout parser only keeps phrases that name an enemy, a room, an action or health. Only the
    player's own words are kept this way; teammates' speech never is."""
    out = []
    for ph in phrases(words):
        text = "".join(w["word"] for w in ph).strip()
        if text:
            out.append({"video_s": round(ph[0]["t"], 2), "end_s": round(ph[-1]["end"], 2), "text": text,
                        "words": len(ph), "conf": round(float(np.mean([w["p"] for w in ph])), 2)})
    return out


def listen(video: str, parts: list[tuple[float, float, str | None]], model_name: str = MODEL,
           device: str = "auto", log=print, phrases_out: list | None = None,
           mic_only: bool = False) -> list[dict]:
    """Calls for a recording. parts: [(start s, end s, map), ...], one per match in it (the
    map decides which room names count). phrases_out: a list that receives every phrase of the
    player's own mic (mic_phrases). mic_only: transcribe only the player's mic track."""
    from .callouts import load_rooms
    n = audio_tracks(video)
    if n >= 4:
        # r6playbook's own recorder: 4th track = Discord, where the team talks when they're on a call
        tracks = ((MIC_TRACK, "mic"), (TEAM_TRACK, "team"), (DISCORD_TRACK, "team"))
    elif n >= 3:
        tracks = ((MIC_TRACK, "mic"), (TEAM_TRACK, "team"))
    else:
        # an edited export (Outplayed "Project" files) keeps only the mix: voices can't be told
        # apart, so its calls are listed as "mix" and not scored as the player's or the team's
        log(f"{n} audio track(s): only the mix; calls can't be told apart by speaker")
        tracks = ((0, "mix"),)
    if mic_only:
        tracks = tuple(t for t in tracks if t[1] == "mic")
        if not tracks:
            log("no mic track of its own in this recording: nothing to keep")
            return []
    all_rooms = sorted({r for _, _, m in parts if m for r in load_rooms(m)})
    model, dev = load_model(model_name, device)
    log(f"transcribing with {model_name} on {dev}")
    out = []
    for track, source in tracks:
        words = transcribe(model, video, track, vocabulary(all_rooms), log)
        if source == "mic" and phrases_out is not None:
            phrases_out += [p for p in mic_phrases(words) if any(a <= p["video_s"] < b for a, b, _ in parts)]
        for a, b, m in parts:
            ws = [w for w in words if a <= w["t"] < b]
            out += find_calls(ws, source, load_rooms(m) if m else (), with_announcer=source != "mic")
    return sorted(out, key=lambda c: c["video_s"])


def reparse(calls: list[dict], parts: list[tuple[float, float, str | None]]) -> int:
    """Re-read the player's own calls from their stored words (after the callout words or
    operator variants change), without transcribing again. Teammates' calls have no stored words
    and keep their parts. Returns how many calls changed."""
    from .callouts import load_rooms
    n = 0
    for c in calls:
        if c.get("source") != "mic" or c.get("kind") != "call" or not c.get("text"):
            continue
        m = next((m for a, b, m in parts if a <= c["video_s"] < b), None)
        p = parse_call(c["text"], room_aliases(load_rooms(m) if m else ()), operator_aliases())
        new = {"value": " · ".join(p["operators"] + p["locations"] + p["actions"] + p["health"]) or "ping",
               "operators": "|".join(p["operators"]), "locations": "|".join(p["locations"]),
               "rooms": "|".join(p["rooms"]), "actions": "|".join(p["actions"]), "health": "|".join(p["health"]),
               "ping": int(p["ping"]), "self": int(p["self"])}
        if any(str(c.get(k)) != str(v) for k, v in new.items()):
            c.update(new)
            n += 1
    return n


def load_callouts(path: Path) -> list[dict]:
    import csv
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [{**r, "video_s": float(r["video_s"]), "conf": float(r["conf"] or 0)} for r in csv.DictReader(f)]


def callout_events(callouts: list[dict], rows: list[dict]) -> list[dict]:
    """Calls as events in the analysis's time line: round, phase and clock from the frame at
    that time, and which operators named are enemies (the other side: 'Bandit, need a drone'
    on defense talks to a teammate). 'enemy' = the call is about the enemy: an enemy operator,
    or a location when the speaker isn't talking about themselves."""
    from bisect import bisect_right
    from .operators import load
    d = load()
    side_of = {k: "attack" for k in d["attackers"]} | {k: "defense" for k in d["defenders"]}
    ts = [r["video_s"] for r in rows]
    # the round is live until its last frame with a HUD (clock, or a health bar: alive, or dead
    # watching a teammate); after that it's the scoreboard, location vote and lineup
    live_end: dict = {}
    for r in rows:
        if r.get("round") and (r.get("clock_s") is not None or r.get("health") is not None):
            live_end[r["round"]] = r["video_s"]
    out = []
    for c in callouts:
        i = bisect_right(ts, c["video_s"]) - 1
        if i < 0 or (rows and c["video_s"] > rows[-1]["video_s"] + 2):
            continue
        r = rows[i]
        if not r.get("round"):
            continue
        clock = r.get("clock_s") if r.get("clock_s") is not None else r.get("clock_est")
        e = {"video_s": c["video_s"], "clock_s": clock, "round": r["round"], "phase": r.get("phase"),
             "event": "callout", "source": c["source"], "kind": c["kind"], "value": c["value"],
             "live": c["video_s"] <= live_end.get(r["round"], -1) + LIVE_GRACE}
        if c["kind"] == "call":
            ops = [o for o in (c.get("operators") or "").split("|") if o]
            enemies = [o for o in ops if r.get("side") and side_of.get(o) not in (None, r["side"])]
            locs = [x for x in (c.get("locations") or "").split("|") if x]
            self_talk = str(c.get("self")) in ("1", "True")
            e.update(operators="|".join(enemies), locations="|".join(locs), rooms=c.get("rooms") or "",
                     actions=c.get("actions") or "", health=c.get("health") or "",
                     ping=str(c.get("ping")) in ("1", "True"), self=self_talk, text=c.get("text") or "",
                     enemy=bool(enemies or (locs and not self_talk)))
            e["detail"] = f"{c['source']}: {c.get('text') or c['value']}"
        else:
            e["detail"] = f"announcer: {c['value']}"
            e["enemy"] = False
        out.append(e)
    return out
