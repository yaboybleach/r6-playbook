"""End-of-match report: one self-contained HTML page (no scripts, no external files).

Built from what analyze produces: rows (frames), events, fights (scored), items (prep intel,
utility, defense, stale holds) and round totals. Everything shown is something the scorer
already decided; the page only arranges it so a player can see where their points came from.
"""
from __future__ import annotations

import html
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .plays import STAGE_NAMES

CHECK_NAMES = {
    "info": "Info before entering", "utility": "Utility before fights", "engagement": "Engagement",
    "initiative": "Shot first", "outcome": "Fight result", "intel_after": "Intel after fights",
    "health": "Pushing while hurt", "site found": "Site found by your drone",
    "callout": "Callouts", "refrag": "After a kill", "numbers": "Low-HP entry with the numbers",
    "reload": "Reload discipline", "prep intel": "Prep intel (attack)",
    "intel": "Attackers identified", "setup": "Setup (prep)", "unique": "Unique gadget",
    "unused": "Unused gadgets", "wasted": "Wasted utility", "stale hold": "Holding too long",
    "operator": "Operator gadget", "lion": "Lion scans", "detected": "Enemy detection (response)",
}
CHECK_RE = re.compile(r"(\w+) ([+-]\d+): ")


def _e(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _t(t) -> str:
    """data-t: the event's time in the recording, for jumping to it from the app."""
    try:
        return f' data-t="{float(t):.2f}"'
    except (TypeError, ValueError):
        return ""


# Inside the app (the report in an iframe) a click on an event asks the app's player to jump to
# it; the app decides how far before the event to start. Opened on its own, nothing happens.
JUMP_JS = """if(window.parent!==window){document.body.classList.add("in-app");
document.addEventListener("click",ev=>{if(ev.target.closest("a"))return;const el=ev.target.closest("[data-t]");
if(el)window.parent.postMessage({r6playbookSeek:parseFloat(el.dataset.t)},location.origin)})}"""


# Line markers in the play list: what the recording showed (a small red CCTV camera) and what the game's
# match report recorded (a pen). The app's page uses the same two.
REPORT_V = 8            # bump when the report's layout changes: the app re-builds older reports
MARK_REPLAY = ('<svg class="mk" viewBox="0 0 14 14" aria-label="from your recording"><g transform="rotate(-14 7 5)"><rect x="1.6" y="3" width="8.8" height="4" rx="1" fill="#ff3b30"/><rect x=".5" y="3.5" width="1.9" height="3" rx=".5" fill="#ff3b30"/><circle cx="2.4" cy="5" r="1" fill="#fff"/></g><path d="M7.6 8v2.6h3.8" fill="none" stroke="#ff3b30" stroke-width="1.3" stroke-linecap="round"/><rect x="11.4" y="8.2" width="1.8" height="4.6" rx=".5" fill="#ff3b30"/></svg>')
# the red pin used before the camera (kept to switch back): MARK_REPLAY = MARK_PIN
MARK_PIN = ('<svg class="mk" viewBox="0 0 14 14" aria-label="from your recording"><path d="M7 .8C4.3.8 2.4 2.8 2.4 5.3c0 3.1 4.6 7.9 4.6 7.9s4.6-4.8 4.6-7.9C11.6 2.8 9.7.8 7 .8Z" fill="#ff3b30"/><circle cx="7" cy="5.3" r="1.9" fill="#fff"/><circle cx="7" cy="5.3" r=".8" fill="#ff3b30"/></svg>')
MARK_REPORT = ('<svg class="mk" viewBox="0 0 12 12" aria-label="from the match report"><path d="M8.4 1.5l2.1 2.1-6.3 6.3'
               '-2.8.7.7-2.8z" fill="none" stroke="#ffb547" stroke-width="1.3" stroke-linejoin="round"/>'
               '<path d="M7.2 2.7l2.1 2.1" stroke="#ffb547" stroke-width="1.3"/></svg>')


def _who(name, team) -> str:
    return f'<span class="{_e(team or "")}">{_e(name or "someone")}</span>'


def _ev_text(e: dict) -> str:
    """One event of the match report as a line: who did what to whom."""
    if e["type"] == "plant":
        return f'{_who(e["by"], e["by_team"])} planted the defuser'
    if e["type"] == "defuse":
        return f'{_who(e["by"], e["by_team"])} defused'
    if e["type"] == "death":
        return f'{_who(e["target"], e["target_team"])} died'
    hs = ' <span class="dim">headshot</span>' if e.get("headshot") else ""
    return f'{_who(e["by"], e["by_team"])} {"downed" if e["type"] == "down" else "killed"} {_who(e["target"], e["target_team"])}{hs}'


def _report_rows(intel: dict | None, rows: list[dict]) -> dict:
    """Round -> the match report's events with their time in the recording (r6playbook.dissect.place)."""
    if not intel:
        return {}
    from .dissect import place
    by_round: dict = {}
    for r in rows:
        by_round.setdefault(str(r.get("round")), []).append(r)
    out = {}
    for x in intel.get("rounds") or []:
        evs = [dict(e) for e in x["events"]]
        for e, t in zip(evs, place(evs, by_round.get(str(x["round"]), []))):
            e["video_s"] = t
        out[str(x["round"])] = {"events": evs, "won": x.get("won"), "win_condition": x.get("win_condition")}
    return out


def _clock(c, prep=False) -> str:
    """Round clock as m:ss ('prep 0:12' in prep); '–' when the clock wasn't on screen
    (defuser planted, death screen, round over)."""
    if isinstance(c, str) and c.startswith("plant"):
        return c
    try:
        c = int(c)
    except (TypeError, ValueError):
        return "–"
    return ("prep " if prep else "") + f"{c // 60}:{c % 60:02d}"


def _plan_clock(p: dict) -> str:
    """When a call was made: the round clock, or 'ban phase' for one made before the round."""
    return "ban phase" if p.get("phase") == "ban" else _clock(p.get("clock_s"), p.get("phase") == "prep")


def _pts(n) -> str:
    if n is None:
        return '<span class="pts na">n/a</span>'
    cls = "pos" if n > 0 else "neg" if n < 0 else "zero"
    return f'<span class="pts {cls}">{n:+d}</span>'


def _fight_checks(reasons: str) -> list[tuple[str, int, str]]:
    """'info -2: ...; engagement +3: ...' -> [(check, points, text), ...]"""
    out = []
    for part in (reasons or "").split("; "):
        m = CHECK_RE.match(part)
        if m:
            out.append((m.group(1), int(m.group(2)), part[m.end():]))
    return out


def _item_check(u: dict) -> str:
    if u.get("item") == "utility":
        return "wasted"
    return u.get("item", "other")


def _video_date(video: str | None) -> str:
    m = re.search(r"(\d{1,2})-(\d{1,2})-(\d{4})_(\d{1,2})-(\d{1,2})-(\d{1,2})", Path(video or "").name)
    if not m:
        return ""
    mo, d, y, hh, mm, _ = map(int, m.groups())
    return datetime(y, mo, d, hh, mm).strftime("%b %d, %Y · %H:%M")


# ---- pieces --------------------------------------------------------------------------------
def _stages(checks) -> list[tuple[str, int, list]]:
    """A play's checks grouped by stage, in play order: [(stage, points, checks), ...]."""
    from .plays import STAGES, stage_of
    groups: dict = {}
    for c in checks:
        groups.setdefault(stage_of(c[0]) or "fight", []).append(c)
    return [(s, sum(p for _, p, _ in groups[s]), groups[s]) for s in STAGES if s in groups]


def _entries(fights, items, action_start=None, plays=None):
    """Everything scored or worth listing, one dict per line: plays (one per fight) and items."""
    action_start = action_start or {}
    play_no = {p["fight"]: p["play"] for p in plays or []}
    out = []
    for f in fights:
        n = play_no.get(f["fight"])
        what = (f"Play {n} · " if n else "") + f"Fight #{f['fight']} · {f['room'] or 'room unknown'}"
        detail = f"{f['outcome']}" + (f" · {f['kills']} kill(s)" if f.get("kills") else "")
        if f.get("team_alive") not in (None, "") and f.get("enemies_alive") not in (None, ""):
            detail += f" · {f['team_alive']}v{f['enemies_alive']}"          # the numbers going in
        clock = f["clock"]
        if clock in (None, "") and f.get("after_plant_s") not in (None, ""):
            clock = f"plant +{int(f['after_plant_s'])}s"     # the defuser icon replaces the clock
        out.append({"round": f["round"], "t": f["start_s"], "end": f.get("end_s"), "clock": clock, "what": what,
                    "detail": detail, "score": f.get("score"),
                    "checks": _fight_checks(f.get("reasons", "")), "play": n is not None,
                    "note": f.get("reasons", "") if f.get("score") is None else ""})
    for u in items:
        c = _item_check(u)
        name = CHECK_NAMES.get(c, c)
        if c == "wasted" and u["score"] >= 0:
            name = f"{u.get('gadget') or 'Grenade'} used"
        out.append({"round": u["round"], "t": u["video_s"], "clock": u.get("clock"),
                    "what": name, "detail": "", "score": u["score"],
                    "checks": [(c, u["score"], u["reasons"])], "note": "", "play": False})
    for e in out:
        a = action_start.get(e["round"])
        e["prep"] = a is not None and e["t"] < a
    return sorted(out, key=lambda x: x["t"])


def _by_check(entries) -> list[tuple[str, int, int, int]]:
    acc = defaultdict(lambda: [0, 0, 0])
    for e in entries:
        if e["score"] is None:
            continue
        for c, p, _ in e["checks"]:
            a = acc[c]
            a[0] += p
            a[1] += p > 0
            a[2] += p < 0
    order = list(CHECK_NAMES)
    return sorted(((c, *v) for c, v in acc.items() if v[1] or v[2]),
                  key=lambda x: order.index(x[0]) if x[0] in order else 99)


def _timeline(rnd, rows, events, fights, brs=()) -> str:
    """SVG: the round from prep to the end, three lanes (fights, drone/cams, utility & intel).
    The ban phase after it (brs, r6playbook.rounds.breaks) isn't part of it."""
    from .rounds import break_at
    rr = [r for r in rows if r.get("round") == rnd and break_at(brs, r["video_s"]) is None]
    if not rr:
        return ""
    t0, t1 = rr[0]["video_s"], rr[-1]["video_s"]
    if t1 - t0 < 5:
        return ""
    W, left, right = 920, 92, 12
    lanes = [("Fights", 30), ("Drone / cams", 62), ("Utility & intel", 92)]
    H = 122

    def x(t):
        return left + (t - t0) / (t1 - t0) * (W - left - right)

    s = [f'<svg viewBox="0 0 {W} {H}" class="tl" role="img" aria-label="Round {rnd} timeline">']
    for name, y in lanes:
        s.append(f'<text x="8" y="{y + 4}" class="lane">{name}</text>'
                 f'<line x1="{left}" x2="{W - right}" y1="{y}" y2="{y}" class="rail"/>')
    act = next((r["video_s"] for r in rr if r.get("phase") == "action"), None)
    if act is not None and act > t0:
        s.append(f'<rect x="{left}" y="12" width="{x(act) - left:.1f}" height="{H - 30}" class="prep"/>'
                 f'<text x="{(left + x(act)) / 2:.1f}" y="{H - 6}" class="tick" text-anchor="middle">prep</text>')
    # clock ticks every 30 s of the action phase
    seen = set()
    for r in rr:
        c = r.get("clock_s")
        if r.get("phase") == "action" and isinstance(c, int) and c % 30 == 0 and c < 180 and c not in seen:
            seen.add(c)
            s.append(f'<line x1="{x(r["video_s"]):.1f}" x2="{x(r["video_s"]):.1f}" y1="14" y2="{H - 22}" class="grid"/>'
                     f'<text x="{x(r["video_s"]):.1f}" y="{H - 6}" class="tick" text-anchor="middle">{_clock(c)}</text>')
    # drone / camera spans
    on = None
    for r in rr + [{"video_s": t1, "drone_view": 0}]:
        if r.get("drone_view") and on is None:
            on = r["video_s"]
        elif not r.get("drone_view") and on is not None:
            s.append(f'<rect x="{x(on):.1f}" y="{lanes[1][1] - 6}" width="{max(2, x(r["video_s"]) - x(on)):.1f}" '
                     f'height="12" rx="3" class="drone"><title>on a drone/camera {r["video_s"] - on:.0f} s</title></rect>')
            on = None
    ev = [e for e in events if e.get("round") == rnd]
    y3 = lanes[2][1]
    for e in ev:
        X = x(e["video_s"])
        tip = f'{_clock(e.get("clock_s"))} {e["event"].replace("_", " ")} {e.get("detail", "")}'
        dt = _t(e["video_s"])
        if e["event"] == "secondary_gadget_used":
            s.append(f'<rect x="{X - 5:.1f}" y="{y3 - 5}" width="10" height="10" transform="rotate(45 {X:.1f} {y3})" '
                     f'class="gadget"{dt}><title>{_e(tip)}</title></rect>')
        elif e["event"] == "unique_gadget_used":
            s.append(f'<path d="M{X:.1f},{y3 - 6} L{X + 6:.1f},{y3 + 5} L{X - 6:.1f},{y3 + 5} Z" class="unique"{dt}>'
                     f'<title>{_e(tip)}</title></path>')
        elif e["event"] == "lion_scan":
            s.append(f'<circle cx="{X:.1f}" cy="{y3}" r="6" class="scan"{dt}><title>{_e("Lion scan (" + e.get("detail", "") + ")")}</title></circle>')
        elif e["event"] == "drone_lost":
            s.append(f'<text x="{X:.1f}" y="{lanes[1][1] + 4}" class="lost" text-anchor="middle"{dt}>✕<title>drone destroyed</title></text>')
        elif e["event"] == "death":
            s.append(f'<text x="{X:.1f}" y="{lanes[0][1] + 5}" class="dead" text-anchor="middle"{dt}>✕<title>{_e("you died: " + e.get("detail", ""))}</title></text>')
    for f in (f for f in fights if f["round"] == rnd):
        X = x(f["start_s"])
        sc = f.get("score")
        cls = "na" if sc is None else "pos" if sc > 0 else "neg" if sc < 0 else "zero"
        r = 7 if sc is None else min(13, 7 + abs(sc))
        tip = (f"Fight #{f['fight']} · {f['room'] or '?'} · {f['outcome']} · "
               + ("not scored" if sc is None else f"{sc:+d}"))
        s.append(f'<circle cx="{X:.1f}" cy="{lanes[0][1]}" r="{r}" class="f {cls}"{_t(f["start_s"])}><title>{_e(tip)}</title></circle>')
    s.append("</svg>")
    return "".join(s)


CSS = """.plan{font-size:13px;margin:-4px 0 8px}.plan b{color:#d98e1a}.planrow td{color:#d98e1a}
.mk{width:12px;height:12px;vertical-align:-1px;margin-right:6px;flex:none}
.marks{display:flex;gap:18px;flex-wrap:wrap;font-size:13px;color:var(--mut);margin:-4px 0 12px}.marks .ok{color:#3ddc97}
tr.rep td{color:var(--mut)}tr.rep.me td{font-weight:600;color:inherit}.us{color:#3ddc97}.them{color:#ff6b5b}
.conf{font-size:12.5px;color:#3ddc97;margin-top:4px}
.in-app [data-t]{cursor:pointer}.in-app tr[data-t]:hover,.in-app .play[data-t]:hover{background:rgba(127,127,127,.12)}

:root{--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--mut:#5b6470;--line:#e3e6ea;--pos:#1f8a70;--neg:#c8553d;
--zero:#8a929c;--accent:#3d5a80;--drone:#9bb7d4;--gadget:#e0a100;--scan:#7b5ea7;--prep:rgba(61,90,128,.06)}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1e23;--ink:#e8eaed;--mut:#9aa3ad;--line:#2b3038;
--pos:#3fbf9a;--neg:#e8775f;--zero:#7d8590;--accent:#8fb0d9;--drone:#4f6f93;--gadget:#e8b43a;--scan:#a88bd6;--prep:rgba(143,176,217,.07)}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:28px;margin:0}h2{font-size:18px;margin:34px 0 12px}h3{font-size:16px;margin:0}
.sub{color:var(--mut);margin-top:4px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:12px;margin-top:20px}
.tile .v{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums}.tile .k{color:var(--mut);font-size:13px}
.rounds{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px}
.rnd{text-align:center}.rnd .n{font-weight:600}.rnd .s{color:var(--mut);font-size:13px}.rnd .pts{font-size:22px}
.pts{font-weight:650;font-variant-numeric:tabular-nums}.pos{color:var(--pos)}.neg{color:var(--neg)}.zero,.na{color:var(--zero)}
.plays{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:700px){.plays{grid-template-columns:1fr}}
.play{display:flex;gap:12px;padding:10px 0;border-top:1px solid var(--line)}.play:first-of-type{border-top:0}
.play .pts{min-width:38px;font-size:18px}.meta{color:var(--mut);font-size:13px}
table{width:100%;border-collapse:collapse}td,th{padding:7px 8px;border-top:1px solid var(--line);text-align:left;vertical-align:top}
th{font-size:12px;color:var(--mut);font-weight:600;border-top:0}td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.bar{height:8px;border-radius:4px;display:inline-block;vertical-align:middle}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}.chip{font-size:12.5px;border:1px solid var(--line);border-radius:999px;padding:1px 9px}
.chip.pos{border-color:color-mix(in srgb,var(--pos) 45%,transparent)}.chip.neg{border-color:color-mix(in srgb,var(--neg) 45%,transparent)}
.chip.zero{color:var(--mut)}.dim{color:var(--mut)}
.card.ban{background:var(--prep);margin-bottom:14px}.card.ban h3{color:var(--mut)}
.rhead{display:flex;align-items:baseline;gap:12px;margin-bottom:8px}.rhead .pts{font-size:20px;margin-left:auto}
.tl{width:100%;height:auto;margin:6px 0 10px}.tl .lane{font-size:11px;fill:var(--mut)}.tl .rail{stroke:var(--line)}
.tl .grid{stroke:var(--line);stroke-dasharray:2 3}.tl .tick{font-size:10px;fill:var(--mut)}.tl .prep{fill:var(--prep)}
.tl .drone{fill:var(--drone)}.tl .gadget{fill:var(--gadget)}.tl .unique{fill:none;stroke:var(--gadget);stroke-width:2}
.tl .scan{fill:none;stroke:var(--scan);stroke-width:2}.tl .f{stroke:var(--card);stroke-width:2}.tl .f.pos{fill:var(--pos)}
.tl .f.neg{fill:var(--neg)}.tl .f.zero{fill:var(--zero)}.tl .f.na{fill:none;stroke:var(--zero);stroke-dasharray:2 2}
.tl .dead{fill:var(--neg);font-size:15px;font-weight:700}.tl .lost{fill:var(--neg);font-size:12px}
.stage{display:flex;gap:8px;align-items:baseline;margin-top:4px}.stage .sname{min-width:118px;font-size:12.5px;color:var(--mut);white-space:nowrap}
.stage .sname .pts{font-size:12.5px}.stage .chips{margin-top:0}
.legend{display:flex;flex-wrap:wrap;gap:14px;color:var(--mut);font-size:12.5px;margin-top:6px}
.foot{color:var(--mut);font-size:13px;margin-top:30px}
"""


def _lo_txt(lo) -> str:
    return f"{lo.name} ({lo.gadget})" if lo.gadget else lo.name


def _names_txt(slugs) -> str:
    """['twitch', None, 'finka'] -> 'Twitch, ?, Finka'."""
    from .operators import load
    d = load()
    return ", ".join((d["attackers"].get(s) or d["defenders"].get(s) or {}).get("name", s) if s else "?" for s in slugs)


def _team_txt(team) -> str:
    """Lineup slugs -> 'Thunderbird, Vigil, ?, Caveira, Goyo (you)'."""
    from .operators import load
    d = load()
    names = [(d["attackers"].get(s) or d["defenders"].get(s) or {}).get("name", s) if s else "?" for s in team]
    names[-1] += " (you)"
    return ", ".join(names)


def build_report(fights, items, totals, rows, events, map_name=None, video=None, loadouts=None,
                 lineups=None, plays=None, enemies=None, intel=None, plans=None, match_type=None) -> str:
    """intel: the match report's round intel (r6playbook.dissect): its events go into the play list.
    match_type: the replay's ("Ranked", "Quick Match", ...): which breaks are ban phases."""
    from .rounds import break_at, breaks
    brs = breaks(rows, match_type)
    action_start = {}
    for r in rows:
        if r.get("phase") == "action":
            action_start.setdefault(r.get("round"), r["video_s"])
    entries = _entries(fights, items, action_start, plays)
    scored = [e for e in entries if e["score"] is not None]
    match_total = sum(t["total"] for t in totals if t["total"] is not None)
    kills = sum(int(f.get("kills") or 0) for f in fights)
    clean = sum(int(f.get("clean_kills") or 0) for f in fights)
    deaths = sum(f["outcome"] in ("died", "traded") for f in fights)
    unanswered = sum(f.get("died_unanswered") is True for f in fights)
    pushes = [f for f in fights if f["side"] == "attack" and f.get("moved_in") and f.get("score") is not None]
    informed = sum(any(c == "info" and p > 0 for c, p, _ in _fight_checks(f["reasons"])) for f in pushes)
    wasted = sum(u.get("item") == "utility" and u["score"] < 0 for u in items)
    util_first = sum(any(c == "utility" and p > 0 for c, p, _ in _fight_checks(f.get("reasons", ""))) for f in fights)
    title = (map_name or "Match").replace("nighthavenlabs", "Nighthaven Labs").title()
    when = _video_date(video)

    h = ['<!doctype html><html lang="en"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>{_e(title)} · match report</title><style>{CSS}</style></head><body><main>']
    h.append(f'<h1>{_e(title)}</h1><div class="sub">{_e(when)}{" · " if when else ""}{len(totals)} rounds'
             f'</div>')

    tiles = [(_pts(match_total), "match score"), (f"{kills}", f"kills · {clean} clean"),
             (f"{deaths}", f"deaths · {unanswered} without returning fire"),
             (f"{informed}/{len(pushes)}" if pushes else "–", "attack pushes with info first"),
             (f"{util_first}", "fights with utility first"), (f"{wasted}", "grenades wasted")]
    h.append('<div class="tiles">' + "".join(f'<div class="card tile"><div class="v">{v}</div><div class="k">{_e(k)}</div></div>'
                                             for v, k in tiles) + "</div>")

    h.append('<h2>Rounds</h2><div class="rounds">')
    for t in totals:
        h.append(f'<a class="card rnd" href="#r{t["round"]}" style="text-decoration:none;color:inherit">'
                 f'<div class="n">Round {t["round"]}</div><div class="s">{_e(t["side"] or "?")}</div>{_pts(t["total"])}</a>')
    h.append("</div>")

    best = sorted([e for e in scored if e["score"] > 0], key=lambda e: -e["score"])[:3]
    worst = sorted([e for e in scored if e["score"] < 0], key=lambda e: e["score"])[:3]

    def play(e):
        chips = "".join(f'<span class="chip {"pos" if p > 0 else "neg"}">{_e(CHECK_NAMES.get(c, c))} {p:+d}</span>'
                        for c, p, _ in e["checks"] if p)
        reason = "; ".join(t for _, p, t in e["checks"] if p) or (e["checks"][0][2] if e["checks"] else "")
        return (f'<div class="play"{_t(e["t"])}>{_pts(e["score"])}<div><div>{_e(e["what"])}</div>'
                f'<div class="meta">Round {e["round"]} · {_clock(e["clock"], e["prep"])} · {_e(reason)}</div>'
                f'<div class="chips">{chips}</div></div></div>')

    h.append('<h2>Best and worst plays</h2><div class="plays">'
             f'<div class="card"><h3>Best</h3>{"".join(play(e) for e in best) or "<div class=dim>nothing scored above 0</div>"}</div>'
             f'<div class="card"><h3>Worst</h3>{"".join(play(e) for e in worst) or "<div class=dim>nothing scored below 0</div>"}</div></div>')

    checks = _by_check(entries)
    if checks:
        mx = max(abs(c[1]) for c in checks) or 1
        h.append('<h2>Where the points came from</h2><div class="card"><table><tr><th>Check</th>'
                 '<th class="num">Points</th><th></th><th class="num">Good</th><th class="num">Bad</th></tr>')
        for c, total, good, bad in checks:
            w = int(abs(total) / mx * 220)
            col = "var(--pos)" if total > 0 else "var(--neg)" if total < 0 else "var(--zero)"
            h.append(f'<tr><td>{_e(CHECK_NAMES.get(c, c))}</td><td class="num">{_pts(total)}</td>'
                     f'<td><span class="bar" style="width:{max(w, 2)}px;background:{col}"></span></td>'
                     f'<td class="num">{good}</td><td class="num">{bad}</td></tr>')
        h.append("</table></div>")

    reported = _report_rows(intel, rows)
    mark = MARK_REPLAY if reported else ""
    def round_lines(rnd):
        """The round's lines in time order: (kind, t, what) for scan entries, calls and the
        match report's events; your kills and deaths inside a fight fold into it."""
        mine_plans = [p for p in (plans or []) if str(p.get("round")) == str(rnd)]
        rep = reported.get(str(rnd), {"events": []})
        mine = [x for x in entries if x["round"] == rnd]
        lines = [("scan", x["t"], x) for x in mine]
        lines += [("plan", float(p["video_s"]), p) for p in mine_plans]
        for ev in rep["events"]:
            t = ev.get("video_s")
            own = (ev["type"] in ("kill", "down") and ev["by_me"]) or (ev["type"] in ("kill", "death") and ev["on_me"])
            host = next((x for x in mine if own and t is not None and x.get("play") and x.get("end") is not None
                         and x["t"] - 2 <= t <= float(x["end"]) + 4), None) if own else None
            if host is not None:
                host.setdefault("confirmed", []).append(ev)
            else:
                lines.append(("report", t if t is not None else 1e9, ev))
        return sorted(lines, key=lambda z: z[1])

    def chip(c, p, txt):
        return (f'<span class="chip {"pos" if p > 0 else "neg" if p < 0 else "zero"}" title="{_e(c)}">'
                f'{p:+d} {_e(txt)}</span>')

    def render(lines, since=None):
        """since: the ban phase's start; its lines show the time into it (+0:12)."""
        def into(t):
            d = max(0, int(float(t) - since))
            return f"+{d // 60}:{d % 60:02d}"
        for kind, t, e in lines:
            if since is not None and kind != "report":
                h.append(f'<tr class="{"planrow" if kind == "plan" else ""}"{_t(t)}><td>{mark}{into(t)}</td><td>'
                         + (f'⚑ &quot;{_e(e.get("text") or "")}&quot; plan: {_e(e["kind"])}' if kind == "plan"
                            else f'{_e(e["what"])}{" · " + _e(e["detail"]) if e["detail"] else ""}')
                         + f'</td><td class="num">{"" if kind == "plan" else _pts(e.get("score"))}</td></tr>')
                continue
            if kind == "plan":           # quoted first, so the app's callouts setting can hide the words
                h.append(f'<tr class="planrow"{_t(e["video_s"])}><td>{mark}{_plan_clock(e)}</td>'
                         f'<td>⚑ &quot;{_e(e.get("text") or "")}&quot; plan: {_e(e["kind"])}</td><td class="num"></td></tr>')
                continue
            if kind == "report":
                me = " me" if e["by_me"] or e["on_me"] else ""
                h.append(f'<tr class="rep{me}"{_t(e.get("video_s"))}><td>{MARK_REPORT}{_e(e.get("clock") or "")}</td>'
                         f'<td>{_ev_text(e)}</td><td class="num"></td></tr>')
                continue
            conf = "".join(f'<div class="conf">✓ report: {_ev_text(c)} <span class="dim">({_e(c.get("clock") or "")})</span></div>'
                           for c in e.get("confirmed", []))
            if e["score"] is None:
                h.append(f'<tr class="dim"{_t(e["t"])}><td>{mark}{_clock(e["clock"], e["prep"])}</td><td>{_e(e["what"])} · {_e(e["detail"])}'
                         f'{conf}</td><td class="num">–</td></tr>')
                continue
            if e["play"]:      # a play: its checks stage by stage, in the order they happened
                chips = "".join(f'<div class="stage"><span class="sname">{_e(STAGE_NAMES[s])} {_pts(p)}</span>'
                                f'<div class="chips">{"".join(chip(*c) for c in cc)}</div></div>'
                                for s, p, cc in _stages(e["checks"]))
            else:
                chips = f'<div class="chips">{"".join(chip(*c) for c in e["checks"])}</div>'
            h.append(f'<tr{_t(e["t"])}><td>{mark}{_clock(e["clock"], e["prep"])}</td><td>{_e(e["what"])}'
                     f'{" · " + _e(e["detail"]) if e["detail"] else ""}{chips}{conf}</td>'
                     f'<td class="num">{_pts(e["score"])}</td></tr>')

    # what happened in a ban phase leaves the round before it for the ban phase's own card
    per_round, in_break = {}, {}
    for t in totals:
        per_round[t["round"]] = []
        for z in round_lines(t["round"]):
            b = break_at(brs, z[1])
            (in_break.setdefault(b["before"], []) if b else per_round[t["round"]]).append(z)
    h.append("<h2>Round by round</h2>")
    if reported:
        h.append(f'<div class="marks"><span>{MARK_REPLAY} Replay: what your recording showed</span>'
                 f'<span>{MARK_REPORT} Report: the game\'s record of the match</span>'
                 '<span class="ok">✓ the report confirms it</span></div>')
    for t in totals:
        rnd = t["round"]
        b = next((x for x in brs if x["before"] == rnd), None)
        if b:
            h.append(_break_card(b))
            got = sorted(in_break.get(rnd, []), key=lambda z: z[1])
            if got:
                h.append('<table><tr><th>When</th><th>What</th><th class="num">Points</th></tr>')
                render(got, since=b["start"])
                h.append("</table>")
            else:
                h.append('<div class="dim" style="font-size:13px">Nothing said or read.</div>')
            h.append("</div>")
        lo = (loadouts or {}).get(rnd)
        h.append(f'<div class="card" id="r{rnd}" style="margin-bottom:14px"><div class="rhead"><h3>Round {rnd}</h3>'
                 f'<span class="dim">{_e(t["side"] or "?")}{" · " + _e(_lo_txt(lo)) if lo else ""}</span>{_pts(t["total"])}</div>')
        team = (lineups or {}).get(rnd)
        if team:
            h.append(f'<div class="dim" style="font-size:13px;margin:-4px 0 8px">Team: {_e(_team_txt(team))}</div>')
        foes = (enemies or {}).get(rnd)
        if foes and any(foes):
            h.append(f'<div class="dim" style="font-size:13px;margin:-4px 0 8px">Enemies seen: '
                     f'{_e(_names_txt(foes))}</div>')
        h.append(_timeline(rnd, rows, events, fights, brs))
        mine_plans = [p for p in (plans or []) if str(p.get("round")) == str(rnd)]
        if mine_plans:
            h.append('<div class="plan">⚑ Round plan: ' + " · ".join(
                f'<b>{_e(p["kind"])}</b> <span class="dim">({_e(_plan_clock(p))})</span>'
                for p in mine_plans) + "</div>")
        h.append('<table><tr><th>Clock</th><th>What</th><th class="num">Points</th></tr>')
        render(per_round[rnd])
        h.append("</table></div>")
    h.append('<div class="legend"><span>● fight (colour = score, size = how much; dashed = not scored)</span>'
             '<span>✕ your death / drone destroyed</span><span>▬ drone or camera</span><span>◆ secondary gadget</span>'
             '<span>△ unique gadget</span><span>○ Lion scan</span></div>')

    na = sum(1 for f in fights if f.get("score") is None)
    h.append(f'<div class="foot">Read from the HUD of one player\'s recording. {na} of {len(fights)} fights weren\'t '
             'scored (no contact, or a drone/camera shot). Utility checks need the loadout; gadget categories are a '
             'draft; player motion (holds) is a prototype. Generated by R6 Playbook.</div>')
    h.append(f"</main><script>{JUMP_JS}</script></body></html>")
    return "".join(h)


def _break_card(b: dict) -> str:
    """The opening of a ban phase card (the caller closes it): what it is, before which round,
    how long it took."""
    from .rounds import REGULATION
    secs = int(round(b["end"] - b["start"]))
    when = "before the match" if b["before"] == 1 else f"before round {b['before']}"
    if b["kind"] == "overtime" and b["before"] == REGULATION + 1:
        when += " · overtime starts"
    return (f'<div class="card ban" id="b{_e(b["before"])}"{_t(b["start"])}><div class="rhead"><h3>{_e(b["name"])}</h3>'
            f'<span class="dim">{_e(when)} · {secs // 60}:{secs % 60:02d}</span></div>')


def write_report(path: Path, **kw) -> Path:
    path.write_text(build_report(**kw), encoding="utf-8")
    return path
