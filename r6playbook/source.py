"""Frame sources. The scanner only needs an iterable of (seconds, BGR frame), so a live
screen-capture source can later replace VideoSource without touching the detectors."""
from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import cv2

PREFETCH = int(os.environ.get("R6PLAYBOOK_PREFETCH", "6"))   # samples decoded ahead (0: in the reading thread)


def prefetched(items: Iterator, depth: int) -> Iterator:
    """items, produced by a background thread up to `depth` ahead. An error in the producer is
    raised here; stopping early (break, close) stops the producer."""
    import queue
    import threading
    q: queue.Queue = queue.Queue(maxsize=max(1, depth))
    stop = threading.Event()
    END = object()

    def put(x) -> bool:
        while not stop.is_set():
            try:
                q.put(x, timeout=0.2)
                return True
            except queue.Full:
                continue
        return False

    def produce():
        try:
            for x in items:
                if not put((None, x)):
                    return
            put((None, END))
        except BaseException as e:      # noqa: BLE001 - handed to the reader
            put((e, None))
        finally:
            close = getattr(items, "close", None)
            if close:
                close()

    th = threading.Thread(target=produce, name="r6playbook-decode", daemon=True)
    th.start()
    try:
        while True:
            err, x = q.get()
            if err is not None:
                raise err
            if x is END:
                return
            yield x
    finally:
        stop.set()
        th.join(timeout=5)


class VideoSource:
    """Samples a video file at `fps` frames per second between `start` and `end` seconds."""

    def __init__(self, path: str, fps: float = 2.0, start: float = 0.0, end: float | None = None,
                 pair_gap: float | None = None, on_pair=None):
        """pair_gap, on_pair: also hand on_pair(t, frame, later) the frame pair_gap s after each
        sample (later None at the end of the video). Motion needs that pair; the frames in
        between are decoded anyway, so it costs one colour conversion, not another pass."""
        self.path, self.fps, self.start, self.end = path, fps, start, end
        self.pair_gap, self.on_pair = pair_gap, on_pair
        # PyAV, not OpenCV: the installed app leaves out OpenCV's own FFmpeg (39 MB).
        import av
        try:
            c = av.open(path)
        except (OSError, av.error.FFmpegError) as e:
            why = "the file isn't there" if not Path(path).is_file() else "it's damaged or wasn't saved completely"
            raise OSError(f"could not open video: {path} ({why})") from e
        with c:
            vs = next((s for s in c.streams if s.type == "video"), None)
            if vs is None:
                raise OSError(f"could not open video: {path} (it has no video)")
            rate = vs.average_rate or vs.guessed_rate
            self.video_fps = float(rate) if rate else 30.0
            self.width, self.height = vs.codec_context.width, vs.codec_context.height
            self._duration = c.duration / 1e6 if c.duration else (
                float(vs.duration * vs.time_base) if vs.duration else None)
            self.frame_count = vs.frames or int((self._duration or 0) * self.video_fps)

    @property
    def duration(self) -> float:
        return self._duration or self.frame_count / self.video_fps

    def _decoded(self) -> Iterator[tuple[float, object, object]]:
        """(t, frame, later) for each sample, decoded in order (later: the pair_gap frame)."""
        from .frames import FrameReader
        step = 1.0 / self.fps
        stop = self.end if self.end is not None else self.duration
        pairs = self.pair_gap is not None and self.on_pair is not None
        with FrameReader(self.path) as r:
            k = 0
            while True:
                t = round(self.start + k * step, 4)
                if t > stop + 1e-6 or t >= self.duration:
                    break
                frame = r.at(t)
                if frame is None:
                    break
                k += 1
                later = None
                if pairs and t + self.pair_gap < self.duration:
                    later = r.at(t + self.pair_gap)
                yield t, frame, later

    def __iter__(self) -> Iterator[tuple[float, object]]:
        """(t, frame) every 1/fps s from start: the frame on screen at t, by the frames' own
        timestamps (r6playbook.frames: the recordings' frame rate varies, so counting frames drifts
        from the real time by seconds).

        The video is decoded a few samples ahead in a second thread (PREFETCH), so decoding runs
        while the HUD of the frame before is being read instead of one after the other (FFmpeg
        lets go of Python's lock while it decodes)."""
        pairs = self.pair_gap is not None and self.on_pair is not None
        for t, frame, later in (prefetched(self._decoded(), PREFETCH) if PREFETCH else self._decoded()):
            yield round(t, 2), frame
            if pairs:
                self.on_pair(round(t, 2), frame, later)

    def sample(self, n: int = 12) -> list[tuple[float, object]]:
        """n frames spread evenly over the selected range (used for calibration)."""
        from .frames import frames_at
        a = self.start
        b = self.end if self.end is not None else self.duration
        return [(round(t, 2), f) for t, f in frames_at(self.path, [a + (b - a) * (k + 0.5) / n for k in range(n)])]
