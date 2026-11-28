"""When a match starts and ends, from your own screen (the recorder's per-match files).

About once a second the recorder looks at the monitor it records and asks one question: is
the in-round HUD showing? (the HUD model finds the enemy roster icons in the top bar). Nothing
here reads the game world or touches the game: it's the same kind of look at your own HUD as
`r6hud live`, at a much lower rate.

MatchTracker turns those yes/no looks into matches:
- a match starts at the first look of a run that says "HUD" (CONFIRM looks within CONFIRM_S);
- it ends when the HUD has been gone for END_GAP s. Between rounds the HUD is away for the
  round-end screens, killcam and operator select: 70-165 s on 10 recorded matches. Between two
  matches it was 312 s. END_GAP sits between the two; if two matches still end up in one file,
  the scan splits it (the map changes at operator select).
The recorder keeps PRE s before the start (operator select, the lineup the scan reads) and
POST s after the last HUD (the end screens).
"""
from __future__ import annotations

from dataclasses import dataclass, field

END_GAP = 240.0
CONFIRM = 3
CONFIRM_S = 10.0
PRE = 120.0
POST = 60.0
ROSTER_MIN = 3          # roster icons that make "the HUD is showing"
ROSTER_CONF = 0.5


@dataclass
class MatchTracker:
    end_gap: float = END_GAP
    confirm: int = CONFIRM
    confirm_s: float = CONFIRM_S
    start: float | None = None          # first HUD look of the match in progress
    last: float | None = None           # latest HUD look
    _recent: list = field(default_factory=list)

    @property
    def in_match(self) -> bool:
        return self.start is not None

    def update(self, t: float, hud: bool) -> list[tuple]:
        """One look at time t (s). Returns events: ('start', t_start) and ('end', t_start, t_last)."""
        out = []
        if self.in_match:
            if hud:
                self.last = t
            elif t - self.last > self.end_gap:
                out.append(("end", self.start, self.last))
                self.start = self.last = None
                self._recent = []
            return out
        if hud:
            self._recent = [x for x in self._recent if t - x <= self.confirm_s] + [t]
            if len(self._recent) >= self.confirm:
                self.start, self.last = self._recent[0], t
                self._recent = []
                out.append(("start", self.start))
        return out

    def close(self, t: float) -> list[tuple]:
        """The recording is stopping: a match in progress ends at its last HUD look."""
        if not self.in_match:
            return []
        ev = [("end", self.start, self.last)]
        self.start = self.last = None
        return ev


class HudProbe:
    """Looks at one monitor: True when the in-round HUD (the enemy roster) is on it. Runs the
    HUD model on the CPU so it never competes with the game for the graphics card."""

    def __init__(self, bbox: tuple[int, int, int, int], device: str = "cpu", width: int = 1280):
        from ..hud_model import HudModel
        self.bbox, self.width = bbox, width
        self.model = HudModel(device=device)

    def grab(self):
        import numpy as np
        from PIL import ImageGrab
        img = ImageGrab.grab(bbox=self.bbox, all_screens=True)
        if img.width > self.width:
            img = img.resize((self.width, round(img.height * self.width / img.width)))
        return np.asarray(img)[:, :, ::-1].copy()          # RGB -> BGR

    def hud(self, frame=None) -> bool:
        frame = self.grab() if frame is None else frame
        n = sum(1 for name, conf, _ in self.model.detect(frame) if name.startswith("enemy_") and conf >= ROSTER_CONF)
        return n >= ROSTER_MIN
