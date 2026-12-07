"""Reads one frame into a row of values. Stateful so the slow tesseract readers only run
when there's something new for them: the callout when its text changes, the death card and
pop-ups when there's enough bright text in their region."""
from __future__ import annotations

import cv2
import numpy as np

from . import detectors as d
from . import status
from .digits import load_templates
from .layout import Layout, crop
from .lineup import LineupReader, ObjectiveReader, read_icons
from .roster_icons import read_team
from .killfeed import encode_boxes


def _white(img, thresh=200):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.size else img
    return g > thresh if img.size else np.zeros((1, 1), bool)


class FrameReader:
    def __init__(self, layout: Layout, use_ocr: bool = True, hud_model=None):
        """hud_model: an r6playbook.hud_model.HudModel (or None). When given, it reads the score
        pop-ups (replacing their OCR, ~6x faster and it sees stacked entries) and the kill feed."""
        self.layout, self.use_ocr, self.hud_model = layout, use_ocr, hud_model
        self._callout_mask, self._callout_text = None, ""
        self._label_mask, self._label_text = None, ""
        self._enemy_key, self._enemy_ops, self._frames = None, "", 0
        self._lineup = LineupReader()
        self._objective = ObjectiveReader()
        self.ocr_calls = 0

    def _roi(self, frame, name):
        h, w = frame.shape[:2]
        return crop(frame, self.layout.box(name, w, h))

    def callout(self, frame) -> str:
        """Raw callout reads joined with '|'. Re-OCR only when the white text pixels change
        (IoU < 0.85 with the last read); r6playbook.callouts resolves them to room names later."""
        m = _white(self._roi(frame, "callout"))
        prev = self._callout_mask
        if prev is not None and prev.shape == m.shape:
            union = (m | prev).sum()
            if union == 0 or (m & prev).sum() / union >= 0.85:
                return self._callout_text
        self._callout_mask = m
        self.ocr_calls += 1
        self._callout_text = "|".join(d.read_callout(frame, self.layout)) if m.mean() > 0.01 else ""
        return self._callout_text

    def enemy_ops(self, frame, r) -> str:
        """The enemy roster's operator icons ('slug,,slug,...'; '' where unknown or unmatched).
        A read takes ~100 ms, so it's redone only when the enemy roster changes (an enemy
        identified or killed) and every 10th frame; otherwise the last read is repeated."""
        self._frames += 1
        if r.get("clock_s") is None:
            return ""
        key = r.get("enemies")
        if key != self._enemy_key or self._frames % 10 == 0:
            self._enemy_key = key
            self._enemy_ops = read_team(frame, self.layout, "enemy")
        return self._enemy_ops

    def round_label(self, frame) -> str:
        """'ROUND 3', 'MATCH POINT'... under the clock. It changes a few times a match, so it's
        re-read only when its white text pixels change."""
        m = _white(self._roi(frame, "round_label"))
        prev = self._label_mask
        if prev is not None and prev.shape == m.shape:
            union = (m | prev).sum()
            if union == 0 or (m & prev).sum() / union >= 0.85:
                return self._label_text
        self._label_mask = m
        self.ocr_calls += 1
        self._label_text = d.read_round_label(frame, self.layout) if m.mean() > 0.01 else ""
        return self._label_text

    def versus(self, frame) -> str:
        """The "N VS M" banner: OCR'd only while it's on screen and its pixels changed."""
        if not d.versus_present(frame):
            self._versus_mask = None
            return ""
        m = _white(frame[int(d.VERSUS_BOX[1] * frame.shape[0]):int(d.VERSUS_BOX[3] * frame.shape[0]),
                         int(d.VERSUS_BOX[0] * frame.shape[1]):int(d.VERSUS_BOX[2] * frame.shape[1])])
        prev = getattr(self, "_versus_mask", None)
        if prev is not None and prev.shape == m.shape:
            union = (m | prev).sum()
            if union and (m & prev).sum() / union >= 0.85:
                return self._versus_text
        self._versus_mask = m
        self.ocr_calls += 1
        self._versus_text = d.read_versus(frame)
        return self._versus_text

    def death(self, frame) -> str:
        if _white(self._roi(frame, "death")).mean() < 0.03:
            return ""
        self.ocr_calls += 1
        return d.read_death(frame, self.layout)

    def alert(self, frame) -> str:
        """The red alert line above the crosshair (status.read_alert): OCR'd only while red text is
        there and its pixels changed."""
        m = status.alert_mask(frame, self.layout)
        if not status.alert_present(m):
            self._alert_mask = None
            return ""
        prev = getattr(self, "_alert_mask", None)
        if prev is not None and prev.shape == m.shape:
            union = (m | prev).sum()
            if union and (m & prev).sum() / union >= 0.85:
                return self._alert_text
        self._alert_mask = m
        self.ocr_calls += 1
        self._alert_text = status.read_alert(m)
        return self._alert_text

    def popups(self, frame) -> list[str]:
        if _white(self._roi(frame, "popups"), 220).mean() < 0.003:
            return []
        self.ocr_calls += 1
        return d.read_popups(frame, self.layout)

    def ammo(self, frame) -> dict:
        rows = d.weapon_rows(frame, self.layout)
        return {"ammo_1": d.read_ammo(frame, self.layout, 1, rows),
                "ammo_2": d.read_ammo(frame, self.layout, 2, rows)}

    def read(self, frame) -> dict:
        lay = self.layout
        r = {"enemies": d.read_roster(frame, lay, "enemy"),
             "team_roster": d.read_roster(frame, lay, "own"),
             "drone_view": int(d.is_drone_view(frame, lay)),
             "drone_lost": int(d.is_drone_lost(frame, lay)),
             "lion_scan": int(d.is_lion_scan(frame, lay)),
             "planted": int(d.is_planted(frame, lay)),
             "status": status.read_status(frame, lay)}
        if self.use_ocr or load_templates("clock"):  # with templates these need no OCR
            r.update(clock_s=d.read_clock(frame, lay),
                     unique=d.read_counter(frame, lay, "unique"),
                     row_upper=d.read_counter(frame, lay, "row_upper"),
                     row_lower=d.read_counter(frame, lay, "row_lower"),
                     health=d.read_health(frame, lay),
                     **self.ammo(frame))
        if self.use_ocr:
            r["round_label"] = self.round_label(frame) if r.get("clock_s") is not None else ""
            r["versus"] = self.versus(frame) if r.get("clock_s") is not None else ""
            r.update(callout_raw=self.callout(frame), death=self.death(frame))
            # who killed the player: the operator named on the death card
            r["death_op"] = status.read_death_op(frame, lay) if r["death"] else ""
            if r["death"]:
                self.ocr_calls += 1
            r["alert"] = self.alert(frame) if r.get("clock_s") is not None else ""
            if self.hud_model is None:
                r["popups"] = "|".join(self.popups(frame))
            # operator select has no round clock; it names the map
            r["map_name"] = (d.read_map_name(frame, lay) or "") if r.get("clock_s") is None else ""
            # the team lineup screen (before each round) names every teammate's operator
            r["lineup"] = self._lineup.read(frame)
            self.ocr_calls += self._lineup.ocr_calls
            self._lineup.ocr_calls = 0
            # and, on defense, the bomb site's two rooms
            r["objective"] = self._objective.read(frame) if r["lineup"] else ""
            self.ocr_calls += self._objective.ocr_calls
            self._objective.ocr_calls = 0
        if self.hud_model is not None:
            m = self.hud_model.read(frame)
            r["popups"] = m["popups"]
            r["killfeed"] = killfeed_code(m["killfeed"])
            r["kf_boxes"] = encode_boxes(m["killfeed_boxes"])
        r.update(read_icons(frame, lay))   # secondary-gadget icons (template match, no OCR)
        r["team"] = read_team(frame, lay) if r.get("clock_s") is not None else ""   # own roster icons
        r["enemy_ops"] = self.enemy_ops(frame, r)
        return r


