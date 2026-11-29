"""Live (tester): read the HUD from the screen while you play, and watch the plays and points
come in on a web page (second monitor, or a phone on the same network).

    r6hud live                                   # capture the main screen
    r6hud live --replay <recording.mp4>          # play a recording back in real time, as if live
    r6hud live --lan                             # let other devices on your network open the page

The same reader and analysis as `r6hud scan` / `analyze` (r6hud.pipeline), so the live numbers
are the report's numbers. Every ANALYZE_S s the whole match so far is analysed again in the
background (a few hundred ms); the page asks for the newest state every second. When you stop
(Ctrl+C), or a replay ends, the full report is written.

Fights are read at 4 fps (6 s after a shot, hit or kill pop-up) and movement is measured from
a second frame 0.1 s after each one, like a scan does. Not live yet: voice callouts.
Screen capture uses Pillow's ImageGrab: a game in exclusive fullscreen may capture as black, so
play borderless (windowed fullscreen).
"""
from __future__ import annotations

import json
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

ANALYZE_S = 5.0          # re-analyse the match this often
FIGHT_FPS = 4.0          # read this often while a fight is on (timing: who shot first, clean kills)
FIGHT_HOLD_S = 6.0       # ... for this long after the last shot, hit or kill pop-up
MOTION_GAP = 0.1         # movement: each frame against one this much later (r6hud.motion)
CALIB_FRAMES = 12        # frames looked at to recognise the HUD layout (a sliding window)
LAST_LAYOUT = Path("out/live/layout.txt")   # the layout found last time: tried first next time
SAVE_S = 60.0            # write the frames so far this often (a crash loses at most this much)
RECENT = 14              # events shown on the page
SHOWN_EVENTS = {"damage", "death", "popup", "enemy_down", "enemy_known", "secondary_gadget_used", "plant",
                "unique_gadget_used", "drone_thrown", "drone_lost", "lion_scan", "callout", "ally_down"}


# ---- frame sources ----------------------------------------------------------------------------

class ScreenSource:
    """The screen, `fps` times a second: (seconds since start, BGR frame). A slow read drops
    frames instead of falling behind."""

    def __init__(self, fps: float = 2.0, region: tuple[int, int, int, int] | None = None):
        from PIL import ImageGrab       # noqa: F401  (fails early if Pillow is missing)
        self.fps = fps
        self.boost_until = -1.0         # (seconds since start) read at FIGHT_FPS until then
        self.bbox = (region[0], region[1], region[0] + region[2], region[1] + region[3]) if region else None
        self.label = "screen" + (f" {region}" if region else "")

    def grab(self):
        from PIL import ImageGrab
        img = ImageGrab.grab(bbox=self.bbox)
        return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)

    def boost(self, t: float, hold: float = FIGHT_HOLD_S) -> None:
        """A fight is on at t (seconds since start): read at FIGHT_FPS for `hold` s."""
        self.boost_until = max(self.boost_until, t + hold)

    def next_frame(self, gap: float = MOTION_GAP):
        """The screen `gap` s after the frame just yielded (for movement)."""
        time.sleep(max(0.0, gap - 0.02))
        return self.grab()

    def __iter__(self):
        t0 = time.monotonic()
        due = t0
        while True:
            now = time.monotonic()
            if now < due:
                time.sleep(due - now)
            t = round(time.monotonic() - t0, 2)
            yield t, self.grab()
            rate = max(self.fps, FIGHT_FPS) if t < self.boost_until else self.fps
            due = max(due + 1 / rate, time.monotonic() - 0.5 / rate)   # behind: drop frames, don't pile up


