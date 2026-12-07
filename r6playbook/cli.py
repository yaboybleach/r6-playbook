"""Command line: r6playbook scan | overlay | layouts."""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

import cv2

from . import detectors as d
from . import ocr
from .calibrate import detect_layout
from .callouts import available_maps, resolve_rows
from .events import build
from .pipeline import compute_match
from .audio import load_callouts
from .fights import find_fights
from .operators import loadout
from .plays import STAGES
from .detectors import is_lion_scan, is_planted
from .layout import available_layouts, load_layout
from .motion import fill_motion
from .report import write_report
from .reader import FrameReader, densify, fill_column, killfeed_code, mark_drone_losses
from .lineup import LineupReader, ObjectiveReader, gadget_templates, read_icons
from .roster_icons import read_team, templates as operator_templates
from .source import VideoSource


def write_csv(path: Path, rows: list[dict], fields: list[str] | None = None):
    """rows as CSV; fields: the header even when there are no rows."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        if rows or fields:
            keys = fields or list(dict.fromkeys(k for r in rows for k in r))
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)


def cmd_scan(a):
    from .progress import Progress
    started = time.time()
    prog = Progress(a.progress, "starting")
    try:
        src = VideoSource(a.video, a.fps, a.start, a.end)
    except OSError as e:
        print(f"scan failed: {e}")
        raise SystemExit(2) from None
    if a.layout:
        layout = load_layout(a.layout)
    else:
        layout, scores = detect_layout(src.sample(12))
        print("layout scores:", ", ".join(f"{k}={v:g}" for k, v in scores.items()))
    use_ocr = ocr.AVAILABLE and not a.no_ocr
    if not use_ocr:
        print("OCR off (" + ("--no-ocr" if a.no_ocr else "tesseract not found") +
              "): callout, pop-ups and death card are skipped.")
    print(f"layout: {layout.name}  video: {src.width}x{src.height} @ {src.video_fps:g} fps")

    from .reader import load_hud_model
    model = None if a.no_hud_model else load_hud_model()
    if model is not None:
        print(f"HUD model: pop-ups and kill feed read by the trained detector (on {model.device})")
    reader, rows, t0 = FrameReader(layout, use_ocr, model), [], time.time()
    if a.jobs > 1:
        from .reader import scan_parallel
        end = a.end if a.end is not None else src.duration
        print(f"reading in {a.jobs} parallel parts")
        prog.set("reading")
        rows = scan_parallel(a.video, a.fps, a.start, end, layout.name, use_ocr, model is not None, a.jobs,
                             progress=a.progress)
    else:
        prog.set("reading", int(((a.end if a.end is not None else src.duration) - a.start) * a.fps) + 1)
        from .motion import MOTION_GAP, paired
        motion = {}
        src.pair_gap, src.on_pair = MOTION_GAP, paired(layout, motion)
        for t, frame in src:
            rows.append({"video_s": t, **reader.read(frame)})
            prog.step()
        for r in rows:
            if r["video_s"] in motion:
                r["_motion"] = motion[r["video_s"]]
    prog.set("drones")
    lost = mark_drone_losses(a.video, rows, layout)
    dt = time.time() - t0
    ocr_txt = f"{reader.ocr_calls} OCR calls, " if a.jobs <= 1 else f"{a.jobs} parts, "
    print(f"{len(rows)} frames in {dt:.1f}s ({dt / max(1, len(rows)):.2f}s/frame, {ocr_txt}{lost} drone(s) destroyed while watched)")
    prog.set("fights")
    refine_fights(a, rows, layout, use_ocr, model)
    prog.set("motion")
    t0 = time.time()
    n = fill_motion(a.video, rows, layout)
    print(f"motion read on {n} frames in {time.time() - t0:.1f}s")
    callouts = None
    from .paths import VOICE
    if not VOICE and not a.no_listen:
        print("no voice recognition in this build: listening skipped")
    if not a.no_listen and VOICE:
        prog.set("listening")
        callouts = scan_listen(a.video, rows, a.map, a.out)
    prog.set("analysis")
    analyze_matches(rows, a.out, a.map, a.side, parse_loadouts(a), video=a.video, callouts=callouts,
                    callouts_on=not a.no_listen and VOICE)
    if a.out:                               # for the app's ETA (r6playbook.progress.scan_rate)
        from .progress import save_timing
        save_timing(a.out, (a.end if a.end is not None else src.duration) - a.start, time.time() - started, a.jobs)
    if a.progress:
        from .progress import clear
        clear(a.progress)                   # done: the app sees the scan's files instead


FIGHT_PAD = 2.5   # seconds read densely either side of a fight (the 2 s windows fit inside)


def refine_fights(a, rows, layout, use_ocr, hud_model=None):
    """Find fights on the scan, then re-read them at --fight-fps (see reader.densify)."""
    if not a.fight_fps or a.fight_fps <= getattr(a, "fps", 2.0):
        return     # off, or no denser than the scan itself
    first = [dict(r) for r in rows]           # a throwaway pass; analyze_rows redoes it all
    resolve_rows(first, a.map)
    _, events = build(first, a.side)
    windows = []
    for f in find_fights(first, events):
        lo, hi = f["start_s"] - FIGHT_PAD, f["end_s"] + FIGHT_PAD
        if windows and lo <= windows[-1][1]:
            windows[-1] = (windows[-1][0], max(windows[-1][1], hi))
        else:
            windows.append((lo, hi))
    t0 = time.time()
    n = densify(a.video, rows, layout, windows, a.fight_fps, use_ocr, hud_model)
    print(f"fights re-read at {a.fight_fps:g} fps: {len(windows)} windows, {n} extra frames "
          f"in {time.time() - t0:.1f}s")


RAW_INT = ("drone_view", "drone_lost", "lion_scan", "planted", "clock_s", "unique", "row_upper", "row_lower", "health", "ammo_1", "ammo_2")
RAW_STR = ("enemies", "team_roster", "versus", "enemy_ops", "callout_raw", "death", "popups", "map_name", "motion", "lineup", "objective", "round_label",
           "killfeed", "kf_boxes",
           "icon_upper", "icon_lower", "team", "status", "alert", "death_op")


def load_frames(path: Path) -> list[dict]:
    """The raw per-frame readings from a scan's frames CSV (derived columns are recomputed)."""
    rows = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            row = {"video_s": float(r["video_s"])}
            for k in RAW_INT:
                row[k] = int(r[k]) if r.get(k) not in (None, "") else None
            for k in RAW_STR:   # None = column not in this CSV (scanned before it existed)
                row[k] = (r.get(k) or "") if k in r else None
            row["drone_view"] = row["drone_view"] or 0
            row["drone_lost"] = row.get("drone_lost") or 0
            rows.append(row)
    return rows