def read_chunk(job: tuple) -> list[dict]:
    """One part of a parallel scan (scan --jobs): (video, fps, start, end, layout name,
    use_ocr, use_hud_model) -> rows. Runs in its own process with its own reader state."""
    from .layout import load_layout
    from .priority import lower
    from .source import VideoSource
    video, fps, start, end, layout_name, use_ocr, use_model = job[:7]
    progress_path = job[7] if len(job) > 7 else None          # r6playbook.progress: this part's file
    from .progress import Progress
    lower("below_normal")
    model = load_hud_model(lambda *_: None) if use_model else None
    reader = FrameReader(load_layout(layout_name), use_ocr, model)
    prog = Progress(progress_path, "reading", int((end - start) * fps) + 1)
    from .motion import MOTION_GAP, paired
    rows, motion = [], {}
    for t, frame in VideoSource(video, fps, start, end, MOTION_GAP, paired(reader.layout, motion)):
        rows.append({"video_s": t, **reader.read(frame)})
        prog.step()
    for r in rows:
        if r["video_s"] in motion:
            r["_motion"] = motion[r["video_s"]]
    prog.done = prog.total
    prog._flush()
    return rows


def scan_parallel(video: str, fps: float, start: float, end: float, layout_name: str, use_ocr: bool,
                  use_model: bool, jobs: int, progress: str | None = None) -> list[dict]:
    """The scan split into `jobs` consecutive parts read at once (one process each; a 28-min
    recording reads in a fraction of the time on a many-core CPU). Part boundaries sit on the
    sampling grid, so the rows are the same frames a single pass would read."""
    from concurrent.futures import ProcessPoolExecutor
    step = 1.0 / fps
    n_samples = int((end - start) / step) + 1
    cuts = [start + round(k * n_samples / jobs) * step for k in range(jobs)] + [end + step]
    from .progress import part_path
    parts = [(video, fps, round(a, 4), round(b - step / 2, 4), layout_name, use_ocr, use_model)
             for a, b in zip(cuts, cuts[1:]) if b - step / 2 >= a]
    if progress:
        parts = [p + (part_path(progress, i),) for i, p in enumerate(parts)]
    with ProcessPoolExecutor(len(parts)) as pool:
        chunks = list(pool.map(read_chunk, parts))
    rows = [r for c in chunks for r in c]
    rows.sort(key=lambda r: r["video_s"])
    return rows


