"""A light stream of a recording for phones (r6playbook.app.phone): HLS made on request.

Recordings are 1080p60 at about 16 Mbit/s: too much for a phone on mobile data, and for a home
connection's upload. A phone gets the same recording as HLS instead (Apple's streaming format,
which Safari plays itself): a playlist of SEG_S-second pieces at 720p30, about 2.5-3 Mbit/s. Each
piece is made only when the phone asks for it, on the graphics card (NVENC, or the CPU when there
isn't one), in a fraction of a second, so jumping anywhere in the match stays quick. Nothing is
written to disk: the last pieces made are kept in memory for a phone that asks again.

Pieces are MPEG-TS with the recording's own timestamps, so they join up exactly: video frames are
picked on a 30 fps grid from the recording's timestamps (recordings have a variable frame rate),
and the sound (the first track: the full mix) is cut at exact sample positions.
"""
from __future__ import annotations

import io
import math
import threading
from collections import OrderedDict
from fractions import Fraction
from pathlib import Path

SEG_S = 6.0
WIDTH, HEIGHT = 1280, 720
FPS = 30
VIDEO_BITRATE = 2_000_000       # about 2.5 Mbit/s with the sound and MPEG-TS
AUDIO_RATE = 48000
AUDIO_BITRATE = 128_000
CACHE_N = 24                      # pieces kept in memory (about 2 minutes of video)
TS = 90000                        # MPEG-TS clock


def duration(video: Path | str) -> float:
    import av
    with av.open(str(video)) as c:
        if c.duration:
            return c.duration / 1e6
        s = c.streams.video[0]
        return float(s.duration * s.time_base) if s.duration else 0.0


