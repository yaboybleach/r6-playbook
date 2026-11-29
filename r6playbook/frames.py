"""Frames by their real time.

The recordings have a variable frame rate (the recorder skips frames when the screen doesn't
change: ~53 fps on average for 60 fps settings), so "frame number / average fps" drifts from
the real time by seconds, and OpenCV's seeks land a few frames off. Everything that reads a
frame at a time goes through FrameReader instead: PyAV gives each frame's own timestamp, and
the frame at t is the one on screen at t (the last frame that starts at or before t), the
same time a video player and the audio tracks use.

    r = FrameReader("match.mp4")
    img = r.at(540.0)        # BGR array, or None past the end
    r.close()
"""
from __future__ import annotations

SEEK_AHEAD_S = 4.0      # further ahead than this: seek (to the keyframe before) instead of decoding on
EPS = 1e-6


class FrameReader:
    """Reads frames at increasing times; going back, or far ahead, seeks."""

    def __init__(self, path: str):
        import av
        self.path = str(path)
        self.container = av.open(self.path)
        self.stream = self.container.streams.video[0]
        self.stream.thread_type = "AUTO"
        self._it = None
        self._cur = None             # the last frame decoded that starts at or before the last time asked
        self._cur_img = None
        self._next = None            # the frame after it (None: not decoded yet / end)
        self._ended = False
        self.duration = float(self.container.duration / 1e6) if self.container.duration else None

    def close(self):
        self.container.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _decode(self):
        try:
            return next(self._it)
        except StopIteration:
            self._ended = True
            return None

    def _seek(self, t: float):
        import av
        tb = self.stream.time_base
        back = 0.0
        while True:
            target = max(0.0, t - back)
            try:
                self.container.seek(int(target / tb), stream=self.stream, backward=True)
            except av.error.FFmpegError:
                # FFmpeg can't seek back to a time before the first keyframes when the video
                # starts after 0 (House: frames from 0.25 s): start from the beginning instead
                self.container.seek(0, stream=self.stream, backward=True)
                target = 0.0
            self._it = self.container.decode(self.stream)
            self._ended = False
            first = self._decode()
            if first is None or first.time <= t + EPS or target == 0.0:
                break
            back = back * 2 or 2.0   # landed after t (no keyframe before it in the index): go further back
        self._cur, self._cur_img, self._next = None, None, first

    def at(self, t: float):
        """The frame on screen at t s (BGR), the first frame for a time before it, None past the end."""
        cur = self._cur
        if self._it is None or (cur is not None and (t < cur.time - EPS or t - cur.time > SEEK_AHEAD_S)):
            self._seek(t)
        if self._cur is None and self._next is None and not self._ended:
            self._next = self._decode()
        while self._next is not None and self._next.time <= t + EPS:
            self._cur, self._cur_img = self._next, None
            self._next = self._decode()
        if self._cur is None:              # before the first frame
            if self._next is None:
                return None
            self._cur, self._cur_img = self._next, None
            self._next = self._decode()
        if self._next is None and self._ended and t > self._cur.time + 1.0:
            return None                    # past the end of the video
        if self._cur_img is None:
            self._cur_img = self._cur.to_ndarray(format="bgr24")
        return self._cur_img

    @property
    def time(self) -> float | None:
        """Start time of the frame at() returned last."""
        return None if self._cur is None else float(self._cur.time)


def frames_at(path: str, times) -> list[tuple[float, object]]:
    """(t, frame) for each time, in time order (one reader, seeking only when needed)."""
    out = []
    with FrameReader(path) as r:
        for t in sorted(times):
            f = r.at(t)
            if f is not None:
                out.append((t, f))
    return out
