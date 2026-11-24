"""Frame sources. The scanner only needs an iterable of (seconds, BGR frame), so a live
screen-capture source can later replace VideoSource without touching the detectors."""
from __future__ import annotations

from collections.abc import Iterator

import cv2


class VideoSource:
    """Samples a video file at `fps` frames per second between `start` and `end` seconds."""

    def __init__(self, path: str, fps: float = 2.0, start: float = 0.0, end: float | None = None):
        self.path, self.fps, self.start, self.end = path, fps, start, end
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            raise OSError(f"could not open video: {path}")
        self.video_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()

    @property
    def duration(self) -> float:
        return self.frame_count / self.video_fps

    def __iter__(self) -> Iterator[tuple[float, object]]:
        cap = cv2.VideoCapture(self.path)
        step = max(1, int(round(self.video_fps / self.fps)))
        i = int(self.start * self.video_fps)
        last = int(self.end * self.video_fps) if self.end is not None else None
        if i:
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        try:
            while last is None or i <= last:
                if (i - int(self.start * self.video_fps)) % step == 0:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    yield round(i / self.video_fps, 2), frame
                elif not cap.grab():
                    break
                i += 1
        finally:
            cap.release()

    def sample(self, n: int = 12) -> list[tuple[float, object]]:
        """n frames spread evenly over the selected range (used for calibration)."""
        cap = cv2.VideoCapture(self.path)
        a = self.start
        b = self.end if self.end is not None else self.duration
        out = []
        for k in range(n):
            t = a + (b - a) * (k + 0.5) / n
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * self.video_fps))
            ok, frame = cap.read()
            if ok:
                out.append((round(t, 2), frame))
        cap.release()
        return out
