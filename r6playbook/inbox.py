"""The play inbox (Playbook tab): turn a strategy guide into draft plays with the Claude API, for
the IGL (or you) to check before they join a playbook.

1. Import: a guide's link (the page is fetched once, from this PC) or its pasted text, and
   optionally the map it's about.
2. Claude reads it and writes back the concrete plays it describes, in r6playbook's play shape
   (r6playbook.playbook): name, side, map, site (from the map's sites), kind, a summary and steps
   in its own words, the operators involved. General advice that isn't a play is left out.
   Structured output, so every draft fits the schema.
3. Review: each draft is added to your plays, added to the team playbook (IGL and backups,
   r6playbook.teamplay), edited first, or discarded. Calls and round results then judge it.

YouTube videos: give the video's link and paste its transcript (on the video: ...more, Show
transcript, then select it all and copy). The timestamps are taken out of the text Claude reads
but kept as [m:ss] markers, so each draft links to the moment in the video where the play is
explained. Captions aren't downloaded by the app: YouTube only allows that through its API with
the video owner's permission. Only the video's title is looked up (YouTube's public oEmbed).

What's kept (out/play_inbox.json): the source's title and link, the drafts and what happened to
each, and the cost of the import. Never the guide's text: it's sent to Claude once and dropped.
Plays keep a link back to their source.

The API key is read from ANTHROPIC_API_KEY (the Windows user environment works without a
restart) and is never written anywhere.
"""
from __future__ import annotations

import html
import json
import os
import re
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

from . import playbook

ROOT = Path(__file__).resolve().parents[1]
from .paths import data as _data
STORE = _data("play_inbox.json")
MODEL = "claude-opus-5-5"
PRICE_IN, PRICE_OUT = 4.00, 20.00        # $ per million tokens (claude-opus-5-5)
MAX_TEXT = 120_000                       # characters of guide text sent (a long guide is ~30k)
MIN_TEXT = 200
FETCH_BYTES = 3_000_000
_lock = threading.Lock()


class InboxError(RuntimeError):
    pass


# ---- the API key ----------------------------------------------------------------------------

def api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = winreg.QueryValueEx(k, "ANTHROPIC_API_KEY")[0]
        except OSError:
            key = None
    return key or None


# ---- reading a guide ------------------------------------------------------------------------

class _Text(HTMLParser):
    """The readable text of a page: no scripts, styles, menus or footers; block tags break lines."""
    SKIP = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "iframe"}
    BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "section", "article", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.title, self._in_title = [], 0, "", False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag == "title":
            self._in_title = True
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self._in_title = False
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.out.append(data)


def page_text(raw: str) -> tuple[str, str]:
    """(title, text) of an HTML page."""
    p = _Text()
    p.feed(raw)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.out))
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return html.unescape(p.title).strip(), text


def fetch(url: str) -> tuple[str, str]:
    """(title, text) of a guide's page. Pages that need a browser or block apps don't work:
    paste the text instead."""
    if not re.match(r"^https?://", url or ""):
        raise InboxError("the link must start with http:// or https://")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (R6 Playbook play inbox)",
                                               "Accept": "text/html,text/plain"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read(FETCH_BYTES)
            charset = r.headers.get_content_charset() or "utf-8"
            ctype = r.headers.get_content_type()
    except urllib.error.HTTPError as e:
        raise InboxError(f"the page answered {e.code}: copy the guide's text and paste it instead") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise InboxError(f"couldn't open the page ({getattr(e, 'reason', e)})") from e
    body = raw.decode(charset, errors="replace")
    if ctype == "text/plain":
        return "", body
    return page_text(body)


# ---- YouTube videos -------------------------------------------------------------------------

_YT = re.compile(r"^https?://(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|live/|embed/)"
                 r"|youtu\.be/)([\w-]{11})")
_TS = re.compile(r"^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:\s+(.*))?$")
# lines the transcript panel adds that aren't speech: "3 seconds", "1 minute, 5 seconds", "[Music]"
_NOISE = re.compile(r"^(?:\d+\s+(?:hours?|minutes?|seconds?)(?:,\s*\d+\s+(?:hours?|minutes?|seconds?))*"
                    r"|\[[^\]]{1,30}\]|transcript|search in video|chapters?|sync to video time)$", re.I)
