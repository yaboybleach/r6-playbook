"""Reads one frame into a row of values. Stateful so the slow tesseract readers only run
when there's something new for them: the callout when its text changes, the death card and
pop-ups when there's enough bright text in their region."""
from __future__ import annotations

import cv2
import numpy as np

from . import detectors as d
from .digits import load_templates
from .layout import Layout, crop


def _white(img, thresh=200):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.size else img
    return g > thresh if img.size else np.zeros((1, 1), bool)


class FrameReader:
    def __init__(self, layout: Layout, use_ocr: bool = True):
        self.layout, self.use_ocr = layout, use_ocr
        self._callout_mask, self._callout_text = None, ""
        self.ocr_calls = 0

    def _roi(self, frame, name):
        h, w = frame.shape[:2]
        return crop(frame, self.layout.box(name, w, h))

    def callout(self, frame) -> str:
        """Raw callout reads joined with '|'. Re-OCR only when the white text pixels change
        (IoU < 0.85 with the last read); r6hud.callouts resolves them to room names later."""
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

    def death(self, frame) -> str:
        if _white(self._roi(frame, "death")).mean() < 0.03:
            return ""
        self.ocr_calls += 1
        return d.read_death(frame, self.layout)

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
             "drone_view": int(d.is_drone_view(frame, lay))}
        if self.use_ocr or load_templates("clock"):  # with templates these need no OCR
            r.update(clock_s=d.read_clock(frame, lay),
                     unique=d.read_counter(frame, lay, "unique"),
                     row_upper=d.read_counter(frame, lay, "row_upper"),
                     row_lower=d.read_counter(frame, lay, "row_lower"),
                     health=d.read_health(frame, lay),
                     **self.ammo(frame))
        if self.use_ocr:
            r.update(callout_raw=self.callout(frame), death=self.death(frame),
                     popups="|".join(self.popups(frame)))
            # operator select has no round clock; it names the map
            r["map_name"] = (d.read_map_name(frame, lay) or "") if r.get("clock_s") is None else ""
        return r