def playlist(total_s: float, seg_s: float = SEG_S) -> str:
    """The HLS playlist of a whole recording: every piece, so the phone can jump anywhere."""
    n = max(1, math.ceil(total_s / seg_s))
    lines = ["#EXTM3U", "#EXT-X-VERSION:3", f"#EXT-X-TARGETDURATION:{math.ceil(seg_s)}",
             "#EXT-X-PLAYLIST-TYPE:VOD", "#EXT-X-MEDIA-SEQUENCE:0"]
    for i in range(n):
        d = min(seg_s, total_s - i * seg_s) if total_s > 0 else seg_s
        lines += [f"#EXTINF:{max(d, 0.1):.3f},", f"{i}.ts"]
    lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def _encoder(name: str | None = None) -> tuple[str, dict]:
    if not name:
        from .capture.video import pick_encoder
        name = pick_encoder()
    rate = str(VIDEO_BITRATE)
    opts = {"h264_nvenc": {"preset": "p4", "rc": "vbr", "b": rate, "maxrate": str(VIDEO_BITRATE * 3 // 2),
                           "bufsize": str(VIDEO_BITRATE * 2), "bf": "0", "g": str(FPS * 2)},
            "libx264": {"preset": "veryfast", "b": rate, "maxrate": str(VIDEO_BITRATE * 3 // 2),
                        "bufsize": str(VIDEO_BITRATE * 2), "bf": "0", "g": str(FPS * 2)}}
    return name, opts.get(name, {"b": rate, "g": str(FPS * 2)})


def segment(video: Path | str, n: int, seg_s: float = SEG_S, threads: int = 0, encoder: str | None = None) -> bytes:
    """Piece n of the recording as MPEG-TS (720p30 H.264 and AAC). On the graphics card's
    encoder, or the CPU's (libx264) when that one won't start."""
    name = _encoder(encoder)[0]
    try:
        return _segment(video, n, seg_s, threads, name)
    except Exception:                           # noqa: BLE001  (an encoder that won't open here)
        if name == "libx264":
            raise
        return _segment(video, n, seg_s, threads, "libx264")


def _segment(video, n: int, seg_s: float, threads: int, encoder: str) -> bytes:
    import av
    import numpy as np
    start, end = n * seg_s, (n + 1) * seg_s
    name, vopts = _encoder(encoder)
    buf = io.BytesIO()
    with av.open(str(video)) as inp:
        vin = inp.streams.video[0]
        vin.thread_type = "AUTO"
        if threads:
            vin.codec_context.thread_count = threads
        ain = inp.streams.audio[0] if inp.streams.audio else None
        out = av.open(buf, "w", format="mpegts")
        try:
            vout = out.add_stream(name, rate=FPS, options=vopts)
            vout.width, vout.height, vout.pix_fmt = WIDTH, HEIGHT, "yuv420p"
            vout.time_base = Fraction(1, TS)
            vout.codec_context.time_base = Fraction(1, TS)
            aout = None
            if ain is not None:
                aout = out.add_stream("aac", rate=AUDIO_RATE)
                aout.layout = "stereo"
                aout.bit_rate = AUDIO_BITRATE
                aout.time_base = Fraction(1, AUDIO_RATE)
                resampler = av.AudioResampler(format="fltp", layout="stereo", rate=AUDIO_RATE)
            # from the keyframe before the start (recordings have one every 2 s)
            inp.seek(int(max(0.0, start - 0.5) / vin.time_base), stream=vin, backward=True)
            a0, a1 = round(start * AUDIO_RATE), round(end * AUDIO_RATE)
            pcm, v_done = [], False
            slots, k = round((end - start) * FPS), 0        # the 30 fps grid of this piece
            last = [None, None, None]                       # the latest frame: [frame, its time, 720p copy]

            def emit_until(t):
                """Show the latest frame in every slot before time t (a gap in the recording
                repeats the frame before it)."""
                nonlocal k
                while k < slots and start + (k + 0.5) / FPS < t:
                    if last[0] is not None:
                        if last[2] is None:
                            last[2] = last[0].reformat(width=WIDTH, height=HEIGHT, format="yuv420p")
                        f = last[2]
                        f.pts, f.time_base = round((start + k / FPS) * TS), Fraction(1, TS)
                        for p in vout.encode(f):
                            out.mux(p)
                    k += 1
            a_done = ain is None
            streams = [vin] + ([ain] if ain is not None else [])
            for packet in inp.demux(*streams):
                if v_done and a_done:
                    break
                if packet.dts is None:
                    continue
                if packet.stream is vin:
                    if v_done:
                        continue
                    for frame in packet.decode():
                        t = frame.time
                        if t is None:
                            continue
                        emit_until(t)
                        if k >= slots:
                            v_done = True
                            break
                        last[:] = [frame, t, None]
                elif not a_done:
                    for frame in packet.decode():
                        for r in resampler.resample(frame):
                            if r.pts is None:
                                continue
                            s0 = round(float(r.pts * r.time_base) * AUDIO_RATE)
                            arr = r.to_ndarray()
                            lo, hi = max(a0, s0), min(a1, s0 + arr.shape[1])
                            if hi > lo:
                                pcm.append(arr[:, lo - s0:hi - s0])
                            if s0 + arr.shape[1] >= a1:
                                a_done = True
            if not v_done and last[0] is not None:      # the recording's end: its last frame
                emit_until(last[1] + 1.0 / FPS)
            for p in vout.encode():
                out.mux(p)
            if aout is not None and pcm:
                data = np.ascontiguousarray(np.concatenate(pcm, axis=1), dtype=np.float32)
                pos = 0
                while pos < data.shape[1]:
                    chunk = np.ascontiguousarray(data[:, pos:pos + 1024])
                    af = av.AudioFrame.from_ndarray(chunk, format="fltp", layout="stereo")
                    af.sample_rate = AUDIO_RATE
                    af.pts = a0 + pos
                    af.time_base = Fraction(1, AUDIO_RATE)
                    for p in aout.encode(af):
                        out.mux(p)
                    pos += chunk.shape[1]
                for p in aout.encode():
                    out.mux(p)
        finally:
            out.close()
    return buf.getvalue()


class Segments:
    """Makes pieces on request: at most two at a time, the last CACHE_N kept in memory, and the
    next piece made ahead so playing on never waits."""

    def __init__(self, maker=segment, size: int = CACHE_N):
        self.maker, self.size = maker, size
        self._cache: OrderedDict = OrderedDict()
        self._lock = threading.Lock()
        self._busy = threading.Semaphore(2)
        self._durations: dict = {}

    def duration(self, video: Path) -> float:
        key = (str(video), video.stat().st_mtime)
        if key not in self._durations:
            self._durations[key] = duration(video)
        return self._durations[key]

    def get(self, video: Path, n: int, threads: int = 0, ahead: int = 1) -> bytes:
        data = self._get(video, n, threads)
        last = math.ceil(self.duration(video) / SEG_S) - 1
        for k in range(n + 1, min(n + ahead, last) + 1):
            threading.Thread(target=self._warm, args=(video, k, threads), daemon=True).start()
        return data

    def _warm(self, video: Path, n: int, threads: int) -> None:
        try:
            self._get(video, n, threads)
        except Exception:                       # noqa: BLE001  (the phone asks again if it needs it)
            pass

    def _get(self, video: Path, n: int, threads: int = 0) -> bytes:
        key = (str(video), video.stat().st_mtime, n)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        with self._busy:
            with self._lock:                    # made by another request meanwhile
                if key in self._cache:
                    return self._cache[key]
            data = self.maker(video, n, threads=threads)
        with self._lock:
            self._cache[key] = data
            while len(self._cache) > self.size:
                self._cache.popitem(last=False)
        return data