def parse_loadouts(a) -> dict:
    """Round -> Loadout from --loadouts file.json ({"1": {"operator": "ash", "gadget":
    "Breach Charge"}, ...}) or --operator/--gadget for every round."""
    out = {}
    if getattr(a, "loadouts", None):
        data = json.loads(Path(a.loadouts).read_text(encoding="utf-8"))
        for k, v in data.items():
            out[int(k)] = loadout(v["operator"], v.get("gadget"))
    elif getattr(a, "operator", None):
        lo = loadout(a.operator, a.gadget)
        out = {n: lo for n in range(1, 30)}
    return out


def split_matches(rows: list[dict]) -> list[list[dict]]:
    """One recording can hold several matches. A new match starts where the operator-select
    screen names a different map (its first frame naming the new map)."""
    from .callouts import match_map_name
    cuts, current = [], None
    for i, r in enumerate(rows):
        m = match_map_name(r.get("map_name") or "") if r.get("map_name") else None
        if m and m != current:
            if current is not None:
                cuts.append(i)
            current = m
    bounds = [0] + cuts + [len(rows)]
    return [rows[a:b] for a, b in zip(bounds, bounds[1:]) if b > a]


def analyze_matches(rows, out, map_name=None, side=None, loadouts=None, video=None, callouts=None, replay=None,
                    split=True, callouts_on=True):
    """analyze_rows for each match in the recording; with several, outputs get _m1, _m2...
    callouts: from the recording's audio (r6playbook listen), whole recording."""
    parts = split_matches(rows) if map_name is None and split else [rows]
    if len(parts) == 1:
        return [analyze_rows(rows, out, map_name, side, loadouts, video, callouts, replay, callouts_on)]
    print(f"{len(parts)} matches in this recording (the map changes on operator select)")
    out = Path(out)
    res = [analyze_rows(part, out.with_name(f"{out.name}_m{i}"), None, side, None, video, callouts,
                        callouts_on=callouts_on)
           for i, part in enumerate(parts, 1)]
    # the whole recording's frames too: `analyze <out>` starts from this file, so readings
    # filled in by `analyze --video` (lineup, icons...) must land here, not only in the parts
    write_csv(out.with_name(out.name + "_frames.csv"), rows)
    return res


def load_phrases(out: Path) -> list[dict]:
    """The recording's mic phrases (<recording>_phrases.csv; a split recording's parts share it)."""
    import csv as _csv
    import re as _re
    base = _re.sub(r"_m\d+$", "", out.name)
    for name in dict.fromkeys((out.name, base)):
        f = out.with_name(name + "_phrases.csv")
        if f.exists():
            with open(f, encoding="utf-8") as fh:
                return list(_csv.DictReader(fh))
    return []


def load_plans(out: Path, rows: list[dict], map_name: str | None = None, brs: list[dict] | None = None) -> list[dict]:
    """The strategy calls in the recording's mic phrases, placed in this match's rounds
    (r6playbook.strategy.round_plans)."""
    from .strategy import round_plans
    return round_plans(load_phrases(out), rows, map_name, brs)


def round_outcomes(totals: list[dict], intel: dict | None, plans: list[dict]) -> None:
    """Each round's row gets what the match report says happened (won, how, the plant, first
    blood, your kills and death) and the strategy calls made in it (kinds, in order)."""
    rep = {str(x["round"]): x for x in (intel or {}).get("rounds") or []}
    for t in totals:
        x = rep.get(str(t["round"]))
        kinds = list(dict.fromkeys(p["kind"] for p in plans if str(p["round"]) == str(t["round"])))
        fb = (x or {}).get("first_blood") or {}
        t.update({"won": "" if x is None or x.get("won") is None else int(bool(x["won"])),
                  "win_condition": (x or {}).get("win_condition") or "",
                  "planted": "" if x is None else int(bool(x.get("plant"))),
                  "plant_clock": ((x or {}).get("plant") or {}).get("clock") or "",
                  "first_blood": fb.get("by_team") or "",
                  "my_kills": "" if x is None else x["me"]["kills"],
                  "my_died": "" if x is None else int(bool(x["me"]["died"])),
                  "plans": "|".join(kinds)})