class ReplaySource:
    """A recording played back at `speed` x real time, sampled `fps` times a (video) second:
    (video seconds, BGR frame). Like the screen, a slow read drops frames."""

    def __init__(self, path: str, fps: float = 2.0, speed: float = 1.0, start: float = 0.0,
                 duration: float | None = None):
        self.path, self.fps, self.speed, self.start, self.duration = path, fps, speed, start, duration
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            raise OSError(f"could not open video: {path}")
        self.video_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.length = cap.get(cv2.CAP_PROP_FRAME_COUNT) / self.video_fps
        cap.release()
        self.label = f"replay of {Path(path).name}" + (f" at {speed:g}x" if speed != 1 else "")
        self.boost_until = -1.0         # (video seconds) read at FIGHT_FPS until then

    def boost(self, t: float, hold: float = FIGHT_HOLD_S) -> None:
        self.boost_until = max(self.boost_until, t + hold)

    def next_frame(self, gap: float = MOTION_GAP):
        """The video `gap` s after the frame just yielded (for movement)."""
        cap = getattr(self, "_cap", None)
        if cap is None:
            return None
        for _ in range(max(0, int(round(gap * self.video_fps)) - 1)):
            if not cap.grab():
                return None
            self._pos += 1
        ok, f = cap.read()
        self._pos += 1
        return f if ok else None

    def __iter__(self):
        cap = cv2.VideoCapture(self.path)
        self._cap = cap
        self._pos = pos = int(self.start * self.video_fps)
        cap.set(cv2.CAP_PROP_POS_FRAMES, pos)
        t0 = time.monotonic()
        end = min(self.length, self.start + self.duration) if self.duration else self.length
        due_video = self.start
        try:
            while True:
                wall_video = self.start + (time.monotonic() - t0) * self.speed
                if wall_video < due_video:
                    time.sleep((due_video - wall_video) / self.speed)
                else:
                    due_video = wall_video          # behind: drop frames, catch up to now
                if due_video >= end:
                    return
                want = int(due_video * self.video_fps)
                pos = self._pos
                if want - pos > 300 or want < pos:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, want)
                    pos = want
                while pos < want and cap.grab():
                    pos += 1
                ok, frame = cap.read()
                pos += 1
                self._pos = pos
                if not ok:
                    return
                yield round(due_video, 2), frame
                rate = max(self.fps, FIGHT_FPS) if due_video < self.boost_until else self.fps
                due_video += 1 / rate
        finally:
            cap.release()


def _last_layout():
    from .layout import available_layouts, load_layout
    try:
        name = LAST_LAYOUT.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return load_layout(name) if name in available_layouts() else None


def fight_signal(prev: dict | None, row: dict) -> bool:
    """A shot (a magazine count dropped), a hit (health dropped) or a kill pop-up between two
    frames: the moments worth reading faster."""
    if "Kill" in (row.get("popups") or ""):
        return True
    if prev is None:
        return False
    for k in ("ammo_1", "ammo_2", "health"):
        a, b = prev.get(k), row.get(k)
        if a is not None and b is not None and b < a:
            return True
    return False


# ---- the session ------------------------------------------------------------------------------

