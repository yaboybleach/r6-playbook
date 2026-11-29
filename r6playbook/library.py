"""A play library from R6 creators' YouTube videos, through the official YouTube Data API only.

What's read: each video's title, channel, date, length and its chapters (the timestamps a creator
lists in the description: "2:15 B Default - Garage hold"). Videos aren't downloaded, transcribed or
captured (YouTube's terms don't allow that without permission); a play is watched in YouTube's own
player at its timestamp. What's kept (out/library/library.json): titles and chapter names with
their times and tags; descriptions are read to find the chapters, then dropped.

Tags come from the strategy terms (r6playbook/data/strategy_terms.json: the ranked pool's sites and
the names teams say, plan words): map, side, site, plan kinds.

The API key is read from YOUTUBE_API_KEY (the Windows user environment works without a restart)
and is never written anywhere. Quota: channel lookup 1 unit, 1 unit per 50 uploads listed, 1 unit
per 50 videos read; no searches (100 units each).

    r6playbook library --channel @Poxonlox --channel @PoxonloxGames --video 20mzCKqLtDM
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://www.googleapis.com/youtube/v3"
TERMS = Path(__file__).resolve().parent / "data" / "strategy_terms.json"
STORE = Path(__file__).resolve().parents[1] / "out" / "library" / "library.json"
SIDES = {"attack": ("attack", "attacking", "attacker", "attackers", "atk", "offense"),
         "defense": ("defense", "defence", "defending", "defender", "defenders", "def", "anchor", "roam", "roamer")}
OTHER_MAPS = ("house", "hereford base", "plane", "presidential plane", "yacht", "favela", "tower", "stadium",
              "emerald plains", "skyscraper", "theme park", "kafe")


class LibraryError(RuntimeError):
    pass


def api_key() -> str:
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = winreg.QueryValueEx(k, "YOUTUBE_API_KEY")[0]
        except OSError:
            key = None
    if not key:
        raise LibraryError("set YOUTUBE_API_KEY first (Google Cloud -> APIs & Services -> Credentials)")
    return key


def _get(path: str, key: str, **params) -> dict:
    url = f"{API}/{path}?" + urllib.parse.urlencode({**params, "key": key})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "r6playbook-library"}), timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:      # the message only: the URL holds the key
        try:
            msg = json.loads(e.read().decode("utf-8"))["error"]["message"]
        except Exception:                    # noqa: BLE001
            msg = e.reason
        raise LibraryError(f"YouTube API {path}: {e.code} {msg}") from None


def channel(handle: str, key: str) -> dict:
    """{'id', 'title', 'uploads'} for a channel handle ('@Poxonlox')."""
    d = _get("channels", key, part="snippet,contentDetails", forHandle=handle if handle.startswith("@") else "@" + handle)
    if not d.get("items"):
        raise LibraryError(f"no channel {handle}")
    c = d["items"][0]
    return {"id": c["id"], "title": c["snippet"]["title"], "handle": handle,
            "uploads": c["contentDetails"]["relatedPlaylists"]["uploads"]}


def upload_ids(playlist: str, key: str, limit: int | None = None) -> list[str]:
    ids, token = [], None
    while True:
        d = _get("playlistItems", key, part="contentDetails", playlistId=playlist, maxResults=50,
                 **({"pageToken": token} if token else {}))
        ids += [i["contentDetails"]["videoId"] for i in d.get("items", [])]
        token = d.get("nextPageToken")
        if not token or (limit and len(ids) >= limit):
            return ids[:limit] if limit else ids


def _seconds(iso: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def video_details(ids: list[str], key: str) -> list[dict]:
    """Title, channel, date, length and chapters per video (descriptions are read, not kept)."""
    out = []
    for i in range(0, len(ids), 50):
        d = _get("videos", key, part="snippet,contentDetails", id=",".join(ids[i:i + 50]), maxResults=50)
        for v in d.get("items", []):
            sn = v["snippet"]
            dur = _seconds(v["contentDetails"].get("duration"))
            out.append({"id": v["id"], "title": sn["title"], "channel": sn["channelTitle"],
                        "published": sn["publishedAt"][:10], "duration_s": dur,
                        "chapters": chapters(sn.get("description") or "", dur)})
    return out


TS = re.compile(r"^\s*[\[(]?((?:\d{1,2}:)?\d{1,2}:\d{2})[\])]?\s*[-–—:|.]*\s*(.+?)\s*$")


def chapters(description: str, duration_s: int = 0) -> list[dict]:
    """The chapter list in a description: lines that start with a timestamp. YouTube only makes
    chapters from at least 3 that start at 0:00 and go up; fewer, or out of order, isn't a list."""
    out = []
    for line in description.splitlines():
        m = TS.match(line)
        if not m:
            continue
        parts = [int(x) for x in m.group(1).split(":")]
        t = parts[0] * 3600 + parts[1] * 60 + parts[2] if len(parts) == 3 else parts[0] * 60 + parts[1]
        title = re.sub(r"https?://\S+", "", m.group(2)).strip(" -–—|")
        if title and (not duration_s or t < duration_s):
            out.append({"t": t, "title": title[:120]})
    if len(out) < 3 or out[0]["t"] != 0 or any(b["t"] <= a["t"] for a, b in zip(out, out[1:])):
        return []
    return out


