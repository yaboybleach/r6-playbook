"""When a match starts and ends, from your own screen (the recorder's per-match files).

About once a second the recorder looks at the monitor it records and asks one question: is
the in-round HUD showing? (the HUD model finds the enemy roster icons in the top bar). Nothing
here reads the game world or touches the game: it's the same kind of look at your own HUD as
`r6playbook live`, at a much lower rate.

MatchTracker turns those yes/no looks into matches:
- a match starts at the first look of a run that says "HUD" (CONFIRM looks within CONFIRM_S);
- it ends when the HUD has been gone for END_GAP s. Between rounds the HUD is away for the
  round-end screens, killcam and operator select: 70-165 s on 10 recorded matches. Between two
  matches it was 312 s. END_GAP sits between the two; if two matches still end up in one file,
  the scan splits it (the map changes at operator select).
The recorder keeps PRE s before the start (operator select, the lineup the scan reads) and
POST s after the last HUD (the end screens).

The HUD is the fallback. Siege's own replay files decide when they're there (every player with
Match Replay on): Siege creates a match's folder when round 1 ends, named with the time the match
began, so the recorder keeps the last REPLAY_BUFFER_S of video and marks the match from that time
when the folder appears (begin()). The match ends when a round file says it's decided, when the
next match's folder appears, or when no round has been written for IDLE_END_S. A match started
this way, or by hand, ignores the HUD gap: a HUD the model can't read (another layout, aspect
ratio or colour) can't end it, or lose it.
"""
from __future__ import annotations

from dataclasses import dataclass, field

END_GAP = 240.0
CONFIRM = 3
CONFIRM_S = 10.0
PRE = 120.0
POST = 60.0
END_POST = 20.0         # a match ended by its replay: keep this much after (the result screens)
QUIET_S = 90.0          # ...and don't start a new match for this long (the last round's screens)
REC_SETTLE_S = 2.0      # a round file untouched this long is complete
REC_POLL_S = 3.0        # how often the replay folder is looked at
REPLAY_BUFFER_S = 720.0 # video kept outside a match: round 1 ends (and its folder appears) well within this
START_MARGIN_S = 30.0   # a replay-started match begins this long before its folder's time (the queue pop)
IDLE_END_S = 600.0      # a replay-started match with no new round this long is over (a forfeit, an unknown mode)
MANUAL_END_POST = 5.0   # "save now": keep this much after the key press
ROSTER_MIN = 3          # roster icons that make "the HUD is showing"
ROSTER_CONF = 0.5


@dataclass
class MatchTracker:
    end_gap: float = END_GAP
    confirm: int = CONFIRM
    confirm_s: float = CONFIRM_S
    start: float | None = None          # first HUD look of the match in progress
    last: float | None = None           # latest HUD look
    quiet_until: float = float("-inf")  # after a match ended by its replay: no new match before this
    held: str | None = None             # "replay" or "manual": the HUD gap doesn't end this match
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
            elif self.held:
                pass                    # ended by its replay or by hand, not by the HUD going away
            elif t - self.last > self.end_gap:
                out.append(("end", self.start, self.last))
                self.start = self.last = None
                self._recent = []
            return out
        if hud and t >= self.quiet_until:
            self._recent = [x for x in self._recent if t - x <= self.confirm_s] + [t]
            if len(self._recent) >= self.confirm:
                self.start, self.last = self._recent[0], t
                self._recent = []
                out.append(("start", self.start))
        return out

    def begin(self, t_start: float, t_now: float, why: str = "replay") -> list[tuple]:
        """A match known to have started at t_start (its replay folder, or a key press). Returns
        [('start', t)] when this starts a match; a match the HUD already started is kept (its
        start moved earlier if need be) and held from now on."""
        if self.in_match:
            self.start = min(self.start, t_start)
            self.held = self.held or why
            return []
        self.start, self.last, self.held = t_start, max(t_start, t_now), why
        self._recent = []
        return [("start", self.start)]

    def finish(self, t: float, quiet_s: float = QUIET_S) -> list[tuple]:
        """The match is known to be over (its replay says so): end it now. HUD looks in the next
        quiet_s are ignored, so the last round's screens don't start a new match."""
        if not self.in_match:
            return []
        ev = [("end", self.start, self.last)]
        self.start = self.last = self.held = None
        self._recent = []
        self.quiet_until = t + quiet_s
        return ev

    def close(self, t: float) -> list[tuple]:
        """The recording is stopping: a match in progress ends at its last HUD look."""
        if not self.in_match:
            return []
        ev = [("end", self.start, self.last)]
        self.start = self.last = self.held = None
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