class LiveSession:
    def __init__(self, source, layout=None, out: str | None = None, map_name=None, use_ocr: bool = True,
                 log=print, use_hud_model: bool = True):
        from .guard import enter_live
        enter_live()            # this process is live from now on: player detection is blocked (r6hud.guard)
        self.source, self.layout, self.map_name, self.use_ocr, self.log = source, layout, map_name, use_ocr, log
        self.use_hud_model = use_hud_model
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
        self.out = Path(out or f"out/live/{stamp}")
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.rows: list[dict] = []
        self.lock = threading.Lock()
        self.state: dict = {"status": {"phase": "starting", "source": source.label}}
        self.report: Path | None = None
        self.stop = threading.Event()
        self.read_s: list[float] = []
        self.started = time.time()

    # reading -----------------------------------------------------------------------------------
    def run(self):
        """Read frames until the source ends or stop() is set; then write the report."""
        from .reader import FrameReader, load_hud_model
        # load the HUD model before capturing: loading takes seconds, and frames would be lost
        self._model = load_hud_model(self.log) if self.use_hud_model else None
        if self._model is not None:
            self.log("HUD model: pop-ups and kill feed read by the trained detector")
        threading.Thread(target=self._analyse_loop, daemon=True).start()
        reader, calib, last_save = None, [], time.time()
        try:
            for t, frame in self.source:
                if self.stop.is_set():
                    break
                if reader is None:
                    calib.append((t, frame))
                    reader = self._calibrate(calib)
                    continue
                a = time.perf_counter()
                row = {"video_s": t, **reader.read(frame)}
                row["motion"] = self._motion(frame, row)
                self.read_s = (self.read_s + [time.perf_counter() - a])[-20:]
                with self.lock:
                    prev = self.rows[-1] if self.rows else None
                    self.rows.append(row)
                if fight_signal(prev, row) and hasattr(self.source, "boost"):
                    self.source.boost(t)
                if time.time() - last_save > SAVE_S:
                    self._save_frames()
                    last_save = time.time()
        except KeyboardInterrupt:
            pass
        except Exception as e:          # say so: a silent death leaves the page waiting forever
            import traceback
            traceback.print_exc()
            with self.lock:
                self.state["error"] = f"reading stopped: {type(e).__name__}: {e}"
        finally:
            self.stop.set()
            self.finish()

    def _motion(self, frame, row) -> str:
        """Still / turning / moving, from this frame and one MOTION_GAP s later (the
        'holding too long' check needs it); 'drone' on a drone or camera."""
        if row.get("drone_view"):
            return "drone"
        nxt = self.source.next_frame() if hasattr(self.source, "next_frame") else None
        if nxt is None or nxt.shape != frame.shape:
            return "unclear"
        from .motion import estimate
        try:
            return estimate(frame, nxt, self.layout).state
        except Exception:
            return "unclear"

    def _calibrate(self, calib):
        """The HUD layout: given (--layout); else the one found last time, as soon as a frame
        fits it; else detected from the last CALIB_FRAMES frames once the in-game HUD shows
        (menus, loading screens and the lineup fit no layout: keep waiting)."""
        from .calibrate import detect_layout, frame_fits
        from .layout import load_layout
        from .reader import FrameReader
        if self.layout is None:
            del calib[:-CALIB_FRAMES]
            t, frame = calib[-1]
            last = _last_layout()
            if last is not None and frame_fits(frame, last):
                self.layout = last
                self.log(f"layout: {last.name} (as last time)")
            elif len(calib) < CALIB_FRAMES:
                self._set_status("waiting for the in-game HUD")
                return None
            else:
                try:
                    layout, scores = detect_layout(calib)
                except RuntimeError:            # nothing fits yet: menus, loading, lineup
                    self._set_status("waiting for the in-game HUD")
                    return None
                self.layout = layout
                self.log(f"layout: {layout.name} ({', '.join(f'{k}={v:g}' for k, v in scores.items())})")
            try:
                LAST_LAYOUT.parent.mkdir(parents=True, exist_ok=True)
                LAST_LAYOUT.write_text(self.layout.name, encoding="utf-8")
            except OSError:
                pass
            self._set_status("live")
        return FrameReader(self.layout, self.use_ocr, getattr(self, "_model", None))

    def _set_status(self, phase):
        with self.lock:
            st = self.state.setdefault("status", {})
            st["phase"] = phase
            st["frames_seen"] = st.get("frames_seen", 0) + 1

    # analysing ---------------------------------------------------------------------------------
    def _analyse_loop(self):
        while not self.stop.wait(ANALYZE_S):
            self.analyse()

    def analyse(self):
        from .pipeline import compute_match
        with self.lock:
            rows = [dict(r) for r in self.rows]
        if len(rows) < 4:
            return
        a = time.perf_counter()
        try:
            m = compute_match(rows, self.map_name, log=lambda *_: None)
            st = view_state(m)
        except Exception as e:          # a half-read match can trip the analysis: keep reading
            st = {"error": f"{type(e).__name__}: {e}"}
        st["status"] = self._status(time.perf_counter() - a)
        with self.lock:
            if self.state.get("error", "").startswith("reading stopped"):
                st["error"] = self.state["error"]
            self.state = st

    def _status(self, analyse_s: float) -> dict:
        read = sum(self.read_s) / len(self.read_s) if self.read_s else None
        return {"phase": "live" if not self.stop.is_set() else "finished", "source": self.source.label,
                "layout": self.layout.name if self.layout else None, "frames": len(self.rows),
                "read_ms": round(read * 1000) if read else None,
                "max_fps": round(1 / read, 1) if read else None, "fps": getattr(self.source, "fps", None),
                "analyse_ms": round(analyse_s * 1000), "running_s": round(time.time() - self.started),
                "report": str(self.report) if self.report else None}

    # finishing ---------------------------------------------------------------------------------
    def _save_frames(self):
        from .cli import write_csv
        with self.lock:
            rows = [dict(r) for r in self.rows]
        write_csv(self.out.with_name(self.out.name + "_frames.csv"), rows)

    def finish(self):
        """Frames CSV, then the same analysis and report as `r6hud analyze`."""
        from .cli import analyze_matches
        with self.lock:
            rows = [dict(r) for r in self.rows]
        if len(rows) < 4:
            self.log("nothing read: no report")
            return
        self._save_frames()
        self.log(f"{len(rows)} frames read; writing the report...")
        try:
            analyze_matches(rows, str(self.out), self.map_name)
            reports = sorted(self.out.parent.glob(self.out.name + "*_report.html"))
            self.report = reports[0] if reports else None
        except Exception as e:
            self.log(f"report failed: {type(e).__name__}: {e}")
        self.analyse()
        with self.lock:
            self.state["status"]["phase"] = "finished"
            self.state["status"]["report"] = str(self.report) if self.report else None
        self.log(f"report -> {self.report}")


