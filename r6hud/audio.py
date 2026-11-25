"""Callouts from the recording's audio: what the player and the team said, and announcer lines.

Outplayed (OBS) recordings carry three audio tracks (checked 2026-11-24):
  track 1  the mix of the two below
  track 2  game sound, the teammates' voice chat and the announcer   -> source "team" / "game"
  track 3  the player's own microphone (noise-gated)                   -> source "mic"

Speech is transcribed locally with faster-whisper (small.en: on the team track, with gunfire
under it, it beat large-v3-turbo, which merged phrases and invented text). The GPU is used when
there is one (the CUDA libraries come from the nvidia-cublas-cu12 / nvidia-cudnn-cu12 pip
packages). The model is given the map's room names and the operator names as vocabulary.

Only what is recognised is kept, never the transcript: teammates' voices are personal data.
A callout is one of
  room       a room of the map ("Twitch just walked in game room" -> Games Room)
  operator   an operator name ("they're running a Mute")
  announcer  a fixed announcer line: site_found ("your drone has located a bomb"; value
             site_found_own when it was the player's drone), last_standing
Each with its time in the video, the source and the recognition confidence.

    r6hud listen out/batch/<prefix>        # writes <prefix>_callouts.csv; analyze picks it up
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
RATE = 16000
CHUNK_S = 300                         # decode and transcribe this many seconds at a time
MODEL = "small.en"
ROOM_MIN, OP_MIN = 0.86, 0.88         # fuzzy match thresholds (short names must match exactly)
EXACT_UPTO = 4                        # names this short or shorter must match exactly
DEDUPE_S = 4.0                        # the same callout again within this is a repeat
MIN_WORD_PROB = 0.35                  # Whisper's confidence in the word(s)
GENERIC = {"stair", "stairs", "hallway", "corridor", "entrance", "exit", "room", "door", "window",
           "hall", "main", "back", "front", "top", "bottom"}
NOT_AN_OPERATOR_AFTER = {"grenade", "grenades", "nade", "nades", "me", "you", "him", "her", "it",
                         "them", "yourself", "myself", "mic", "button"}
ANNOUNCER = [
    (re.compile(r"your drone (?:has )?located (?:a|the) (?:bomb|objective|hostage|biohazard)"), "site_found_own"),
    (re.compile(r"located (?:a|the) (?:bomb|objective|hostage|biohazard)"), "site_found"),
    (re.compile(r"last operator standing"), "last_standing"),
]


# ---- GPU and model -----------------------------------------------------------------------------

def _cuda_dlls() -> None:
    """Make the pip-installed CUDA libraries (nvidia-*-cu12) loadable on Windows."""
    import site
    roots = site.getsitepackages() + [site.getusersitepackages()]
    for root in roots:
        for d in glob.glob(os.path.join(root, "nvidia", "*", "bin")):
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def load_model(name: str = MODEL, device: str = "auto"):
    """(model, device used). device 'auto' takes the GPU when CUDA works, else the CPU."""
    _cuda_dlls()
    from faster_whisper import WhisperModel
    if device in ("auto", "cuda"):
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                return WhisperModel(name, device="cuda", compute_type="float16"), "cuda"
        except Exception as e:      # CUDA libraries missing or broken: CPU still works
            if device == "cuda":
                raise
            print(f"GPU not usable ({e}); transcribing on the CPU")
    return WhisperModel(name, device="cpu", compute_type="int8"), "cpu"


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
    return {tuple(tokens(v["name"])): k for side in ("attackers", "defenders") for k, v in d[side].items()
            if tokens(v["name"])}


def _close(a: str, b: str, minimum: float) -> bool:
    if len(b) <= EXACT_UPTO:
        return a == b
    return SequenceMatcher(None, a, b).ratio() >= minimum


def find_callouts(words: list[dict], source: str, rooms=(), with_announcer: bool = False) -> list[dict]:
    """Room / operator / announcer callouts in a word stream (see top)."""
    toks = []                                           # (token, word index)
    for i, w in enumerate(words):
        toks += [(t, i) for t in tokens(w["word"])]
    plain = [t for t, _ in toks]
    room_al, op_al = room_aliases(rooms), operator_aliases()
    out = []

    def hit(kind, value, i0, i1, **kw):
        ws = words[toks[i0][1]:toks[i1 - 1][1] + 1]
        p = float(np.mean([w["p"] for w in ws]))
        if p >= MIN_WORD_PROB:
            out.append({"video_s": ws[0]["t"], "source": source, "kind": kind, "value": value,
                        "conf": round(p, 2), **kw})

    i = 0
    while i < len(plain):
        best = None
        for aliases, kind, minimum in ((room_al, "room", ROOM_MIN), (op_al, "operator", OP_MIN)):
            for al, val in aliases.items():
                n = len(al)
                if i + n <= len(plain) and _close(" ".join(plain[i:i + n]), " ".join(al), minimum):
                    if best is None or n > best[0]:
                        best = (n, kind, val)
        if best:
            n, kind, val = best
            nxt = plain[i + n] if i + n < len(plain) else ""
            if kind == "room":
                hit("room", val[0], i, i + n, rooms="|".join(val[1]))
            elif nxt not in NOT_AN_OPERATOR_AFTER:
                hit("operator", val, i, i + n)
            i += n
        else:
            i += 1
    if with_announcer:
        text, starts = "", []
        for k, (t, _) in enumerate(toks):
            starts.append(len(text))
            text += t + " "
        own_spans = []
        for rx, line in ANNOUNCER:
            for m in rx.finditer(text):
                if line == "site_found" and any(a <= m.start() < b for a, b in own_spans):
                    continue                                # already counted as site_found_own
                if line == "site_found_own":
                    own_spans.append((m.start(), m.end()))
                k = max(j for j, s in enumerate(starts) if s <= m.start())
                hit("announcer", line, k, k + 1)
    return _dedupe(sorted(out, key=lambda c: c["video_s"]))


def _dedupe(calls: list[dict]) -> list[dict]:
    last: dict = {}
    out = []
    for c in calls:
        key = (c["source"], c["kind"], c["value"])
        if key in last and c["video_s"] - last[key] < DEDUPE_S:
            continue
        last[key] = c["video_s"]
        out.append(c)
    return out


def vocabulary(rooms) -> str:
    """Initial prompt: the words Whisper should expect."""
    from .operators import load
    d = load()
    names = sorted({a[0] for a in room_aliases(rooms).values()})
    ops = sorted(v["name"] for side in ("attackers", "defenders") for v in d[side].values())
    return ("Rainbow Six Siege callouts. Rooms: " + ", ".join(names) + ". Operators: " + ", ".join(ops) + ".")


def listen(video: str, parts: list[tuple[float, float, str | None]], model_name: str = MODEL,
           device: str = "auto", log=print) -> list[dict]:
    """Callouts for a recording. parts: [(start s, end s, map), ...], one per match in it (the
    map decides which room names count)."""
    from .callouts import load_rooms
    n = audio_tracks(video)
    if n < 3:
        raise ValueError(f"{video}: {n} audio track(s); need the 3-track layout (mix, game, mic)")
    all_rooms = sorted({r for _, _, m in parts if m for r in load_rooms(m)})
    model, dev = load_model(model_name, device)
    log(f"transcribing with {model_name} on {dev}")
    out = []
    for track, source in ((MIC_TRACK, "mic"), (TEAM_TRACK, "team")):
        words = transcribe(model, video, track, vocabulary(all_rooms), log)
        for a, b, m in parts:
            ws = [w for w in words if a <= w["t"] < b]
            calls = find_callouts(ws, source, load_rooms(m) if m else (), with_announcer=source == "team")
            for c in calls:
                if c["kind"] == "announcer":
                    c["source"] = "game"
            out += calls
    return sorted(out, key=lambda c: c["video_s"])


def load_callouts(path: Path) -> list[dict]:
    import csv
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [{**r, "video_s": float(r["video_s"]), "conf": float(r["conf"] or 0)} for r in csv.DictReader(f)]


def callout_events(callouts: list[dict], rows: list[dict]) -> list[dict]:
    """Callouts as events in the analysis's time line: round, phase and clock from the frame at
    that time; an operator callout is marked enemy when the operator plays the other side
    ('Bandit, need a drone' on defense is a teammate, not intel)."""
    from bisect import bisect_right
    from .operators import load
    d = load()
    side_of = {k: "attack" for k in d["attackers"]} | {k: "defense" for k in d["defenders"]}
    ts = [r["video_s"] for r in rows]
    out = []
    for c in callouts:
        i = bisect_right(ts, c["video_s"]) - 1
        if i < 0 or (rows and c["video_s"] > rows[-1]["video_s"] + 2):
            continue
        r = rows[i]
        if not r.get("round"):
            continue
        enemy = (c["kind"] == "room" or
                 (c["kind"] == "operator" and r.get("side") and side_of.get(c["value"]) not in (None, r["side"])))
        clock = r.get("clock_s") if r.get("clock_s") is not None else r.get("clock_est")
        out.append({"video_s": c["video_s"], "clock_s": clock, "round": r["round"], "phase": r.get("phase"),
                    "event": "callout", "detail": f"{c['source']} {c['kind']}: {c['value']}",
                    "source": c["source"], "kind": c["kind"], "value": c["value"],
                    "rooms": c.get("rooms", ""), "enemy": bool(enemy)})
    return out
