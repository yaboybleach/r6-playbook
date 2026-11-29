"""Screen video for the recorder: Windows Desktop Duplication (ffmpeg's ddagrab) into the
graphics card's hardware encoder (NVENC), in its own process so it never waits on the audio.

Desktop Duplication copies what Windows shows on the monitor, from outside the game, like
OBS's "display capture". It doesn't hook or inject into the game.

Frames keep their real timestamps (a frame Windows didn't deliver leaves a gap instead of
speeding the video up), so the audio stays in sync. The video is written in one-minute pieces
(video_00000.mkv, ...; ffmpeg's segment muxer cuts at a keyframe, every 2 s) listed with their
times in video_segments.csv, so the recorder can keep only the pieces a match needs. Matroska:
if the recorder is killed, what was written is still readable.
"""
from __future__ import annotations

import json
import time
from fractions import Fraction
from pathlib import Path

ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv", "h264_mf")


def pick_encoder(prefer: str | None = None) -> str:
    import av
    for name in ((prefer,) if prefer else ()) + ENCODERS:
        if name and name in av.codecs_available:
            return name
    return "libx264"


SEGMENT_S = 60


def run(out_dir: str, output_idx: int, fps: int, stop, status_path: str, quality: int = 23,
        encoder: str | None = None, segment_s: int = SEGMENT_S, source: str | None = None) -> None:
    """Record until `stop` (a multiprocessing.Event) is set. Writes the first frame's time
    (perf_counter seconds, the clock the audio packets use) to status_path as soon as it has it."""
    import av
    import av.logging
    av.logging.set_level(None)          # ffmpeg's log callback can deadlock a capture thread
    g = av.filter.Graph()
    if source:                          # tests: a synthetic source instead of the screen
        name_, _, args = source.partition("=")
        chain = [g.add(name_, args or None), g.add("format", "bgra")]
    else:
        chain = [g.add("ddagrab", f"output_idx={output_idx}:framerate={fps}:draw_mouse=0"),
                 g.add("hwdownload"), g.add("format", "bgra")]
    sink = g.add("buffersink")
    for a, b in zip(chain, chain[1:] + [sink]):
        a.link_to(b)
    g.configure()                       # waits for the first change on that monitor
    name = pick_encoder(encoder)
    opts = {"h264_nvenc": {"preset": "p4", "tune": "hq", "rc": "vbr", "cq": str(quality), "b": "0",
                           "maxrate": "40M", "bufsize": "80M", "g": str(fps * 2)},
            "libx264": {"preset": "veryfast", "crf": str(quality), "g": str(fps * 2)}}.get(name, {})
    out = Path(out_dir)
    container = av.open(str(out / "video_%05d.mkv"), "w", format="segment",
                        options={"segment_time": str(segment_s), "segment_format": "matroska",
                                 "reset_timestamps": "0", "segment_list": str(out / "video_segments.csv"),
                                 "segment_list_type": "csv", "segment_list_flags": "live"})
    stream = None
    status = {"encoder": name, "video_t0": None, "frames": 0}
    t0 = None
    last = -1
    n = 0
    try:
        while not stop.is_set():
            try:
                fr = g.pull()
            except (EOFError, av.error.EOFError):
                break                   # a test source ran out
            now = time.perf_counter()
            if t0 is None:
                t0 = now - (fr.time or 0.0)
                status["video_t0"] = t0
                Path(status_path).write_text(json.dumps(status), encoding="utf-8")
                stream = container.add_stream(name, options=opts)
                stream.width, stream.height = fr.width, fr.height
                stream.pix_fmt = "bgra" if name in ("h264_nvenc", "hevc_nvenc") else "yuv420p"
                stream.time_base = Fraction(1, 1000)
                stream.codec_context.time_base = Fraction(1, 1000)
                stream.codec_context.framerate = Fraction(fps, 1)
            pts = round((fr.time or 0.0) * 1000)
            if pts <= last:
                continue
            last = pts
            fr.pts, fr.time_base = pts, Fraction(1, 1000)
            if stream.pix_fmt != "bgra":
                fr = fr.reformat(format="yuv420p")
            for pk in stream.encode(fr):
                container.mux(pk)
            n += 1
            if n % (fps * 10) == 0:
                status["frames"] = n
                Path(status_path).write_text(json.dumps(status), encoding="utf-8")
    finally:
        if stream is not None:
            for pk in stream.encode():
                container.mux(pk)
        container.close()
        status["frames"] = n
        status["stopped"] = time.perf_counter()
        Path(status_path).write_text(json.dumps(status), encoding="utf-8")