# ---- what the page shows ----------------------------------------------------------------------

def _mmss(c) -> str:
    try:
        c = int(c)
    except (TypeError, ValueError):
        return "–"
    return f"{c // 60}:{c % 60:02d}"


def _event_text(e: dict) -> str:
    k, d = e["event"], e.get("detail") or ""
    return {"damage": f"took damage ({d})", "death": f"you died ({d})" if d else "you died",
            "popup": d, "enemy_down": "enemy down", "enemy_known": f"enemy identified ({d})",
            "secondary_gadget_used": f"secondary gadget used ({d})", "unique_gadget_used": f"unique gadget used ({d})",
            "drone_thrown": "drone out", "drone_lost": "your drone was destroyed", "lion_scan": "Lion scan",
            "callout": f"callout: {e.get('text') or e.get('value') or d}", "plant": "defuser planted", "ally_down": f"teammate down ({d})"}.get(k, f"{k} {d}".strip())


def view_state(m: dict) -> dict:
    """The page's data from a computed match (pipeline.compute_match): right now, the latest
    events, the current round's plays and scored items, every round's total."""
    rows, events = m["rows"], m["events"]
    last = rows[-1] if rows else {}
    cur = next((r for r in reversed(rows) if r.get("round")), {})
    rnd = cur.get("round")
    lo = m["loadouts"].get(rnd) if rnd else None
    clock = last.get("clock_s") if last.get("clock_s") is not None else last.get("clock_est")
    now = {"map": (m["map_name"] or "").title() or None, "round": rnd, "side": cur.get("side"),
           "phase": last.get("phase"), "clock": _mmss(clock),
           "operator": f"{lo.name}" + (f" ({lo.gadget})" if lo and lo.gadget else "") if lo else None,
           "health": last.get("health_stable"), "ammo": last.get("ammo_1_stable"),
           "room": last.get("room_stable") or None, "on_drone": bool(last.get("drone_view")),
           "enemy_ops": ", ".join(o for o in (m.get("enemies", {}).get(rnd) or []) if o) or None,
           "numbers": (f"{last['team_alive']}v{last['enemies_alive']}"
                       if last.get("team_alive") is not None and last.get("enemies_alive") is not None else None),
           "enemies": last.get("enemies_stable")}
    recent = [{"round": e.get("round"), "clock": _mmss(e.get("clock_s")), "text": _event_text(e)}
              for e in events if e["event"] in SHOWN_EVENTS][-RECENT:][::-1]
    plays = []
    for p in m["plays"]:
        if p["round"] != rnd:
            continue
        stages = {s: p.get(f"score_{s}") for s in ("intel_before", "utility", "fight", "intel_after")}
        clock = p["clock"] if p.get("clock") is not None else (f"plant +{p['after_plant_s']}s" if p.get("after_plant_s") else None)
        plays.append({"play": p["play"], "clock": clock if isinstance(clock, str) else _mmss(clock),
                      "room": p.get("room") or "?", "outcome": p.get("outcome"), "score": p.get("score"),
                      "stages": stages, "reasons": p.get("reasons") or ""})
    items = [{"clock": _mmss(u.get("clock")), "item": u.get("item"), "score": u["score"], "reasons": u["reasons"]}
             for u in m["items"] if u["round"] == rnd]
    totals = [{"round": t["round"], "side": t["side"], "total": t["total"]} for t in m["totals"]]
    return {"now": now, "recent": recent, "plays": plays[::-1], "items": items[::-1], "rounds": totals,
            "match_total": sum(t["total"] for t in m["totals"] if t["total"] is not None)}