def load_terms(path: Path = TERMS) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _has(text: str, phrase: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase.lower()) + r"(?![a-z0-9])", text) is not None


def tag(text: str, terms: dict, map_hint: str | None = None) -> dict:
    """Map, side, sites and plan kinds a title or chapter name mentions."""
    t = " " + (text or "").lower().replace("’", "'") + " "
    maps = [m for m in terms["sites"] if _has(t, m) or _has(t, m.split()[0]) and len(m.split()[0]) > 4]
    maps += [m for m in OTHER_MAPS if _has(t, m) and m not in maps]
    side = next((s for s, words in SIDES.items() if any(_has(t, w) for w in words)), None)
    sites = []
    for m in (maps or ([map_hint] if map_hint else [])):
        for s in terms["sites"].get(m, []):
            names = [n for n in s.get("names", []) if len(n) > 3 and n not in ("top", "basement", "bottom")]
            if any(_has(t, n) for n in names) or _has(t, s["site"].lower()):
                sites.append({"map": m, "site": s["site"]})
    plans = []
    for p in terms["plans"]:
        if any(len(v) > 3 and _has(t, v) for v in [p["term"]] + p.get("variants", [])) and p["kind"] not in plans:
            plans.append(p["kind"])
    return {"maps": maps, "side": side, "sites": sites, "plans": plans}


def build(handles: list[str], extra_videos: list[str], key: str | None = None, store: Path = STORE,
          limit: int | None = None, log=print) -> dict:
    """Read the channels' uploads and the extra videos, tag them, and save the library."""
    key = key or api_key()
    terms = load_terms()
    chans, ids = [], []
    for h in handles:
        c = channel(h, key)
        got = upload_ids(c["uploads"], key, limit)
        log(f"{c['title']} ({h}): {len(got)} uploads")
        chans.append({**{k: c[k] for k in ("id", "title", "handle")}, "videos": len(got)})
        ids += got
    ids += [v for v in extra_videos if v not in ids]
    vids = video_details(list(dict.fromkeys(ids)), key)
    for v in vids:
        v["tags"] = tag(v["title"], terms)
        hint = v["tags"]["maps"][0] if len(v["tags"]["maps"]) == 1 else None
        for ch in v["chapters"]:
            ch["tags"] = tag(ch["title"], terms, hint)
    lib = {"built": datetime.now(timezone.utc).isoformat(timespec="seconds"), "channels": chans,
           "requested": extra_videos, "videos": vids}
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(lib, indent=1, ensure_ascii=False), encoding="utf-8")
    log(f"{len(vids)} videos ({sum(bool(v['chapters']) for v in vids)} with chapters) -> {store}")
    return lib