YT_HOW = ("For a YouTube video, paste its transcript too: on the video press ...more, then Show transcript, "
          "select all of it and copy. The app doesn't download captions itself.")
MARK_S = 30          # a [m:ss] marker at least this often in the text Claude reads


def youtube_id(url: str | None) -> str | None:
    m = _YT.match((url or "").strip())
    return m.group(1) if m else None


def youtube_title(vid: str) -> str:
    """The video's title and channel from YouTube's public oEmbed, or '' when it can't be had."""
    q = urllib.parse.quote(f"https://www.youtube.com/watch?v={vid}", safe="")
    try:
        with urllib.request.urlopen(f"https://www.youtube.com/oembed?format=json&url={q}", timeout=15) as r:
            d = json.loads(r.read(200_000).decode("utf-8", errors="replace"))
    except (OSError, ValueError):
        return ""
    t, a = str(d.get("title") or "").strip(), str(d.get("author_name") or "").strip()
    return f"{t} ({a})" if t and a else t


def _secs(h, m, s) -> int:
    return int(h or 0) * 3600 + int(m) * 60 + int(s)


def _mss(t: int) -> str:
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def parse_transcript(text: str) -> list[tuple[int, str]] | None:
    """A transcript copied from YouTube's panel as [(seconds, words)], or None when the text
    isn't one. Both layouts work: the time on its own line above the words, or before them on
    the same line. Chapter titles and the panel's "3 seconds" lines are dropped."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    stamps = sum(bool(_TS.match(ln)) for ln in lines)
    if stamps < 5 or stamps < 0.2 * len(lines):
        return None
    # only words right after their time are speech; any other line is a chapter title or the
    # panel's own text
    above = sum(bool(m and not m.group(4)) for m in map(_TS.match, lines)) > stamps / 2
    out: list[tuple[int, str]] = []
    t, fresh = 0, False
    for ln in lines:
        m = _TS.match(ln)
        if m:
            t = _secs(*m.groups()[:3])
            ln = (m.group(4) or "").strip()
            fresh = not ln
            if not ln:
                continue
        elif not (above and fresh) or _NOISE.match(ln):
            continue                    # a chapter title, the panel's heading or a "3 seconds" line
        else:
            fresh = False
        ln = re.sub(r"\[(?:music|applause|laughter|__)\]", "", ln, flags=re.I).strip()
        if ln:
            out.append((t, ln))
    return out or None


def transcript_text(segs: list[tuple[int, str]]) -> str:
    """The spoken words as running text, with a [m:ss] marker at least every MARK_S seconds."""
    parts, last = [], None
    for t, words in segs:
        if last is None or t - last >= MARK_S:
            parts.append(f"\n[{_mss(t)}] ")
            last = t
        parts.append(words + " ")
    return re.sub(r" +", " ", "".join(parts)).strip()


def at_seconds(v) -> int | None:
    m = _TS.match(str(v or "").strip().strip("[]"))
    return _secs(*m.groups()[:3]) if m and not m.group(4) else None


def moment_url(vid: str, t: int | None) -> str:
    return f"https://www.youtube.com/watch?v={vid}" + (f"&t={t}s" if t else "")


# ---- asking Claude --------------------------------------------------------------------------

def _maps_and_sites() -> dict:
    """{map: [site names as the Playbook lists them]} for the prompt."""
    from .callouts import MAP_NAMES
    out = {}
    for m in MAP_NAMES:
        try:
            out[m] = playbook.sites(m)
        except Exception:                 # noqa: BLE001 - a map without a site list
            out[m] = []
    return out


def schema() -> dict:
    play = {"type": "object", "additionalProperties": False,
            "required": ["name", "side", "map", "site", "kind", "summary", "steps", "operators", "aliases", "at"],
            "properties": {
                "name": {"type": "string", "description": "short play name a team would say, max 60 characters"},
                "side": {"type": "string", "enum": list(playbook.SIDES)},
                "map": {"type": "string", "description": "one of the maps listed, or empty if the play works on any map"},
                "site": {"type": "string", "description": "one of that map's sites as listed, or empty"},
                "kind": {"type": "string", "enum": list(playbook.KINDS)},
                "summary": {"type": "string", "description": "one or two sentences, in your own words"},
                "steps": {"type": "array", "items": {"type": "string"}, "description": "2 to 8 short steps, own words"},
                "operators": {"type": "array", "items": {"type": "string"}},
                "aliases": {"type": "array", "items": {"type": "string"},
                            "description": "1 to 3 short phrases a player might say to call it"},
                "at": {"type": "string", "description": "for a video transcript: the [m:ss] marker where the play "
                                                       "starts being explained, as m:ss; otherwise empty"},
            }}
    return {"type": "object", "additionalProperties": False, "required": ["plays", "skipped"],
            "properties": {"plays": {"type": "array", "items": play},
                           "skipped": {"type": "string", "description": "one sentence on what in the guide wasn't a concrete play"}}}


SYSTEM = """You turn Rainbow Six Siege strategy guides into plays for a squad's playbook.