# ---- the web page -----------------------------------------------------------------------------

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>r6hud live</title><style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--mut:#5b6470;--line:#e3e6ea;--pos:#1f8a70;--neg:#c8553d;--zero:#8a929c;--accent:#3d5a80}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1e23;--ink:#e8eaed;--mut:#9aa3ad;--line:#2b3038;--pos:#3fbf9a;--neg:#e8775f;--zero:#7d8590;--accent:#8fb0d9}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:18px 16px 40px}h1{font-size:20px;margin:0}h2{font-size:15px;margin:0 0 8px;color:var(--mut);font-weight:600}
.top{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}.st{color:var(--mut);font-size:13px}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--zero);margin-right:6px}
.dot.live{background:var(--neg);animation:p 1.4s infinite}@keyframes p{50%{opacity:.35}}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px;margin-top:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.now{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px;margin-top:14px}
.tile .v{font-size:24px;font-weight:650;font-variant-numeric:tabular-nums}.tile .v.sm{font-size:16px;line-height:1.25;padding-top:4px}.tile .k{color:var(--mut);font-size:12.5px}
.pts{font-weight:650;font-variant-numeric:tabular-nums}.pos{color:var(--pos)}.neg{color:var(--neg)}.zero,.na{color:var(--zero)}
.row{display:flex;gap:10px;padding:7px 0;border-top:1px solid var(--line)}.row:first-of-type{border-top:0}.row .c{color:var(--mut);min-width:44px;font-variant-numeric:tabular-nums}
.row .pts{min-width:34px;text-align:right;margin-left:auto}.sub{color:var(--mut);font-size:12.5px}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin-top:3px}.chip{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:0 8px}
.rounds{display:flex;gap:8px;flex-wrap:wrap}.rnd{border:1px solid var(--line);border-radius:10px;padding:6px 10px;text-align:center;min-width:72px}
.rnd .s{font-size:12px;color:var(--mut)}.err{color:var(--neg);font-size:13px;margin-top:8px}a{color:var(--accent)}
</style></head><body><main>
<div class="top"><h1>R6 Playbook live</h1><span class="st" id="st"><span class="dot"></span>connecting…</span></div>
<div class="now" id="now"></div><div class="err" id="err"></div>
<div class="grid"><div class="card"><h2>Plays this round</h2><div id="plays"></div></div>
<div class="card"><h2>Scored this round</h2><div id="items"></div></div>
<div class="card"><h2>Just happened</h2><div id="recent"></div></div>
<div class="card"><h2>Rounds</h2><div class="rounds" id="rounds"></div></div></div>
</main><script>
const E=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const P=n=>n==null?'<span class="pts na">–</span>':`<span class="pts ${n>0?"pos":n<0?"neg":"zero"}">${n>0?"+":""}${n}</span>`;
const NAMES={intel_before:"Intel before",utility:"Utility",fight:"Fight",intel_after:"Intel after"};
async function tick(){try{const s=await (await fetch("/state",{cache:"no-store"})).json();draw(s)}catch(e){
document.getElementById("st").innerHTML='<span class="dot"></span>not connected'}}
function draw(s){const st=s.status||{},n=s.now||{};
document.getElementById("st").innerHTML=`<span class="dot ${st.phase=="live"?"live":""}"></span>${E(st.phase)} · ${E(st.source)}`+
 (st.frames?` · ${st.frames} frames · read ${st.read_ms} ms`+(st.fps&&st.max_fps<st.fps?` (can keep up with ${st.max_fps}/s)`:""):"")+
 (st.report?` · <a href="/report" target="_blank">report</a>`:"");
const t=(v,k)=>`<div class="card tile"><div class="v${String(v??"").replace(/<[^>]*>/g,"").length>9?" sm":""}">${v??"–"}</div><div class="k">${k}</div></div>`;
document.getElementById("now").innerHTML=t(P(s.match_total),"match score")+t(n.round?`R${n.round}`:"–",E(n.side||"round"))+
 t(E(n.clock),E(n.phase||"clock"))+t(E(n.numbers),"you v them")+t(n.health,"health")+t(n.ammo,"ammo")+t(E(n.on_drone?"on drone":n.room),"room")+
 t(E(n.operator),E(n.map||"operator"))+(n.enemy_ops?t(E(n.enemy_ops),"enemies seen"):"");
document.getElementById("err").textContent=s.error||"";
document.getElementById("plays").innerHTML=(s.plays||[]).map(p=>`<div class="row"><span class="c">${E(p.clock)}</span><div>
 <div>Play ${p.play} · ${E(p.room)} · ${E(p.outcome)}</div><div class="chips">${Object.entries(p.stages||{}).filter(([k,v])=>v!=null)
 .map(([k,v])=>`<span class="chip">${NAMES[k]} ${v>0?"+":""}${v}</span>`).join("")}</div></div>${P(p.score)}</div>`).join("")||'<div class="sub">no fights yet</div>';
document.getElementById("items").innerHTML=(s.items||[]).map(u=>`<div class="row"><span class="c">${E(u.clock)}</span>
 <div class="sub">${E(u.reasons)}</div>${P(u.score)}</div>`).join("")||'<div class="sub">nothing yet</div>';
document.getElementById("recent").innerHTML=(s.recent||[]).map(e=>`<div class="row"><span class="c">${E(e.clock)}</span>
 <div>${E(e.text)}</div></div>`).join("")||'<div class="sub">waiting…</div>';
document.getElementById("rounds").innerHTML=(s.rounds||[]).map(r=>`<div class="rnd"><div>R${r.round}</div>
 <div class="s">${E(r.side||"?")}</div>${P(r.total)}</div>`).join("")||'<div class="sub">no rounds yet</div>'}
tick();setInterval(tick,1000);
</script></body></html>"""


def serve(session: LiveSession, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):          # quiet
            pass

        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif self.path == "/state":
                with session.lock:
                    body = json.dumps(session.state, default=str)
                self._send(200, body.encode(), "application/json")
            elif self.path == "/report" and session.report and Path(session.report).exists():
                self._send(200, Path(session.report).read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(404, b"not found (the report is written when the session ends)", "text/plain")

    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def run(source, layout=None, out=None, map_name=None, host="127.0.0.1", port=8765, open_page=True,
        keep_serving=True, use_ocr=True):
    session = LiveSession(source, layout, out, map_name, use_ocr)
    srv = serve(session, host, port)
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}/"
    print(f"live page: {url}" + ("  (other devices: http://<this PC's IP>:%d/)" % port if host == "0.0.0.0" else ""))
    print("Ctrl+C ends the session and writes the report.")
    if open_page:
        webbrowser.open(url)
    session.run()
    if keep_serving:
        print(f"session over; the page stays up with the report: {url}  (Ctrl+C to quit)")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    srv.shutdown()
    return session
