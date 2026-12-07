"""Turn per-frame readings into a clean, time-ordered event list."""
from __future__ import annotations

MAX_CLOCK = 180  # action phase is 3:00; prep is 0:45. Larger reads are OCR garbage.
SCAN_GAP = 3.0
STATUS_GAP = 1.5   # a status icon missing this long (a flicker, a full-screen effect) ends it
ALERT_GAP = 3.0    # the alert line flickers; the same message this soon after is the same alert
ALERT_EVENTS = ("lion_pinged", "spotted_by_scan", "revealed_to_deimos")   # a Lion scan icon gone this long means the next one is a new scan
POPUP_GAP = 2.0  # a pop-up must be gone this long before the same text counts as a new one

from .rounds import segment  # noqa: E402


def stable(seq, n: int = 2):
    """Keep a value only once it repeats n samples in a row; otherwise carry the last good one."""
    out, last = [], None
    for i, v in enumerate(seq):
        win = seq[i - n + 1:i + 1] if i >= n - 1 else []
        if len(win) == n and all(x == win[0] for x in win) and win[0] not in (None, ""):
            last = win[0]
        out.append(last)
    return out


def detect_side(rows) -> str | None:
    """Attack or defense for one round's rows.

    Best signal: the prep phase. Attackers spend it on a drone, defenders on foot setting up
    (on the Kanal match: 90/90 prep frames on a drone in attack rounds, 0/90 in defense).
    Fallback when there's no prep footage: the attack HUD shows two counter rows (G gadget
    above, drones below), defense only the lower one. Needs enough frames to decide."""
    prep = [r for r in rows if r.get("phase") == "prep"]
    if len(prep) >= 10:
        on_drone = sum(1 for r in prep if r.get("drone_view")) / len(prep)
        return "attack" if on_drone > 0.5 else "defense"
    on_foot = [r for r in rows if not r["drone_view"]]
    readable = [r for r in on_foot if r.get("row_lower") is not None]
    if len(readable) < 10:
        return None
    upper = sum(r.get("row_upper") is not None for r in readable)
    return "attack" if upper / len(readable) > 0.5 else "defense"


def _clock(r):
    """The clock on screen, else the estimate (see estimate_clock)."""
    return r["clock_s"] if r.get("clock_s") is not None else r.get("clock_est")


KF_WITNESS_S = 2.0   # a kill feed entry up to this long after a banner still backs it up
BANNER_SURE = 4      # a banner read the same this many frames in a row needs no witness (the
                     # misreads seen were 2 frames; real banners stay ~2 s)


def apply_versus(rows: list[dict], kf: list[dict] | None = None) -> None:
    """The "N VS M" banner shown after each death has the exact counts (your team first).
    Deaths only go one way in a round, so a banner reading caps the roster-based counts from
    then on.

    OCR can misread the banner the same way twice (Bank R1: "2 VS 5" read as 2v3, which wiped
    out two enemies who were alive). So where kill feed entries are known (kf, from
    r6playbook.killfeed), a banner that has more dead on a side than that side's roster shows is
    only taken when the kill feed (plus players who left) has that many deaths too, or when it
    was read the same BANNER_SURE frames in a row. Without kill feed data, the banner is taken
    as read, as before."""
    import re
    rnd, cap, start = None, None, None
    for i, r in enumerate(rows):
        if r.get("round") != rnd:
            rnd, cap, start = r.get("round"), None, r["video_s"]
        m = re.fullmatch(r"([0-5])v([0-5])", r.get("versus") or "")
        if m and i + 1 < len(rows) and rows[i + 1].get("versus") == r["versus"]:   # read twice: trusted
            n, k = int(m.group(1)), int(m.group(2))
            run = 1
            while i + run < len(rows) and rows[i + run].get("versus") == r["versus"]:
                run += 1
            if kf is not None and run < BANNER_SURE:
                t = r["video_s"]
                seen = {s: sum(1 for x in kf if x["side"] == s and start <= x["video_s"] <= t + KF_WITNESS_S) for s in "EA"}
                seen["E"] += (r.get("enemies_stable") or "").count("L")       # players who left: out, no kill
                seen["A"] += (r.get("team_roster") or "").count("L")
                team_dead = 5 - r["team_alive"] if r.get("team_alive") is not None else 0
                enemy_dead = 5 - r["enemies_alive"] if r.get("enemies_alive") is not None else 0
                if 5 - n > max(team_dead, seen["A"]):
                    n = 5 - team_dead if r.get("team_alive") is not None else 5
                if 5 - k > max(enemy_dead, seen["E"]):
                    k = 5 - enemy_dead if r.get("enemies_alive") is not None else 5
            cap = (min(n, cap[0]), min(k, cap[1])) if cap else (n, k)
        if cap:
            if r.get("team_alive") is not None or r.get("team_roster"):
                r["team_alive"] = min(cap[0], r.get("team_alive") if r.get("team_alive") is not None else 5)
            if r.get("enemies_alive") is not None:
                r["enemies_alive"] = min(cap[1], r["enemies_alive"])