class ReplayWatch:
    """Knows a match is over from Siege's own replay files instead of waiting END_GAP s. Siege
    writes each round's .rec within seconds of the round ending, with both teams' scores after
    it; once a round file of the match in progress shows a decided score, the match is over.
    Only reads files the game has already written (never the game itself). Modes whose rules
    aren't known (custom games), a forfeit, or no replay folder: the HUD gap decides as before."""

    def __init__(self, folder, since_epoch: float | None = None):
        import time
        from pathlib import Path
        self.folder = Path(folder) if folder else None
        self._seen: dict = {}            # round file -> decided (True/False/None)
        self.since = time.time() if since_epoch is None else since_epoch
        self._known: set = set()         # match folders already reported (or there before we looked)
        try:
            self._known = {d.name for d in self.folder.iterdir() if d.is_dir() and d.name.startswith("Match-")
                           and d.stat().st_ctime < self.since}
        except (OSError, AttributeError):
            pass

    @staticmethod
    def folder_time(name: str) -> float | None:
        """The match's start (epoch s) from its folder's name: Match-2026-12-01_20-39-49-39752."""
        import re
        from datetime import datetime
        m = re.match(r"Match-(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})", name)
        if not m:
            return None
        try:
            return datetime.strptime(m.group(1), "%Y-%m-%d_%H-%M-%S").timestamp()
        except ValueError:
            return None

    def new_match(self):
        """(folder name, its start in epoch s) for a match folder that appeared since the last
        look and holds a complete round, else None. Folders from before the recorder started are
        never reported."""
        import time
        if self.folder is None:
            return None
        try:
            dirs = [d for d in self.folder.iterdir() if d.is_dir() and d.name.startswith("Match-") and d.name not in self._known]
        except OSError:
            return None
        now = time.time()
        for d in sorted(dirs, key=lambda d: d.name):
            try:
                ok = any(f.stat().st_size > 0 and now - f.stat().st_mtime >= REC_SETTLE_S for f in d.glob("*.rec"))
            except OSError:
                ok = False
            if not ok:
                continue
            self._known.add(d.name)
            start = self.folder_time(d.name)
            if start is None or start < self.since - REPLAY_BUFFER_S:
                continue
            return d.name, start
        return None

    def last_round(self, name: str) -> float | None:
        """When the newest round file of a match folder was written (epoch s)."""
        try:
            return max((f.stat().st_mtime for f in (self.folder / name).glob("*.rec")), default=None)
        except OSError:
            return None

    def decided_since(self, since_epoch: float, now_epoch: float | None = None) -> bool:
        """True when a complete round file written after since_epoch (the match's start, wall
        clock) says the match is decided."""
        import time
        from .. import replays
        if self.folder is None or not self.folder.is_dir():
            return False
        now_epoch = now_epoch or time.time()
        try:
            newest = max((d for d in self.folder.iterdir() if d.is_dir() and d.name.startswith("Match-")),
                         key=lambda d: d.stat().st_mtime, default=None)
            if newest is None:
                return False
            recs = [f for f in newest.glob("*.rec")]
        except OSError:
            return False
        for f in recs:
            try:
                st = f.stat()
            except OSError:
                continue
            if st.st_mtime < since_epoch or now_epoch - st.st_mtime < REC_SETTLE_S or st.st_size == 0:
                continue                 # an earlier match, or still being written
            key = (str(f), st.st_size, st.st_mtime)
            if key not in self._seen:
                try:
                    fields, _ = replays.header(f)
                    self._seen[key] = replays.decided(fields)
                except (OSError, ValueError):
                    self._seen[key] = None
            if self._seen[key]:
                return True
        return False