def analyze_rows(rows, out, map_name=None, side=None, loadouts=None, video=None, callouts=None, replay=None,
                 callouts_on=True):
    """Everything after reading frames (r6playbook.pipeline), then the CSVs and the report. replay:
    {"key", "intel"} of the match's replay: its kills and deaths correct the scan's."""
    m = compute_match(rows, map_name, side, loadouts, callouts, replay=(replay or {}).get("intel"))
    map_name, rows, events, fights, plays = m["map_name"], m["rows"], m["events"], m["fights"], m["plays"]
    rounds, totals, loadouts, lineups = m["rounds"], m["totals"], m["loadouts"], m["lineups"]
    items = m["items"]
    out = Path(out)
    write_csv(out.with_name(out.name + "_frames.csv"), rows)
    write_csv(out.with_name(out.name + "_events.csv"), events)
    write_csv(out.with_name(out.name + "_fights.csv"), fights)
    write_csv(out.with_name(out.name + "_plays.csv"), plays)
    # scored things that aren't fights (prep intel, wasted utility), in time order
    write_csv(out.with_name(out.name + "_items.csv"), items)
    from .rounds import breaks
    match_type = (replay or {}).get("match_type")
    brs = breaks(rows, match_type)
    plans = load_plans(out, rows, map_name, brs) if callouts_on else []
    write_csv(out.with_name(out.name + "_plans.csv"), plans,
              fields=["round", "phase", "clock_s", "video_s", "kind", "who", "site", "detail", "match", "text"])
    # every mic phrase in its round: the playbook hears play names said as calls (r6playbook.playbook)
    from .strategy import place_phrases
    write_csv(out.with_name(out.name + "_said.csv"), place_phrases(load_phrases(out), rows, brs) if callouts_on else [],
              fields=["round", "phase", "clock_s", "video_s", "text"])
    round_outcomes(totals, (replay or {}).get("intel"), plans)
    write_csv(out.with_name(out.name + "_rounds.csv"), totals)
    meta_path = out.with_name(out.name + "_meta.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    if video:
        meta["video"] = str(Path(video).resolve())
    meta["map"] = map_name
    meta["rounds"] = len(totals)
    meta["total"] = sum(t["total"] for t in totals if t["total"] is not None)
    if replay:
        from .replays import ref
        meta["replay"], meta["replay_fixes"] = ref(replay) if replay.get("key") else None, m["replay_fixes"]
    else:                       # a new scan: an earlier scan's corrections no longer apply
        meta.pop("replay", None)
        meta.pop("replay_fixes", None)
    meta["callouts_scored"] = bool(callouts_on)   # False: the app's callouts setting is off
    from .report import REPORT_V
    meta["report_v"] = REPORT_V
    meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    report = write_report(out.with_name(out.name + "_report.html"), fights=fights,
                          items=items, totals=totals, rows=rows,
                          events=events, map_name=map_name, video=meta.get("video"), loadouts=loadouts,
                          lineups=lineups, plays=plays, enemies=m.get("enemies"),
                          intel=(replay or {}).get("intel"), plans=plans, match_type=match_type)
    print(f"map: {map_name or 'unknown (callouts kept as cleaned OCR)'}")
    print("rounds: " + (", ".join(f"R{n} {s or '?'}" for n, s in rounds) or "none found"))
    print(f"{len(events)} events, {len(fights)} fights -> {out}_events.csv, {out}_fights.csv")
    for f in fights:
        print(f"  #{f['fight']:<3} R{f['round']} {f['side'] or '?':7} {f['clock'] if f['clock'] is not None else '-':>4}s "
              f"{f['room'] or '?':24} {f['outcome']:10} first={f['initiated']:7} shots={f['shots']:<3} "
              f"dmg={f['damage_taken']:<3} kills={f['kills']} drone15={f['drone_s_before']}s "
              f"spots={f['spots_before']} util10={f['utility_before'] or '-'}")
        if f["score"] is not None:
            p = next(p for p in plays if p["fight"] == f["fight"])
            stages = " ".join(f"{s}={p['score_' + s]:+d}" for s in STAGES if p["score_" + s] is not None)
            print(f"        play {p['play']} score {f['score']:+d} ({stages}): {f['reasons']}")
    for u in items:
        print(f"  R{u['round']} {u['score']:+d}: {u['reasons']}")
    print("round totals: " + ", ".join(
        f"R{t['round']} {t['side'] or '?'} " + (f"{t['total']:+d} ({t['scored']} scored)" if t["total"] is not None
                                                else "n/a") for t in totals))
    print(f"report -> {report}")
    return rows, events, fights


def merge_killfeed_sidecar(rows: list[dict], prefix: str) -> int:
    """Kill feed boxes from <prefix>_killfeed.jsonl (tools/killfeed_boxes.py) into rows that
    have none yet. Returns how many rows got them."""
    from .killfeed import encode_boxes
    side = Path(prefix + "_killfeed.jsonl")
    if not side.exists() or not rows or any(r.get("kf_boxes") for r in rows):
        return 0
    by_t = {}
    for line in open(side, encoding="utf-8"):
        d = json.loads(line)
        by_t[round(d["t"], 2)] = encode_boxes(d["kf"])
    n = 0
    for r in rows:
        b = by_t.get(round(r["video_s"], 2))
        if b is not None:
            r["kf_boxes"], n = b, n + 1
    return n


def cmd_analyze(a):
    rows = load_frames(Path(a.prefix + "_frames.csv"))
    n = merge_killfeed_sidecar(rows, a.prefix)
    if n:
        print(f"kill feed boxes from {a.prefix}_killfeed.jsonl on {n} frames")
    if a.video:   # fill in signals added since the scan, without a full rescan
        layout = load_layout(a.layout) if a.layout else detect_layout(VideoSource(a.video).sample(12))[0]
        print(f"drone views destroyed while watched: {mark_drone_losses(a.video, rows, layout)}")
        n = fill_column(a.video, rows, "lion_scan", lambda f: int(is_lion_scan(f, layout)))
        if rows and rows[0].get("planted") is None:     # scans from before the plant reader
            todo = [r for r in rows if r.get("clock_s") is None and r.get("phase") != "prep"]
            for r in rows:
                r["planted"] = 0 if r.get("clock_s") is not None else None
            fill_column(a.video, todo, "planted", lambda f: int(is_planted(f, layout)))
            print(f"defuser checked on {len(todo)} frames without a clock")
        if n:
            print(f"Lion scan icon read on {n} frames")
        if rows and not any(r.get("map_name") for r in rows):   # e.g. a short name the scan skipped
            todo = [r for r in rows if r.get("clock_s") is None]
            fill_column(a.video, todo, "map_name", lambda f: d.read_map_name(f, layout) or "")
            n = sum(1 for r in todo if r.get("map_name"))
            print(f"map name read on {n} operator-select frames")
        if rows and rows[0].get("lineup") is None:
            n = fill_column(a.video, rows, "lineup", LineupReader().read)
            print(f"lineup screen checked on {n} frames")
        if rows and rows[0].get("objective") is None:
            todo = [r for r in rows if (r.get("lineup") or "").strip(",")]
            for r in rows:
                r["objective"] = ""
            reader = ObjectiveReader()
            fill_column(a.video, todo, "objective", reader.read)
            print(f"objective bar read on {len(todo)} lineup frames ({reader.ocr_calls} OCR calls)")
        if rows and gadget_templates() and (rows[0].get("icon_upper") is None or a.reread_icons):
            for r in rows:
                r["_icons"] = None
            n = fill_column(a.video, rows, "_icons", lambda f: read_icons(f, layout))
            for r in rows:
                r.update(r.pop("_icons") or {"icon_upper": "", "icon_lower": ""})
            print(f"gadget icons read on {n} frames")
        if rows and operator_templates() and (rows[0].get("team") is None or a.reread_icons):
            for r in rows:
                r["team"] = None
            n = fill_column(a.video, rows, "team", lambda f: read_team(f, layout))
            print(f"own-team roster icons read on {n} frames")
        meta_path = Path(a.prefix + "_meta.json")
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        if not meta.get("health_red_read"):     # scans from before red health digits were read
            todo = [r for r in rows if r.get("health") is None and r.get("clock_s") is not None]
            for r in todo:
                r["health"] = None
            n = fill_column(a.video, todo, "health", lambda f: d.read_health(f, layout))
            got = sum(r.get("health") is not None for r in todo)
            print(f"health re-read on {n} in-game frames without it: {got} read (red after damage)")
            meta["health_red_read"] = True
            meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        if rows and rows[0].get("versus") is None:          # scans from before the "N VS M" banner
            todo = [r for r in rows if r.get("clock_s") is not None]
            n = fill_column(a.video, todo, "versus",
                            lambda f: d.read_versus(f) if d.versus_present(f) else "")
            print(f'"N VS M" banner checked on {n} frames: {sum(bool(r.get("versus")) for r in todo)} read')
        if rows and rows[0].get("enemy_ops") is None:       # scans from before enemy operator icons
            from .roster_icons import read_team as _read_team
            todo = [r for i, r in enumerate(rows) if r.get("clock_s") is not None
                    and (i % 10 == 0 or r.get("enemies") != rows[i - 1].get("enemies"))]
            for r in rows:
                r["enemy_ops"] = ""
            n = fill_column(a.video, todo, "enemy_ops", lambda f: _read_team(f, layout, "enemy"))
            last, read_ids = "", {id(r) for r in todo}       # carry each read forward, like the reader
            for r in rows:
                if id(r) in read_ids:
                    last = r["enemy_ops"]
                elif r.get("clock_s") is not None:
                    r["enemy_ops"] = last
            print(f"enemy operator icons read on {n} frames")
        if rows and rows[0].get("team_roster") is None:     # scans from before the team roster
            n = fill_column(a.video, rows, "team_roster", lambda f: d.read_roster(f, layout, "own"))
            print(f"own team roster read on {n} frames")
        from .reader import load_hud_model
        model = load_hud_model()
        if model is not None and rows and rows[0].get("killfeed") is None:
            for r in rows:
                r["killfeed"] = None
            t0 = time.time()
            n = fill_column(a.video, rows, "killfeed", lambda f: killfeed_code(model.read(f)["killfeed"]))
            print(f"kill feed read on {n} frames in {time.time() - t0:.0f}s")
        if model is not None and rows and not any(r.get("kf_boxes") for r in rows):
            from .killfeed import encode_boxes
            todo = [r for r in rows if r.get("clock_s") is not None or r.get("health") is not None or r.get("planted")]
            t0 = time.time()
            n = fill_column(a.video, todo, "kf_boxes", lambda f: encode_boxes(model.read(f)["killfeed_boxes"]))
            print(f"kill feed entries read on {n} frames in {time.time() - t0:.0f}s")
        refine_fights(a, rows, layout, ocr.AVAILABLE, model)
        t0 = time.time()
        n = fill_motion(a.video, rows, layout)
        if n:
            print(f"motion read on {n} frames in {time.time() - t0:.1f}s")
    callouts = None if a.no_callouts else load_callouts(Path(a.prefix + "_callouts.csv"))
    from . import replays as _replays
    replay = _replays.load(Path(a.replay)) if a.replay else None
    if replay is not None and not replay.get("intel"):
        sys.exit(f"{a.replay}: no round intel in it (r6playbook/bin/r6-dissect.exe not built?)")
    analyze_matches(rows, a.out or a.prefix, a.map, a.side, parse_loadouts(a), video=a.video, callouts=callouts,
                    replay=replay, split=not a.no_split, callouts_on=not a.no_callouts)


def cmd_library(a):
    import re as _re
    from .library import LibraryError, build
    ids = [(_re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", v) or _re.match(r"([\w-]{11})$", v)).group(1)
           for v in a.video]
    try:
        build(a.channel, ids, limit=a.limit)
    except LibraryError as e:
        sys.exit(str(e))


def cmd_live(a):
    """Read the HUD live (screen, or a recording replayed in real time) with a live web page."""
    from .live import ReplaySource, ScreenSource, run
    if a.replay:
        source = ReplaySource(a.replay, a.fps, a.speed, a.start, a.duration)
    else:
        region = tuple(int(x) for x in a.region.split(",")) if a.region else None
        source = ScreenSource(a.fps, region)
    layout = load_layout(a.layout) if a.layout else None
    run(source, layout, a.out, a.map, "0.0.0.0" if a.lan else "127.0.0.1", a.port,
        open_page=not a.no_browser, keep_serving=not a.exit_at_end, use_ocr=ocr.AVAILABLE)


def listen_parts(rows, map_name=None):
    """[(start s, end s, map)] per match in a scan's rows, for r6playbook.audio.listen."""
    parts = []
    for part in split_matches(rows):
        copy = [dict(r) for r in part]
        parts.append((part[0]["video_s"], part[-1]["video_s"] + 1, resolve_rows(copy, map_name)))
    return parts


def scan_listen(video, rows, map_name, out, model="small.en", device="auto"):
    """The listening step of a scan: callouts from the recording's audio tracks, written to
    <out>_callouts.csv. A failure here (no audio, Whisper missing) leaves the scan without
    callouts rather than failing it."""
    from .audio import listen
    out = Path(out)
    t0 = time.time()
    said = []
    try:
        calls = listen(video, listen_parts(rows, map_name), model, device, phrases_out=said)
    except Exception as e:                      # noqa: BLE001 - the HUD scan is still worth keeping
        print(f"listening failed, no callouts this time: {type(e).__name__}: {e}")
        return None
    write_csv(out.with_name(out.name + "_callouts.csv"), calls)
    if said:
        write_csv(out.with_name(out.name + "_phrases.csv"), said)
    by = {}
    for c in calls:
        by[c["source"]] = by.get(c["source"], 0) + 1
    print(f"{len(calls)} callouts in {time.time() - t0:.0f} s ("
          + (", ".join(f"{s} {n}" for s, n in sorted(by.items())) or "none") + ")")
    return calls


def cmd_replays(a):
    """Keep Siege's finished match replays in out/replays/ (read only; the game keeps just 12)."""
    from . import replays
    from .app.service import game_running
    folder = Path(a.folder) if a.folder else replays.find_folder()
    print(f"replay folder: {folder or 'not found (pass --folder)'}")
    got = replays.import_all(folder, game_running())
    print(f"{len(got)} new or changed match{'es' if len(got) != 1 else ''} -> {replays.STORE}")
    for m in replays.stored()[-a.show:]:
        res = "won" if m["won"] else "lost" if m["won"] is False else "-"
        rounds = "".join("W" if r["won"] else "L" if r["won"] is False else "?" for r in m["rounds"])
        print(f"  {m['started'][:16].replace('T', ' ')}  {m.get('map') or '?':16} {m['match_type']:11} "
              f"{res:4} {'-'.join(map(str, m['final']))}  {rounds}")


def cmd_listen(a):
    """Callouts from the recording's audio -> <prefix>_callouts.csv (see r6playbook.audio)."""
    from .audio import listen
    prefix = Path(a.prefix)
    video = a.video
    meta = prefix.with_name(prefix.name + "_meta.json")
    if not video and meta.exists():
        video = json.loads(meta.read_text(encoding="utf-8")).get("video")
    if not video:
        raise SystemExit("no video: pass --video (the scan's meta file doesn't name one)")
    rows = load_frames(Path(a.prefix + "_frames.csv"))
    parts = listen_parts(rows, a.map)
    print("matches: " + ", ".join(f"{m or '?'} {s:.0f}-{e:.0f} s" for s, e, m in parts))
    out = prefix.with_name(prefix.name + "_callouts.csv")
    if a.reparse:          # re-read your stored calls with the current words; no transcribing
        from .audio import reparse
        calls = load_callouts(out)
        n = reparse(calls, parts)
        write_csv(out, calls)
        print(f"{n} of your calls changed -> {out.name} (run analyze to score them)")
        return
    t0 = time.time()
    said = []
    if a.phrases_only:     # only your own mic, into <prefix>_phrases.csv; the callouts stay as they are
        listen(video, parts, a.model, "cpu" if a.cpu else "auto", phrases_out=said, mic_only=True)
        write_csv(prefix.with_name(prefix.name + "_phrases.csv"), said)
        print(f"{len(said)} of your phrases in {time.time() - t0:.0f} s -> {prefix.name}_phrases.csv")
        return
    calls = listen(video, parts, a.model, "cpu" if a.cpu else "auto", phrases_out=said)
    write_csv(prefix.with_name(prefix.name + "_callouts.csv"), calls)
    if said:
        write_csv(prefix.with_name(prefix.name + "_phrases.csv"), said)
    by = {}
    for c in calls:
        by[(c["source"], c["kind"])] = by.get((c["source"], c["kind"]), 0) + 1
    print(f"{len(calls)} callouts in {time.time() - t0:.0f} s: "
          + ", ".join(f"{s} {k} {n}" for (s, k), n in sorted(by.items()))
          + f" -> {prefix.name}_callouts.csv (run analyze to score them)")


def cmd_overlay(a):
    """Draw every region of a layout on an image or a video frame, to check a profile by eye."""
    p = Path(a.input)
    if p.suffix.lower() in (".mp4", ".mkv", ".mov", ".avi"):
        from .frames import FrameReader
        with FrameReader(str(p)) as fr:
            frame = fr.at(a.at)
        if frame is None:
            sys.exit("could not read a frame at that time")
    else:
        frame = cv2.imread(str(p))
        if frame is None:
            sys.exit(f"could not read image: {p}")
    layout = load_layout(a.layout) if a.layout else detect_layout([(0, frame)])[0]
    h, w = frame.shape[:2]
    for name in layout.elements:
        x0, y0, x1, y1 = layout.box(name, w, h)
        cv2.rectangle(frame, (x0, y0), (x1, y1), (0, 255, 0), 1)
        cv2.putText(frame, name, (x0, max(10, y0 - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 0), 1)
    for side, col in (("enemy", (255, 0, 255)), ("own", (255, 255, 0))):
        for b in layout.slots(side, w, h):
            cv2.rectangle(frame, b[:2], b[2:], col, 1)
    roster = d.read_roster(frame, layout, "enemy")
    cv2.imwrite(a.out, frame)
    print(f"layout {layout.name}, enemy roster {roster} -> {a.out}")


def cmd_import_operators(a):
    from .importer import run
    try:
        run(write=a.write, icons=a.icons)
    except OSError as e:
        sys.exit(f"could not reach the source: {e}")
    if not a.write:
        print("(dry run: add --write to save operators.json)")


def cmd_layouts(a):
    for n in available_layouts():
        lay = load_layout(n)
        print(f"{n:16} stretch={lay.stretch:g} inset=({lay.inset_x:g}, {lay.inset_y:g}) "
              f"scale={lay.scale:g}  {lay.description}")


def cmd_record(a):
    """Record the screen and separate audio tracks (r6playbook.recorder)."""
    from . import recorder
    if a.devices:
        from .capture import displays, wasapi
        print("microphones:")
        for name, default in wasapi.microphones():
            print(f"  {'*' if default else ' '} {name}")
        print("monitors:")
        for o in displays.outputs():
            print(f"  {o.index}: {o.name} {o.right - o.left}x{o.bottom - o.top} at ({o.left}, {o.top})"
                  + ("  main" if o.primary else ""))
        return
    if a.finish:
        recorder.finish(Path(a.finish), keep=a.keep)
        return
    if a.game_exe:
        from .capture import procs
        procs.GAME_EXES.insert(0, a.game_exe)
    after = None
    if a.scan:
        def after(path):
            import subprocess
            from .paths import data
            out = data("recorded") / path.stem
            out.parent.mkdir(parents=True, exist_ok=True)
            print(f"scanning {path} -> {out} (low priority, in the background)")
            from .paths import cli_cmd
            subprocess.Popen(cli_cmd("scan", str(path), "--out", str(out), "--jobs", "2"))
    recorder.record(Path(a.out), now=a.now, once=a.once, monitor=a.monitor, mic=a.mic, fps=a.fps,
                    quality=a.quality, keep=a.keep, after=after, duration=a.duration, mode=a.mode)
    # the recordings are saved: exit even if a capture thread or the video process won't let go
    # (a test run once stayed alive after saving its file)
    sys.stdout.flush()
    sys.stderr.flush()
    import os
    os._exit(0)


def cmd_app(a):
    """The app: recorder, reports and tips in one window, with a tray icon (r6playbook.app)."""
    import os
    from .app.main import run
    from .app.shell import TOKEN_ENV
    code = run(port=a.port, window=not a.no_window, tray=not a.no_tray, headless=a.headless,
               parent_pid=a.parent_pid, token=os.environ.pop(TOKEN_ENV, None), recorder=not a.no_recorder,
               gep_import=not a.no_gep_import)
    sys.stdout.flush()
    os._exit(code or 0)                 # the recorder's threads and video process are done by now


def cmd_window(a):
    """The app's window, in its own process (r6playbook.app.window): the app starts it."""
    from .app.window import run
    run(a.url, minimized=a.minimized, monitor=a.monitor, kind=a.kind)


def cmd_gpu_check(a):
    """What the HUD model and voice transcription run on (r6playbook.gpu), as JSON."""
    import json as _json

    from . import gpu
    c = gpu.check()
    if a.out:
        gpu.save(Path(a.out), c)
    print(_json.dumps(c, indent=1))


def cmd_tips(a):
    """Refresh the match history from analysed folders, then the tips (r6playbook.tips)."""
    from . import history, tips
    con = history.connect(a.db)
    for prefix in history.analysed(a.folders):
        history.ingest(con, prefix)
    rows = history.fights(con)
    found = tips.find_tips(rows)
    matches = history.match_count(con)
    before = {t.id: b for t in found if (b := tips.previous(con, t.id))}
    text = tips.markdown(found, matches, sum(map(tips.contact, rows)), top=a.top, before=before)
    tips.log(con, found, matches)
    out = Path(a.out)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"-> {out}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="r6playbook", description="R6 Playbook: Rainbow Six Siege match reader and playbook")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="read the HUD from a video and write frames/events CSVs")
    s.add_argument("video")
    s.add_argument("--out", default="out/hud", help="output prefix (default out/hud)")
    s.add_argument("--fps", type=float, default=2.0, help="samples per second (default 2)")
    s.add_argument("--fight-fps", type=float, default=4.0,
                   help="re-read fights at this rate (default 4; 0 = off)")
    s.add_argument("--start", type=float, default=0.0, help="start time in seconds")
    s.add_argument("--end", type=float, default=None, help="end time in seconds")
    s.add_argument("--layout", choices=available_layouts(), help="HUD profile (default: auto-detect)")
    s.add_argument("--side", choices=["attack", "defense"], help="override attack/defense detection")
    s.add_argument("--operator", help="attacker operator for every round (single-round clips)")
    s.add_argument("--gadget", help="the secondary gadget picked with --operator")
    s.add_argument("--loadouts", help='JSON: {"1": {"operator": "ash", "gadget": "Breach Charge"}, ...}')
    s.add_argument("--map", choices=available_maps(), help="map for room names (default: auto-detect)")
    s.add_argument("--no-ocr", action="store_true", help="skip OCR (fast: roster + drone view only)")
    s.add_argument("--jobs", type=int, default=1,
                   help="read the video in this many parallel parts (e.g. 4; each loads its own reader)")
    s.add_argument("--no-listen", action="store_true",
                   help="skip the callouts from the audio tracks (r6playbook listen can add them later)")
    s.add_argument("--progress", help="keep this JSON file up to date with the scan's progress (the app's Scans tab)")
    s.add_argument("--no-hud-model", action="store_true",
                   help="don't use the trained HUD detector for pop-ups and the kill feed (OCR pop-ups instead)")
    s.set_defaults(func=cmd_scan)

    z = sub.add_parser("analyze", help="redo events and fights from a scan's frames CSV (no video needed)")
    z.add_argument("prefix", help="the --out prefix of an earlier scan, e.g. out/kanal_full")
    z.add_argument("--out", help="output prefix (default: same as input)")
    z.add_argument("--map", choices=available_maps())
    z.add_argument("--video", help="the scanned video: re-check drone views for the 'destroyed' X "
                                   "and re-read fights at --fight-fps")
    z.add_argument("--fight-fps", type=float, default=4.0, help="with --video (default 4; 0 = off)")
    z.add_argument("--layout", help="HUD profile for --video (default: auto-detect)")
    z.add_argument("--side", choices=["attack", "defense"])
    z.add_argument("--operator", help="attacker operator for every round (single-round clips)")
    z.add_argument("--gadget", help="the secondary gadget picked with --operator")
    z.add_argument("--loadouts", help='JSON: {"1": {"operator": "ash", "gadget": "Breach Charge"}, ...}')
    z.add_argument("--replay", help="the match's replay in the app's store (out/replays/Match-....json): "
                                    "its kills and deaths correct the scan's")
    z.add_argument("--no-callouts", action="store_true", help="score without the callouts heard (the app's setting is off)")
    z.add_argument("--no-split", action="store_true", help="the frames are one match (e.g. an _m1 part): don't split them")
    z.add_argument("--reread-icons", action="store_true",
                   help="with --video: read gadget and operator icons again (after the templates changed)")
    z.set_defaults(func=cmd_analyze)

    lb = sub.add_parser("library", help="a play library from creators' YouTube videos (official API; titles and chapters only)")
    lb.add_argument("--channel", action="append", default=[], help="a channel handle, e.g. @Poxonlox (repeatable)")
    lb.add_argument("--video", action="append", default=[], help="a video id or link (repeatable)")
    lb.add_argument("--limit", type=int, help="at most this many uploads per channel")
    lb.set_defaults(func=cmd_library)

    im = sub.add_parser("import-operators",
                        help="update operator loadouts (and starter icons) from Ubisoft's operator pages")
    im.add_argument("--write", action="store_true", help="save the changes to operators.json")
    im.add_argument("--icons", action="store_true",
                    help="also fetch starter icon templates (operator badges, gadget glyphs)")
    im.set_defaults(func=cmd_import_operators)

    o = sub.add_parser("overlay", help="draw a layout's regions on an image or video frame")
    o.add_argument("input")
    o.add_argument("--out", default="overlay.png")
    o.add_argument("--at", type=float, default=0.0, help="video time in seconds")
    o.add_argument("--layout", choices=available_layouts(), help="HUD profile (default: auto-detect)")
    o.set_defaults(func=cmd_overlay)

    sub.add_parser("layouts", help="list HUD profiles").set_defaults(func=cmd_layouts)

    lv = sub.add_parser("live", help="read the HUD live (screen or a replayed recording) with a live web page")
    lv.add_argument("--replay", help="play this recording back in real time instead of capturing the screen")
    lv.add_argument("--speed", type=float, default=1.0, help="replay speed (default 1 = real time)")
    lv.add_argument("--start", type=float, default=0.0, help="replay from this many seconds in")
    lv.add_argument("--duration", type=float, help="replay only this many seconds")
    lv.add_argument("--fps", type=float, default=2.0, help="frames read per second (default 2)")
    lv.add_argument("--region", help="screen region x,y,width,height (default: the main screen)")
    lv.add_argument("--layout", choices=available_layouts(), help="HUD profile (default: auto-detect)")
    lv.add_argument("--map", choices=available_maps())
    lv.add_argument("--out", help="output prefix (default out/live/<date>_<time>)")
    lv.add_argument("--port", type=int, default=8765)
    lv.add_argument("--lan", action="store_true", help="serve the page to other devices on your network too")
    lv.add_argument("--no-browser", action="store_true", help="don't open the page")
    lv.add_argument("--exit-at-end", action="store_true", help="quit when a replay ends (don't keep the page up)")
    lv.set_defaults(func=cmd_live)

    li = sub.add_parser("listen", help="callouts from the recording's audio (your mic, team voice, announcer)")
    li.add_argument("prefix", help="the --out prefix of an earlier scan")
    li.add_argument("--video", help="the recording (default: the one named in the scan's meta file)")
    li.add_argument("--map", choices=available_maps())
    li.add_argument("--model", default="small.en", help="Whisper model (default small.en)")
    li.add_argument("--cpu", action="store_true", help="don't use the GPU")
    li.add_argument("--phrases-only", action="store_true",
                    help="transcribe only your mic and keep every phrase (<prefix>_phrases.csv); callouts untouched")
    li.add_argument("--reparse", action="store_true",
                    help="re-read your own stored calls with the current callout words (no transcribing)")
    li.set_defaults(func=cmd_listen)
    rp = sub.add_parser("replays", help="keep Siege's finished match replays (results, rounds, your team)")
    rp.add_argument("--folder", help="Siege's MatchReplay folder (default: found automatically)")
    rp.add_argument("--show", type=int, default=10, help="list the last N matches kept")
    rp.set_defaults(func=cmd_replays)
    rc = sub.add_parser("record", help="record the screen with separate game, Discord and mic tracks")
    rc.add_argument("--out", default="replays", help="where recordings go (default replays/)")
    rc.add_argument("--now", action="store_true", help="start now instead of waiting for the game; Ctrl+C stops")
    rc.add_argument("--once", action="store_true", help="stop after one Siege session")
    rc.add_argument("--monitor", type=int, help="1 = main monitor, then left to right (default: the game's)")
    rc.add_argument("--mic", help="part of the microphone's name (default: Windows' default mic)")
    rc.add_argument("--fps", type=int, default=60)
    rc.add_argument("--quality", type=int, default=23, help="lower = better and bigger (default 23)")
    rc.add_argument("--keep", action="store_true", help="keep the raw session files after the MP4 is made")
    rc.add_argument("--scan", action="store_true", help="scan each recording when it's saved")
    rc.add_argument("--devices", action="store_true", help="list microphones and monitors, then quit")
    rc.add_argument("--finish", metavar="FOLDER", help="build the MP4 from a session folder left behind")
    rc.add_argument("--game-exe", help="treat this program as the game too (e.g. a new Siege .exe name)")
    rc.add_argument("--duration", type=float, help="stop after this many seconds")
    rc.add_argument("--mode", choices=["match", "session"], default="match",
                    help="match: one file per match, menus and queue left out (default); session: one file per Siege session")
    rc.set_defaults(func=cmd_record)

    ap_ = sub.add_parser("app", help="the app: recorder, reports and tips in one window, with a tray icon")
    ap_.add_argument("--port", type=int, default=8766)
    ap_.add_argument("--no-window", action="store_true", help="no window: the page at http://localhost:8766 and the tray")
    ap_.add_argument("--no-tray", action="store_true", help="no tray icon: closing the window quits")
    ap_.add_argument("--headless", action="store_true",
                     help="the helper of the desktop shell (desktop/): no window, tray or notifications of its own")
    ap_.add_argument("--parent-pid", type=int, help="with --headless: quit when this process (the shell) ends")
    ap_.add_argument("--no-recorder", action="store_true",
                     help="don't record: the desktop shell records with Overwolf's recorder")
    ap_.add_argument("--no-gep-import", action="store_true",
                     help="don't turn game event logs into matches: the desktop shell does it")
    ap_.set_defaults(func=cmd_app)
    wp = sub.add_parser("window", help="the app's window on its own (the app starts it)")
    wp.add_argument("url")
    wp.add_argument("--minimized", action="store_true")
    wp.add_argument("--monitor", type=int)
    wp.add_argument("--kind", choices=("main", "caller"), default="main")
    wp.set_defaults(func=cmd_window)
    gc = sub.add_parser("gpu-check", help="which parts of a scan run on the graphics card")
    gc.add_argument("--out", help="also save the answer to this JSON file")
    gc.set_defaults(func=cmd_gpu_check)
    tp = sub.add_parser("tips", help="strategy tips from your match history (your own numbers, no AI model)")
    tp.add_argument("folders", nargs="*", default=[],
                    help="analysed output folders to add or refresh (whole matches only, not clips)")
    tp.add_argument("--db", default="out/history.db", help="match history file (default out/history.db)")
    tp.add_argument("--out", default="out/tips.md")
    tp.add_argument("--top", type=int, default=3, help="how many tips to show (default 3)")
    tp.set_defaults(func=cmd_tips)
    a = ap.parse_args(argv)
    if getattr(a, "out", None) and a.cmd == "scan":
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    if a.cmd in ("scan", "analyze", "listen"):
        from .priority import lower
        lower("below_normal")       # the game comes first (r6playbook.priority); never for live
    a.func(a)


if __name__ == "__main__":
    main()