def killfeed_deaths(rows: list[dict]) -> list[dict] | None:
    """Deaths from the kill feed entries (r6playbook.killfeed, rows' kf_boxes), in the live round
    only. None when the rows have no kill feed boxes (older scans, no HUD model)."""
    from .killfeed import frames_from_rows, kills
    frames = frames_from_rows(rows)
    if not frames:
        return None
    import bisect
    times = [r["video_s"] for r in rows]

    def row_at(t):
        return rows[max(0, bisect.bisect_right(times, t) - 1)]

    out = []
    for k in kills(frames, live_at=lambda t: row_at(t).get("phase") == "action"):
        r = row_at(k["video_s"])
        out.append({**k, "round": r.get("round"), "clock_s": _clock(r), "phase": r.get("phase")})
    return out


HEALTH_CONFIRM_S = 2.0   # a lower health reading is confirmed by the next reading within this


def confirm_health_drops(rr: list[dict]) -> None:
    """Health after a hit is often readable only once or twice, and each reading differs (the
    number turns red and keeps falling: 100 -> 63 -> 37). Requiring two equal readings in a
    row then hides the damage. Health only goes down in a fight, so a lower reading counts once
    the next reading within HEALTH_CONFIRM_S s is no higher; it then holds until a higher value
    is confirmed the usual way (a heal)."""
    cur, st_then = None, None
    for i, r in enumerate(rr):
        st, raw = r.get("health_stable"), r.get("health")
        if cur is not None and st is not None and st != st_then and st > cur:
            cur = None                                  # a new higher value confirmed: healed
        if raw is not None and (cur if cur is not None else st) is not None and raw < (cur if cur is not None else st):
            nxt = next((x.get("health") for x in rr[i + 1:] if x.get("health") is not None
                        and x["video_s"] - r["video_s"] <= HEALTH_CONFIRM_S), None)
            if nxt is not None and nxt <= raw:
                if cur is None:
                    st_then = st                        # the (lagging) value before the drop
                cur = raw
        if cur is not None:
            r["health_stable"] = min(cur, st) if st is not None else cur


MAX_FIRE_RATE = 15   # rounds per second: no gun empties a magazine faster than this
RELOAD_S = 5.0       # a reload refills the magazine within this


def chambered_reloads(rr: list[dict], key: str) -> int:
    """Reloading early, the game shows just the round in the chamber ("1") until the new
    magazine is in: 21 -> 18 -> 1 -> 21 is 3 shots and a reload, not 20 shots. A drop to exactly
    1 that's faster than any gun can fire, with the magazine refilled within RELOAD_S, is that
    display: the reading is set back to the last count. Returns how many readings were fixed."""
    n, last, last_t = 0, None, None
    for i, r in enumerate(rr):
        v = r.get(key)
        if v is None:
            continue
        if v == 1 and last is not None and last > 2:
            dt = max(r["video_s"] - last_t, 0.01)
            refill = next((x for x in rr[i + 1:] if x["video_s"] - r["video_s"] <= RELOAD_S
                           and x.get(key) is not None and x[key] > 1), None)
            if (last - 1) > MAX_FIRE_RATE * dt + 1 and refill is not None:
                r[key] = last          # hold the count: no shots, the reload shows when it refills
                n += 1
                continue
        last, last_t = v, r["video_s"]
    return n


EST_GAP = 15   # seconds: how far a missing clock may be worked out from the nearest reading


