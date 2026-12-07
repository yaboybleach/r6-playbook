"""HUD layout model.

The base layout (layouts/base.json) pins every HUD element to an anchor on the screen with
offsets in frame-height units. A profile (layouts/<name>.json) supplies the player-specific
settings: horizontal stretch, HUD margin (inset) and HUD scale, plus optional per-element
overrides. Layout.box(name, w, h) turns that into a pixel rectangle for a given frame size.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

LAYOUT_DIR = Path(__file__).parent / "layouts"


def _load_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class Layout:
    name: str
    stretch: float = 1.0
    inset_x: float = 0.0
    inset_y: float = 0.0
    scale: float = 1.0
    overrides: dict = field(default_factory=dict)
    description: str = ""
    base: dict = field(default_factory=lambda: _load_json(LAYOUT_DIR / "base.json"))

    # ---- geometry ---------------------------------------------------------------
    def _anchor_px(self, ax: float, ay: float, w: int, h: int) -> tuple[float, float]:
        return (w * (self.inset_x + ax * (1 - 2 * self.inset_x)),
                h * (self.inset_y + ay * (1 - 2 * self.inset_y)))

    def _place(self, anchor, box, w, h) -> tuple[int, int, int, int]:
        px, py = self._anchor_px(anchor[0], anchor[1], w, h)
        sx, sy = h * self.stretch * self.scale, h * self.scale
        x0, y0, x1, y1 = box
        return (int(round(px + x0 * sx)), int(round(py + y0 * sy)),
                int(round(px + x1 * sx)), int(round(py + y1 * sy)))

    def box(self, name: str, w: int, h: int) -> tuple[int, int, int, int]:
        """Pixel rectangle (x0, y0, x1, y1) of a HUD element in a w x h frame."""
        if name in self.overrides:
            x0, y0, x1, y1 = self.overrides[name]
            return int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)
        e = self.base["elements"][name]
        return self._place(e["anchor"], e["box"], w, h)

    def frac(self, name: str, w: int = 1920, h: int = 1080) -> tuple[float, ...]:
        """Same as box() but as fractions of the frame size (handy for comparing layouts)."""
        x0, y0, x1, y1 = self.box(name, w, h)
        return x0 / w, y0 / h, x1 / w, y1 / h

    def status_slots(self, w: int, h: int) -> list[tuple[tuple[int, int, int, int], tuple[int, int, int, int]]]:
        """Status-effect slots left to right: (the slot's box with its ring, the inner box with the glyph)."""
        s = self.base["status_slots"]
        y, r, g = s["y"], s["ring"], s["glyph"]
        return [(self._place(s["anchor"], [c - r, y - r, c + r, y + r], w, h),
                 self._place(s["anchor"], [c - g, y - g, c + g, y + g], w, h)) for c in s["centers"]]

    def slots(self, side: str, w: int, h: int) -> list[tuple[int, int, int, int]]:
        """Pixel rectangles of the five roster slots, left to right. side: 'enemy' or 'own'."""
        r = self.base["roster"]
        sign = 1 if side == "enemy" else -1
        centers = r["centers"] if side == "enemy" else list(reversed(r["centers"]))
        hw, (y0, y1) = r["half_width"], r["y"]
        return [self._place(r["anchor"], (sign * c - hw, y0, sign * c + hw, y1), w, h) for c in centers]

    @property
    def elements(self) -> list[str]:
        return list(self.base["elements"])


def load_layout(name: str) -> Layout:
    p = LAYOUT_DIR / f"{name}.json"
    if not p.exists():
        raise ValueError(f"unknown layout {name!r}; available: {', '.join(available_layouts())}")
    d = _load_json(p)
    overrides = {k: v for k, v in d.get("overrides", {}).items() if not k.startswith("_")}
    return Layout(name=d["name"], stretch=d.get("stretch", 1.0), inset_x=d.get("inset_x", 0.0),
                  inset_y=d.get("inset_y", 0.0), scale=d.get("scale", 1.0), overrides=overrides,
                  description=d.get("description", ""))


def available_layouts() -> list[str]:
    return sorted(p.stem for p in LAYOUT_DIR.glob("*.json") if p.stem != "base")


def crop(frame, box):
    x0, y0, x1, y1 = box
    h, w = frame.shape[:2]
    return frame[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]