def killfeed_code(entries: list[str]) -> str:
    """Kill feed entries top to bottom as letters: E an enemy died, A someone on your team
    (you included). '' when the feed is empty."""
    return "".join("E" if e == "enemy" else "A" for e in entries)


def load_hud_model(log=print):
    """The HUD model when it can run here at speed (the ONNX model on a GPU: DirectML or CUDA),
    else None and the OCR readers do the work. HUD elements only, so it's allowed live (see
    r6playbook.guard for what isn't). R6PLAYBOOK_HUD_CPU=1 uses it on the CPU too (~3x slower)."""
    import os
    try:
        from .hud_model import HudModel
        m = HudModel()
        if m.device in ("CPUExecutionProvider", "cpu") and os.environ.get("R6PLAYBOOK_HUD_CPU") != "1":
            log("HUD model not used: no GPU for it (the OCR readers do the work)")
            return None
        return m
    except Exception as e:          # no model or no onnxruntime: the OCR readers still work
        log(f"HUD model not used ({type(e).__name__}: {e})")
        return None


def mark_drone_losses(video_path: str, rows: list[dict], layout: Layout, step: float = 0.1) -> int:
    """The red 'drone destroyed' X shows for only ~0.5 s, so a 2 fps scan can miss it. For
    every drone view that ends between two samples, look at the frames in between (and the
    last drone frame) at `step` s and set drone_lost=1 on the last drone row if the X shows.
    Returns how many drone views were found destroyed."""
    from .frames import FrameReader as Frames
    fr = Frames(video_path)
    found = 0
    try:
        for a, b in zip(rows, rows[1:]):
            if not (a.get("drone_view") and not b.get("drone_view")):
                continue
            if a.get("drone_lost"):
                found += 1
                continue
            t = a["video_s"]
            while t < b["video_s"]:
                frame = fr.at(t)
                if frame is not None and d.is_drone_lost(frame, layout):
                    a["drone_lost"] = 1
                    found += 1
                    break
                t += step
    finally:
        fr.close()
    return found


def densify(video_path: str, rows: list[dict], layout: Layout, windows: list[tuple[float, float]],
            fps: float = 4.0, use_ocr: bool = True, hud_model=None) -> int:
    """Read extra frames inside each (start, end) window until it's sampled at `fps`: a new
    frame goes halfway into every gap longer than 1/fps. Fights are where timing matters
    (who shot first, a kill with no damage within 2 s), and 2 fps is too coarse for that.
    Adds rows in place, keeps them sorted, returns how many were added. Running it again
    adds nothing."""
    gap = 1.0 / fps
    times = sorted(r["video_s"] for r in rows)
    targets = []
    for a, b in windows:
        inside = [t for t in times if a <= t <= b]
        for t0, t1 in zip(inside, inside[1:]):
            if t1 - t0 > gap * 1.5:
                k = round((t1 - t0) / gap)
                targets += [round(t0 + (t1 - t0) * i / k, 2) for i in range(1, k)]
    if not targets:
        return 0
    reader = FrameReader(layout, use_ocr, hud_model)   # its own OCR state: these frames are out of order
    from .frames import frames_at
    added = 0
    for t, frame in frames_at(video_path, set(targets)):
        rows.append({"video_s": t, **reader.read(frame)})
        added += 1
    rows.sort(key=lambda r: r["video_s"])
    return added


def fill_column(video_path: str, rows: list[dict], name: str, read) -> int:
    """Fill a column added after a scan (read(frame) -> value) for rows that lack it, in one
    pass through the video by the rows' real times (r6playbook.frames: decodes forward, seeks only
    over long gaps). Returns how many rows were filled."""
    todo = sorted((r for r in rows if r.get(name) in (None, "")), key=lambda r: r["video_s"])
    if not todo:
        return 0
    from .frames import FrameReader as Frames
    n = 0
    with Frames(video_path) as fr:
        for r in todo:
            frame = fr.at(r["video_s"])
            if frame is not None:
                r[name] = read(frame)
                n += 1
    return n