def estimate_clock(rows) -> None:
    """Adds 'clock_est': the round clock, also where it isn't on screen. The death card,
    kill-cam and scoreboard cover it, often right at the moment that matters (a death, a
    kill). Within a phase the clock falls one second per second, so a missing value is the
    nearest reading in the same round and phase (within EST_GAP s, the one before preferred)
    moved by the time in between. clock_s itself is left alone: elsewhere a missing clock
    means the defuser timer has replaced it."""
    prev: dict = {}
    for r in rows:
        key = (r.get("round"), r.get("phase"))
        if r.get("clock_s") is not None:
            prev[key] = r
            r["clock_est"] = r["clock_s"]
            continue
        p = prev.get(key)
        if p is not None and r["video_s"] - p["video_s"] <= EST_GAP:
            r["clock_est"] = max(0, round(p["clock_s"] - (r["video_s"] - p["video_s"])))
        else:
            r["clock_est"] = None
    nxt: dict = {}
    for r in reversed(rows):
        key = (r.get("round"), r.get("phase"))
        if r.get("clock_s") is not None:
            nxt[key] = r
        elif r["clock_est"] is None:
            n = nxt.get(key)
            if n is not None and n["video_s"] - r["video_s"] <= EST_GAP:
                r["clock_est"] = round(n["clock_s"] + (n["video_s"] - r["video_s"]))


