"""Round intel from Siege's replay files, decoded by r6-dissect (github.com/ImAAhmad/r6-dissect,
a fork of redraskal/r6-dissect that reads Y11 replays; MIT). Built from source into
r6playbook/bin/r6-dissect.exe by tools/build_dissect.py.

What the app keeps of a decoded match, per round: the kill feed (kills, knock-downs, deaths),
the defuser plant and defuse, who won and how, the site, first blood, and your own round stats;
for the match, your team's stats. Same rule as r6playbook.replays: teammates by name, enemies only as
their operator ("Enemy Thorn"); positions (the fork's movements) aren't kept.

Only finished matches are decoded (r6playbook.replays.finished), never one being played. Times are
the round clock as shown (prep and action count down; after a plant, the defuser countdown);
events are kept in the order they happened.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

BIN = Path(__file__).resolve().parent / "bin" / "r6-dissect.exe"
TIMEOUT_S = 120
PLANT_S = 45            # the defuser countdown the clock shows after a plant
EVENT_TYPES = {"Kill": "kill", "DBNO": "down", "Death": "death",
               "DefuserPlantComplete": "plant", "DefuserDisableComplete": "defuse"}
WIN_CONDITIONS = {"KilledOpponents": "eliminated the other team", "SecuredArea": "secured the area",
                  "DisabledDefuser": "defused the bomb", "DefusedBomb": "defused the bomb",
                  "Time": "ran out the clock", "TimeExpired": "ran out the clock"}


def available() -> bool:
    return BIN.exists()


def decode(folder: Path, timeout: float = TIMEOUT_S) -> dict | None:
    """r6-dissect's JSON for a match folder, or None when it can't read it."""
    if not available():
        return None
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    try:
        p = subprocess.run([str(BIN), str(folder)], capture_output=True, timeout=timeout, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout.decode("utf-8", "replace"))
    except ValueError:
        return None


def _ours(rnd: dict) -> int | None:
    for i, t in enumerate(rnd.get("teams") or []):
        if (t.get("name") or "").upper() == "YOUR TEAM":
            return i
    return None


def round_intel(rnd: dict) -> dict | None:
    """One decoded round -> what the app keeps of it (see the module doc)."""
    ours = _ours(rnd)
    if ours is None:
        return None
    me = rnd.get("recordingProfileID")
    who: dict[str, dict] = {}
    for p in rnd.get("players") or []:
        name = p.get("username") or ""
        us = p.get("teamIndex") == ours
        op = ((p.get("operator") or {}).get("name") or (p.get("roleName") or "").title() or "?")
        mine = bool(me) and p.get("profileID") == me
        who[name] = {"team": "us" if us else "them", "op": op, "me": mine,
                     "label": "You" if mine else name if us else f"Enemy {op}"}

    def person(name):
        if not name:
            return "Someone", None
        w = who.get(name)
        if w is None:                    # not in the list (left the match): keep enemies anonymous
            return "Someone", None
        return w["label"], w["team"]

    events = []
    for f in rnd.get("matchFeedback") or []:
        kind = EVENT_TYPES.get((f.get("type") or {}).get("name"))
        if kind is None:
            continue
        by, by_team = person(f.get("username"))
        target, target_team = person(f.get("target"))
        if kind == "death":              # a death with no killer: the username is who died
            by, by_team, target, target_team = None, None, by, by_team
        if kind in ("plant", "defuse"):
            target, target_team = None, None
        events.append({"t": f.get("timeInSeconds"), "clock": f.get("time"), "type": kind,
                       "by": by, "by_team": by_team, "target": target, "target_team": target_team,
                       "headshot": bool(f.get("headshot")) if kind in ("kill", "down") else None,
                       "by_me": by == "You", "on_me": target == "You"})
    # kept in the replay's own order, which is the order they happened: sorting by the clock
    # would put a kill after a plant (the clock restarts at 0:45 for the defuser) too early
    # the decoder repeats some deaths (one player "dying" three times): a player dies once a round
    dead, kept = set(), []
    for e in events:
        if e["type"] in ("kill", "death") and e["target"] and e["target"] != "Someone":
            if e["target"] in dead:
                continue
            dead.add(e["target"])
        kept.append(e)
    events = kept
    teams = rnd.get("teams") or []
    won = bool(teams[ours].get("won")) if len(teams) > ours else None
    winner = next((t for t in teams if t.get("won")), {})
    cond = winner.get("winCondition")
    my_name = next((n for n, w in who.items() if w["me"]), None)
    st = next((s for s in rnd.get("stats") or [] if s.get("username") == my_name), {}) if my_name else {}
    kills = [e for e in events if e["type"] == "kill"]
    first = kills[0] if kills else None
    return {"round": (rnd.get("roundNumber") or 0) + 1, "site": rnd.get("site"),
            "role": (teams[ours].get("role") or "").lower() or None if len(teams) > ours else None,
            "won": won, "win_condition": WIN_CONDITIONS.get(cond, cond),
            "first_blood": None if first is None else {"by": first["by"], "by_team": first["by_team"],
                                                       "target": first["target"], "t": first["t"]},
            "me": {"kills": sum(e["by_me"] for e in kills), "died": any(e["on_me"] for e in events
                                                                         if e["type"] in ("kill", "death")),
                   "headshots": sum(e["by_me"] and bool(e["headshot"]) for e in kills),
                   "score": st.get("score"), "assists": st.get("assists")},
            "plant": next((e for e in events if e["type"] == "plant"), None),
            "defuse": next((e for e in events if e["type"] == "defuse"), None),
            "events": events}


def match_intel(raw: dict) -> dict | None:
    """A decoded match -> {"rounds": [...], "team_stats": [...]} (your team only, by name)."""
    rounds = [r for r in (round_intel(x) for x in raw.get("rounds") or []) if r is not None]
    if not rounds:
        return None
    first = (raw.get("rounds") or [{}])[0]
    ours = _ours(first)
    me = first.get("recordingProfileID")
    team = {p.get("username"): p.get("profileID") == me for p in first.get("players") or []
            if p.get("teamIndex") == ours}
    stats = [{"name": "You" if team[s["username"]] else s["username"], "me": team[s["username"]],
              **{k: s.get(k) for k in ("kills", "deaths", "assists", "headshots", "headshotPercentage", "dbnos")}}
             for s in raw.get("stats") or [] if s.get("username") in team]
    return {"rounds": rounds, "team_stats": stats, "version": first.get("gameVersion")}


# ---- a recorded match: events on the video, and the scan checked against the replay ------------

def place(events: list[dict], rows: list[dict]) -> list[float | None]:
    """Each event's time in the recording (s), from the scan's rows of the same round: the round
    clock it shows against the clock the scan read. Events are in the order they happened; None
    where it can't be placed. Events from Siege's game events (r6playbook.gep_match) carry their time
    in the video (video_s) and are taken as they are. When the replay's clock jumps back up, the defuser was planted (the
    clock restarts at 0:45): later events are timed from where the scan saw the plant."""
    clocks = sorted((float(r["video_s"]), int(r["clock_s"])) for r in rows
                    if r.get("phase") == "action" and r.get("clock_s") not in (None, ""))
    plant = min((float(r["video_s"]) for r in rows if str(r.get("planted")) in ("1", "True", "true")), default=None)
    if events and all(e.get("video_s") is not None for e in events):
        return [float(e["video_s"]) for e in events]      # game events: timed on the video already
    out, i, prev_t, planted, last = [], 0, None, False, None
    for e in events:
        t = e.get("t")
        if t is not None and prev_t is not None and t > prev_t + 1:
            planted = True              # the clock went back up: the defuser countdown
            if plant is not None:
                i = next((k for k in range(i, len(clocks)) if clocks[k][0] >= plant), len(clocks))
        if t is not None:
            prev_t = t
        if t is None:
            out.append(None)
            continue
        if planted and plant is None:   # planted, but the scan didn't see where: don't guess
            out.append(None)
            continue
        j = next((k for k in range(i, len(clocks)) if clocks[k][1] <= t), None)
        if j is not None:
            v, c = clocks[j]            # the first reading at or past the event's time on the clock
            got = v - (t - c)           # back by what the clock had run on, but not before the
            if j > 0:                   # reading before it (its clock was still above t)
                got = max(got, clocks[j - 1][0])
            i = j
        elif planted and plant is not None:
            got = plant + max(0, PLANT_S - t)      # no clock read after the plant: count from it
        else:
            out.append(None)
            continue
        if last is not None:
            got = max(got, last)
        out.append(round(got, 2))
        last = got
    return out


def check(intel_rounds: list[dict], fights: list[dict], scanned=None) -> list[dict]:
    """The scan's kills and deaths per round against the replay's. A kill the scan counted that the
    replay gives a teammate is usually a knock-down you made and a teammate finished. scanned: the
    round numbers the scan has (a recording that started late misses the first ones): only those."""
    from collections import defaultdict
    sk, sd = defaultdict(int), defaultdict(bool)
    for f in fights:
        r = str(f.get("round") or "")
        try:
            sk[r] += int(float(f.get("kills") or 0))
        except ValueError:
            pass
        sd[r] |= f.get("outcome") in ("died", "traded")
    out = []
    for x in intel_rounds:
        r = str(x["round"])
        if scanned is not None and r not in {str(n) for n in scanned}:
            continue
        rk, rd = x["me"]["kills"], x["me"]["died"]
        downs = sum(1 for e in x["events"] if e["type"] == "down" and e["by_me"])
        note = None
        if sk[r] != rk:
            note = (f"your recording shows {sk[r]} kill{'s' if sk[r] != 1 else ''}, the report {rk}"
                    + (f" (you knocked down {downs}: a teammate may have finished them)" if sk[r] > rk and downs else ""))
        if sd[r] != rd:
            note = (note + "; " if note else "") + ("the report has you dying" if rd else "the report has you surviving")
        out.append({"round": x["round"], "scan_kills": sk[r], "replay_kills": rk, "scan_died": sd[r],
                    "replay_died": rd, "downs": downs, "ok": note is None, "note": note})
    return out


# ---- correcting a scan with its replay ---------------------------------------------------------

MATCH_S = 4.0           # a scan pop-up and a replay event this close are the same kill


def correct_events(events: list[dict], rows: list[dict], intel_rounds: list[dict], log=print) -> tuple[list, list]:
    """The scan's kill and death events corrected by the replay, before fights are found:
    - a Kill pop-up with no replay kill of yours near it, but a knock-down of yours, becomes
      "Down" (a teammate finished them; the pop-up reader reads both as kills);
    - a replay kill of yours the scan didn't read is added (from the replay, at its moment);
    - a replay death the scan missed is added; a scan death the replay doesn't have is dropped.
    Rounds the recording doesn't have, and events the replay can't place, are left alone.
    Returns (events, [what changed])."""
    from .fights import KILL_POPUPS
    by_round: dict = {}
    for r in rows:
        by_round.setdefault(str(r.get("round") or ""), []).append(r)
    out, fixes = list(events), []
    for x in intel_rounds:
        rnd = str(x["round"])
        rows_r = by_round.get(rnd)
        if not rows_r or not any(str(e.get("round")) == rnd for e in out):
            continue
        times = place(x["events"], rows_r)
        mine = [(t, e) for e, t in zip(x["events"], times)]
        kills = [t for t, e in mine if e["type"] == "kill" and e["by_me"]]
        downs = [t for t, e in mine if e["type"] == "down" and e["by_me"]]
        death = next(((t, e) for t, e in mine if e["type"] in ("kill", "death") and e["on_me"]), None)
        if None in kills or None in downs:
            continue                    # can't place every one: matching by time would guess
        pops = sorted((e for e in out if str(e.get("round")) == rnd and e.get("event") == "popup"
                       and e.get("detail") == "Kill"), key=lambda e: e["video_s"])
        free = list(kills)
        for p in pops:
            near = [k for k in free if abs(k - p["video_s"]) <= MATCH_S]
            if near:
                free.remove(min(near, key=lambda k: abs(k - p["video_s"])))
                continue
            if any(abs(d - p["video_s"]) <= MATCH_S for d in downs):
                for q in out:           # the pop-up and its Head Shot bonus line
                    if str(q.get("round")) == rnd and q.get("event") == "popup" and q.get("detail") in KILL_POPUPS \
                            and -1.5 <= q["video_s"] - p["video_s"] <= MATCH_S:
                        q["detail"] = "Down" if q.get("detail") == "Kill" else "Head Shot (down)"
                        q["source"] = "replay"
                fixes.append(f"R{rnd} {p['video_s']:.0f}s: a knock-down, not a kill (a teammate finished them)")
        template = next(e for e in out if str(e.get("round")) == rnd)
        for k in free:
            out.append({**{f: None for f in template}, "video_s": k, "round": template["round"], "phase": "action",
                        "event": "popup", "detail": "Kill", "source": "replay"})
            fixes.append(f"R{rnd} {k:.0f}s: a kill your recording missed")
        scan_deaths = [e for e in out if str(e.get("round")) == rnd and e.get("event") == "death"]
        if x["me"]["died"] and not scan_deaths and death and death[0] is not None:
            t, e = death
            out.append({**{f: None for f in template}, "video_s": t, "round": template["round"], "phase": "action",
                        "event": "death", "detail": f"killed by {e['by'] or 'someone'}", "source": "replay"})
            fixes.append(f"R{rnd} {t:.0f}s: your death (your recording missed it)")
        elif not x["me"]["died"] and scan_deaths:
            for e in scan_deaths:
                out.remove(e)
            fixes.append(f"R{rnd}: you survived (your recording showed a death)")
    out.sort(key=lambda e: e["video_s"])
    for f in fixes:
        log("replay: " + f)
    return out, fixes