A play is something a team can call before a round and run: a site hit, a defensive setup, a retake, a
utility plan, a tempo. Only extract plays the guide actually describes with enough detail to run; leave
out general advice (aim, crosshair placement, "communicate more"). If the guide has no concrete plays,
return an empty list.

Rules:
- Write every summary and step in your own words, short and direct, as an IGL would explain it. Never
  copy sentences from the guide.
- map must be exactly one of the map names given, or empty if the play isn't tied to a map.
- site must be exactly one of that map's sites as given, or empty. Match the guide's room names to the
  site that contains them.
- side: attack or defense; "any" only if it truly works on both.
- operators: the operators the play depends on, by their in-game names.
- Prefer fewer, solid plays over many thin ones; at most 10.
- at: empty, unless the guide is a video transcript (see below).

A video transcript is speech, often from automatic captions: no punctuation, filler words, and
operator, gadget, map and room names misheard ("tea pot" for "Thatcher's EMP", "male" for "Maestro").
Work out the real names from context and use them. It carries [m:ss] markers; for each play, give in
"at" the marker closest before the point where the speaker starts explaining it."""


def _prompt(text: str, title: str, map_hint: str | None, video: bool = False) -> str:
    sites = {m: s for m, s in _maps_and_sites().items() if s}
    hint = f"The guide is about {map_hint}.\n" if map_hint else ""
    kind = "This guide is a video transcript.\n" if video else ""
    return (f"Maps and their sites (use these exact names):\n{json.dumps(sites, ensure_ascii=False)}\n\n"
            f"{hint}{kind}Guide title: {title or '(none)'}\n\n<guide>\n{text}\n</guide>")


def ask_claude(text: str, title: str, map_hint: str | None, client=None, video: bool = False) -> dict:
    """Claude's drafts for a guide: {"plays", "skipped", "usage": {...}, "model"}."""
    import anthropic
    key = api_key()
    if client is None:
        if not key:
            raise InboxError("set ANTHROPIC_API_KEY first (platform.claude.com, API keys)")
        client = anthropic.Anthropic(api_key=key)
    try:
        resp = client.beta.messages.create(
            model=MODEL, max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema()}},
            system=SYSTEM,
            messages=[{"role": "user", "content": _prompt(text, title, map_hint, video)}])
    except anthropic.AuthenticationError as e:
        raise InboxError("the API key was refused: check ANTHROPIC_API_KEY") from e
    except anthropic.RateLimitError as e:
        raise InboxError("rate limited by the API: try again in a minute") from e
    except anthropic.APIStatusError as e:
        raise InboxError(f"the API answered {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise InboxError("couldn't reach the API: check the internet connection") from e
    if resp.stop_reason == "refusal":
        raise InboxError("Claude declined to read this guide")
    if resp.stop_reason == "max_tokens":
        raise InboxError("the answer was cut off: try a shorter part of the guide")
    raw = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise InboxError("Claude's answer wasn't readable: try again") from e
    u = resp.usage
    return {**data, "model": resp.model,
            "usage": {"input": u.input_tokens, "output": u.output_tokens,
                      "cost": round((u.input_tokens * PRICE_IN + u.output_tokens * PRICE_OUT) / 1e6, 4)}}


# ---- drafts ---------------------------------------------------------------------------------

def clean_draft(p: dict, source: dict) -> dict | None:
    """A draft as a playbook play (r6playbook.playbook.clean_play), or None if it can't be one. A map
    or site Claude got wrong is emptied, not refused."""
    from .callouts import MAP_NAMES
    p = dict(p)
    if p.get("map") not in MAP_NAMES:
        p["map"], p["site"] = "", ""
    elif p.get("site") and p["site"] not in playbook.sites(p["map"]):
        p["site"] = ""
    if p.get("kind") not in playbook.KINDS:
        p["kind"] = "site / hit"
    try:
        q = playbook.clean_play({**p, "id": ""})
    except playbook.PlaybookError:
        return None
    q["operators"] = [playbook._clean_text(o, 24) for o in (p.get("operators") or []) if str(o).strip()][:8]
    q["source"] = source
    return q


def _read(store: Path) -> dict:
    try:
        return json.loads(Path(store).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"items": []}


def _write(store: Path, data: dict) -> None:
    Path(store).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(store).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(store)


def items(store: Path = STORE) -> list[dict]:
    return _read(store)["items"]


def start(store: Path, title: str, url: str | None) -> dict:
    """A new inbox item, 'working' until its drafts come back."""
    item = {"id": "i-" + secrets.token_hex(4), "title": (title or url or "Pasted guide")[:120], "url": url or None,
            "status": "working", "error": None, "created": datetime.now().isoformat(timespec="seconds"),
            "drafts": [], "skipped": "", "usage": None}
    with _lock:
        d = _read(store)
        d["items"].insert(0, item)
        _write(store, d)
    return item


def _update(store: Path, item_id: str, **kw) -> dict:
    with _lock:
        d = _read(store)
        it = next((x for x in d["items"] if x["id"] == item_id), None)
        if it is None:
            raise InboxError("no such inbox item")
        it.update(kw)
        _write(store, d)
        return it


def run(store: Path, item_id: str, text: str | None, url: str | None, map_hint: str | None, ask=ask_claude) -> dict:
    """Fetch (for a link), ask Claude and store the drafts. Errors are kept on the item."""
    try:
        title = ""
        vid = youtube_id(url)
        if vid and not (text or "").strip():
            raise InboxError(YT_HOW)
        if vid:
            title = youtube_title(vid) or "YouTube video"
        elif url and not text:
            title, text = fetch(url)
        segs = parse_transcript(text or "")
        if segs:
            text = transcript_text(segs)
        text = (text or "").strip()
        if len(text) < MIN_TEXT:
            raise InboxError("there's too little text to read: paste the guide itself")
        cut = len(text) > MAX_TEXT
        got = ask(text[:MAX_TEXT], title, map_hint, video=True) if segs else ask(text[:MAX_TEXT], title, map_hint)
        drafts = []
        for p in got.get("plays") or []:
            t = at_seconds(p.get("at")) if segs else None
            if vid:
                source = {"title": f"{title} · {_mss(t)}" if t is not None else title, "url": moment_url(vid, t)}
            else:
                source = {"title": (f"{title} · {_mss(t)}" if title else _mss(t)) if t is not None else title or None,
                          "url": url}
            d = clean_draft(p, source)
            if d:
                drafts.append(d)
        for d in drafts:
            d["state"] = "new"
        kw = {"status": "done", "drafts": drafts, "skipped": got.get("skipped") or "", "usage": got.get("usage"),
              "cut": cut, "model": got.get("model"), "video": bool(segs)}
        if title:
            kw["title"] = title[:120]
        return _update(store, item_id, **kw)
    except InboxError as e:
        return _update(store, item_id, status="failed", error=str(e))
    except Exception as e:                # noqa: BLE001 - kept on the item, shown in the inbox
        return _update(store, item_id, status="failed", error=f"{type(e).__name__}: {e}")


def decide(store: Path, item_id: str, index: int, state: str) -> dict:
    """Mark a draft added (to "mine" or "team") or "discarded"."""
    if state not in ("mine", "team", "discarded", "new"):
        raise InboxError("unknown choice")
    with _lock:
        d = _read(store)
        it = next((x for x in d["items"] if x["id"] == item_id), None)
        if it is None or not (0 <= index < len(it["drafts"])):
            raise InboxError("no such draft")
        it["drafts"][index]["state"] = state
        _write(store, d)
        return it["drafts"][index]


def remove(store: Path, item_id: str) -> bool:
    with _lock:
        d = _read(store)
        n = len(d["items"])
        d["items"] = [x for x in d["items"] if x["id"] != item_id]
        _write(store, d)
        return len(d["items"]) < n