def build(rows, side: str | None = None, round_sides: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Adds derived columns to rows (in place) and returns (rows, events sorted by time).

    Rows get 'round', 'phase' and 'side'. With side=None the side is decided per round (a
    match switches sides); a given side applies to every row (e.g. a short clip).
    round_sides overrides the detected side of single rounds (known from the operator played)."""
    for r in rows:
        if r.get("clock_s") is not None and r["clock_s"] > MAX_CLOCK:
            r["clock_s"] = None
    segment(rows)
    estimate_clock(rows)
    sides = {}
    if side is None:
        by_round: dict = {}
        for r in rows:
            by_round.setdefault(r["round"], []).append(r)
        sides = {k: detect_side(v) for k, v in by_round.items()}
        sides.update(round_sides or {})
    for r in rows:
        r["side"] = side or sides.get(r["round"])
    # Defense has one gadget row (G), level with weapon 1 or weapon 2 depending on the
    # operator's HUD, so per round use whichever row actually shows a counter more often.
    def_row: dict = {}
    for r in rows:
        if r["side"] == "defense" and not r["drone_view"]:
            c = def_row.setdefault(r["round"], {"row_upper": 0, "row_lower": 0})
            for k in c:
                c[k] += r.get(k) is not None
    for r in rows:
        side_r = r["side"]
        # Counter rows depend on side: attack = G above, drones below; defense = see above.
        if side_r == "attack":
            row_k = "row_upper"
            r["secondary"], r["drones"] = r.get("row_upper"), r.get("row_lower")
        elif side_r == "defense":
            c = def_row.get(r["round"], {})
            row_k = max(c, key=c.get) if c else "row_lower"
            r["secondary"], r["drones"] = r.get(row_k), None
        else:
            row_k = None
            r["secondary"], r["drones"] = None, None
        r["secondary_row"] = row_k   # which counter row holds the G gadget (its icon is left of it)
        if r["drone_view"]:  # counters are hidden/moved while on a drone or camera
            for k in ("unique", "secondary", "drones", "health", "ammo_1", "ammo_2"):
                r[k] = None

    # Where the player is: the callout names the drone's/camera's location while on one, so
    # the player's own room only comes from on-foot frames (carried across drone time).
    for r in rows:
        r["room"] = None if r["drone_view"] else r.get("callout")
    by_round: dict = {}
    for r in rows:
        by_round.setdefault(r.get("round"), []).append(r)
    for rr in by_round.values():   # never carry a room over into the next round
        for r, v in zip(rr, stable([r.get("room") for r in rr], 2)):
            r["room_stable"] = v

    for rr in by_round.values():
        for k in ("ammo_1", "ammo_2"):
            chambered_reloads(rr, k)
    for k in ("unique", "secondary", "drones", "callout", "health", "ammo_1", "ammo_2"):
        for rr in by_round.values():   # each round starts fresh (health, ammo, gadgets reset)
            for r, v in zip(rr, stable([r.get(k) for r in rr], 2)):
                r[k + "_stable"] = v
    for rr in by_round.values():
        confirm_health_drops(rr)

    events: list[dict] = []

    def ev(r, name, detail=""):
        events.append({"video_s": r["video_s"], "clock_s": _clock(r), "round": r.get("round"),
                       "phase": r.get("phase"), "event": name, "detail": detail})

    # Enemy roster: a state counts once it holds for 2 samples. Deaths are permanent within a
    # round, so a D stays D even if the top bar is hidden or misread (death cam, scoreboard);
    # an all-unknown roster means a new round and clears them.
    # A player who left the match (L, the plug icon) is out too: the game's banner counts them
    # out. They stay out for the round, like the dead.
    # A new round (its number, or an all-unknown roster) clears them; with players who left,
    # a new round's roster starts "UUULL", never "UUUUU".
    last, prev, dead, gone, rnd = None, None, set(), set(), None
    for i, r in enumerate(rows):
        if r.get("round") != rnd and r.get("round") is not None:
            rnd = r.get("round")
            dead.clear()
            gone.clear()
        if i and r["enemies"] == rows[i - 1]["enemies"]:
            last = r["enemies"]
            if last == "UUUUU":
                dead.clear()
                gone.clear()
            dead |= {n for n, c in enumerate(last) if c == "D"}
            gone |= {n for n, c in enumerate(last) if c == "L"} - dead
        if last is None:   # nothing confirmed yet (start of the footage): unknown, not "UUUUU"
            r["enemies_stable"] = r["enemies_known"] = r["enemies_alive"] = r["enemies_known_alive"] = None
            continue
        e = "".join("D" if n in dead else "L" if n in gone else c for n, c in enumerate(last))
        r["enemies_stable"] = e
        r["enemies_known"] = sum(c in "KD" for c in e)
        r["enemies_alive"] = 5 - e.count("D") - e.count("L")
        r["enemies_known_alive"] = e.count("K")
        if prev is not None:
            for n, (pa, pb) in enumerate(zip(prev, e), 1):
                if pa == "U" and pb == "K":
                    ev(r, "enemy_known", f"slot {n}")
                if pa != "D" and pb == "D":
                    ev(r, "enemy_down", f"slot {n}, {r['enemies_alive']} alive")
                if pa not in "DL" and pb == "L":
                    ev(r, "enemy_left", f"slot {n}, {r['enemies_alive']} alive")
        if last is not None:
            prev = e

    # Your own team's roster (top left), read the same way: a dead teammate (you included)
    # keeps an X under their icon for the rest of the round. Checked against the game's own
    # "N VS M" banner on the 2026-11-25 Bank match: 18 of 18.
    last, prev_alive, dead, rnd = None, None, set(), None
    for i, r in enumerate(rows):
        t = r.get("team_roster") or ""
        if r.get("round") != rnd:
            rnd, last, prev_alive, dead = r.get("round"), None, None, set()
        if len(t) == 5 and i and t == (rows[i - 1].get("team_roster") or ""):
            last = t
            new = {n for n, c in enumerate(t) if c == "D"} - dead
            left = {n for n, c in enumerate(t) if c == "L"} - dead
            dead |= new | left
            if prev_alive is not None:
                for n in sorted(new):
                    ev(r, "ally_down", f"slot {n + 1}, {5 - len(dead)} alive")
                for n in sorted(left):
                    ev(r, "ally_left", f"slot {n + 1}, {5 - len(dead)} alive")
        r["team_alive"] = None if last is None else 5 - len(dead)
        if last is not None:
            prev_alive = r["team_alive"]

    kf = killfeed_deaths(rows)
    apply_versus(rows, kf)
    for k in kf or []:
        events.append({"video_s": k["video_s"], "clock_s": k["clock_s"], "round": k["round"], "phase": k["phase"],
                       "event": "kf_enemy_down" if k["side"] == "E" else "kf_ally_down",
                       "detail": f"kill feed ({k['seen']} frames, {k['conf']:.2f})"})

    prev_drone, prev_death = 0, ""
    prev = {"unique": None, "secondary": None, "drones": None, "callout": None}
    last_pop: dict[str, float] = {}
    kill_stack = 0
    planted_rounds: set = set()
    prev_planted = None
    rnd, drone_room, last_scan = None, "", -1e9
    killer_due = False
    events.extend(status_events(rows))
    for r in rows:
        if r["drone_view"] and r.get("callout"):
            drone_room = r["callout"]          # where the drone is (last read)
        elif not r["drone_view"]:
            drone_room = ""
        if r.get("round") != rnd:   # gadget counts reset each round
            rnd = r.get("round")
            prev.update(unique=None, secondary=None, drones=None)
        if r["drone_view"] != prev_drone:
            ev(r, "drone_on" if r["drone_view"] else "drone_off", r.get("callout") or "")
            prev_drone = r["drone_view"]
        # Lion scan icon under the header: one event per scan (the icon dims on some frames
        # as the pulse ring passes over it). Attack: a teammate's scan; defense: the enemy's.
        # on defense a scan with the status column reads the enemy's Lion from the status slots
        # (status_events), so the old icon under the header is only kept for older scans
        if r.get("lion_scan") and not (r.get("side") == "defense" and r.get("status") is not None):
            if r["video_s"] - last_scan > SCAN_GAP:
                ev(r, "lion_scan", "teammate" if r.get("side") == "attack" else
                   "enemy" if r.get("side") == "defense" else "")
            last_scan = r["video_s"]
        # the defuser went down: the clock box turned red (once a round; needs two frames so a
        # red flash can't fake it)
        if r.get("planted") and prev_planted and r.get("round") not in planted_rounds:
            planted_rounds.add(r.get("round"))
            ev(prev_planted, "plant", "")
        prev_planted = r if r.get("planted") else None
        # the drone being watched was destroyed: an enemy is near it (attack only; the
        # defender camera switcher looks different)
        if r.get("drone_lost") and r.get("side") == "attack":
            ev(r, "drone_lost", drone_room)
        if r.get("death") and not prev_death:
            ev(r, "death", "killed by " + r["death"])
            killer_due = True
        if r.get("death_op") and r.get("death") and killer_due:
            ev(r, "killer", r["death_op"])     # the killer's operator, from the death card
            killer_due = False
        prev_death = r.get("death") or ""
        for k in ("unique", "secondary", "drones"):
            v = r[k + "_stable"]
            if v is not None and prev[k] is not None and v < prev[k]:
                ev(r, "drone_thrown" if k == "drones" else f"{k}_gadget_used", f"{prev[k]}->{v}")
            if v is not None:
                prev[k] = v
        v = r["callout_stable"]
        if v and v != prev["callout"]:
            ev(r, "location", v)
            prev["callout"] = v
        # OCR misses a pop-up line on some frames, so one pop-up flickers in and out; it's
        # only new once it's been gone for POPUP_GAP s.
        labels = [x for x in (r.get("popups") or "").split("|") if x]
        for p in sorted(set(labels) - {"Kill"}):
            if r["video_s"] - last_pop.get(p, -1e9) > POPUP_GAP:
                ev(r, "popup", p)
            last_pop[p] = r["video_s"]
        # Kills stack: a second kill adds a second "Kill" entry above the first. A new kill
        # is the number of Kill lines going up while the stack is showing.
        n = labels.count("Kill")
        if n:
            if r["video_s"] - last_pop.get("Kill", -1e9) > POPUP_GAP:
                kill_stack = 0
            for _ in range(n - kill_stack):
                ev(r, "popup", "Kill")
            kill_stack = max(kill_stack, n)
            last_pop["Kill"] = r["video_s"]

    # Health and ammo: a drop counts once the lower value holds for 2 samples, but the event
    # is dated to the first sample that showed it, which is when the shooting/damage started.
    for k, name in (("health", "damage"), ("ammo_1", "shots"), ("ammo_2", "shots")):
        prev_v, first_below, rnd = None, None, None
        for r in rows:
            raw, v = r.get(k), r.get(k + "_stable")
            if r.get("round") != rnd:   # new round: never compare with the last one
                prev_v, first_below, rnd = None, None, r.get("round")
            if k != "health" and r.get("health") is None:
                # no health on screen = not the player's HUD (scoreboard, location vote, death
                # cam): a number read in the ammo box there isn't ammo
                continue
            if prev_v is not None and raw is not None and raw < prev_v and first_below is None:
                first_below = r
            if v is not None and prev_v is not None and v != prev_v:
                if v < prev_v:
                    t = first_below or r
                    detail = f"{prev_v}->{v}" if k == "health" else f"weapon {k[-1]}: {prev_v}->{v}"
                    events.append({"video_s": t["video_s"], "clock_s": _clock(t),
                                   "round": t.get("round"), "phase": t.get("phase"),
                                   "event": name, "detail": detail})
                elif k != "health":
                    ev(r, "reload", f"weapon {k[-1]}: {prev_v}->{v}")
                first_below = None
            if v is not None:
                prev_v = v
                if raw is not None and raw >= prev_v:
                    first_below = None

    # (kill feed deaths: kf_enemy_down / kf_ally_down from tracked entries, r6playbook.killfeed;
    # they back up the banner. killfeed_events below is the older frame-count method)
    events.sort(key=lambda e: e["video_s"])  # stable sort keeps same-frame order
    return rows, events


KF_HOLD = 2.5    # s a kill feed count must stay lower before it counts as dropped (entries last ~5 s)


def killfeed_events(rows: list[dict]) -> list[dict]:
    """Deaths from the kill feed (the HUD model's 'killfeed' column: E an enemy died, A someone
    on the player's team, the player included). A new entry is a type's count going above the
    most it's been over the last KF_HOLD s, confirmed by the next frame: a model miss for a
    frame or two isn't an entry scrolling off and coming back. Only frames of the live round
    count (clock, health or the planted defuser on screen): kill cams and the round-end
    screens show the feed again. Each round starts at 0 and has at most 5 of each.
    'ally_down' is new information: the roster at the top shows the enemy team, not ours."""
    out = []
    rnd, seen, total = None, [], {"A": 0, "E": 0}
    live = [r for r in rows if r.get("killfeed") is not None
            and (r.get("clock_s") is not None or r.get("health") is not None or r.get("planted"))]
    for i, r in enumerate(live):
        if r.get("round") != rnd:
            rnd, seen, total = r.get("round"), [], {"A": 0, "E": 0}
        kf = r["killfeed"]
        seen = [(t, k) for t, k in seen if r["video_s"] - t <= KF_HOLD]
        nxt = next((x["killfeed"] for x in live[i + 1:i + 2] if x.get("round") == rnd), None)
        for k, name in (("A", "ally_down"), ("E", "kf_enemy_down")):
            n = kf.count(k)
            before = max((c.count(k) for _, c in seen), default=0)
            confirmed = nxt is None or nxt.count(k) >= n
            if n > before and confirmed:
                for _ in range(min(n - before, 5 - total[k])):
                    total[k] += 1
                    out.append({"video_s": r["video_s"], "clock_s": _clock(r), "round": r.get("round"),
                                "phase": r.get("phase"), "event": name, "detail": "kill feed"})
        if nxt is None or all(nxt.count(k) >= kf.count(k) for k in "AE"):
            seen.append((r["video_s"], kf))
    return out


def status_events(rows: list[dict]) -> list[dict]:
    """Status-slot icons and alert-line messages (r6playbook.status) as events:
    'debuff' / 'buff' when an icon appears (detail: its name), 'debuff_end' / 'buff_end' when it's
    gone for STATUS_GAP s, and one event per alert message (lion_pinged, spotted_by_scan,
    revealed_to_deimos). Unrecognised icons ('?') are left out."""
    out = []
    live: dict = {}          # (kind, name) -> [first row, last row seen]
    last_alert: dict = {}

    def ev(r, name, detail=""):
        out.append({"video_s": r["video_s"], "clock_s": _clock(r), "round": r.get("round"),
                    "phase": r.get("phase"), "event": name, "detail": detail})

    def close(key):
        first, last = live.pop(key)
        ev(last, key[0] + "_end", key[1])

    rnd = None
    for r in rows:
        if r.get("round") != rnd:
            for key in sorted(live):
                close(key)
            rnd = r.get("round")
        t = r["video_s"]
        seen = set()
        # only while the player's own HUD is up: after a death the spectator screen's operator tiles
        # sit where the slots are
        for part in ((r.get("status") or "") if r.get("health") is not None else "").split("|"):
            name, _, colour = part.partition(":")
            if name and name != "?" and colour:
                seen.add(("debuff" if colour[0] == "r" else "buff", name))
        for key in sorted(seen):
            if key in live:
                live[key][1] = r
            else:
                live[key] = [r, r]
                ev(r, key[0], key[1])
        for key in sorted(k for k in live if k not in seen and t - live[k][1]["video_s"] > STATUS_GAP):
            close(key)
        a = r.get("alert") or ""
        if a in ALERT_EVENTS:
            if t - last_alert.get(a, -1e9) > ALERT_GAP:
                ev(r, a)
            last_alert[a] = t
    for key in sorted(live):
        close(key)
    return out
