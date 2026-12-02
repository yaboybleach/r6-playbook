"""Screen video for the recorder: Windows Desktop Duplication (ffmpeg's ddagrab) into the
graphics card's hardware encoder (NVENC), in its own process so it never waits on the audio.

Desktop Duplication copies what Windows shows on the monitor, from outside the game, like
OBS's "display capture". It doesn't hook or inject into the game.

Frames keep their real timestamps (a frame Windows didn't deliver leaves a gap instead of
speeding the video up), so the audio stays in sync. The video is written in short pieces
(video_00000.mkv, ...; ffmpeg's segment muxer cuts at a keyframe, every 2 s; 10 s pieces) listed with their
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


SEGMENT_S = 10                      # short pieces: a match's last one closes within 10 s of its end


REOPEN_TRIES = 60          # capture lost (the game left fullscreen, a resolution change, UAC): try again for ~1 min


def open_graph(output_idx: int, fps: int, source: str | None = None):
    """The capture graph: ddagrab -> bgra frames (or a synthetic source in tests)."""
    import av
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
    return g


def run(out_dir: str, output_idx: int, fps: int, stop, status_path: str, quality: int = 23,
        encoder: str | None = None, segment_s: int = SEGMENT_S, source: str | None = None,
        open_fn=None) -> None:
    """Record until `stop` (a multiprocessing.Event) is set. Writes the first frame's time
    (perf_counter seconds, the clock the audio packets use) to status_path as soon as it has it.

    When Windows takes the capture away (DXGI access lost: a game leaving exclusive fullscreen,
    a resolution change, the UAC screen), the graph is opened again and recording carries on:
    the gap stays a gap (timestamps from the same clock), and frames of a new size are scaled to
    the video's size. An error never escapes: what was recorded is closed properly."""
    import av
    import av.logging
    av.logging.set_level(None)          # ffmpeg's log callback can deadlock a capture thread
    open_fn = open_fn or (lambda: open_graph(output_idx, fps, source))
    g = open_fn()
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
    offset = 0.0                        # this graph's clock -> the video's (a reopened graph starts again at 0)
    fresh = False                       # the next frame is a reopened graph's first
    last = -1
    n = 0

    def save_status():
        Path(status_path).write_text(json.dumps(status), encoding="utf-8")

    try:
        while not stop.is_set():
            try:
                fr = g.pull()
            except (EOFError, av.error.EOFError):
                break                   # a test source ran out
            except av.error.BlockingIOError:
                time.sleep(0.005)       # no frame yet
                continue
            except av.error.FFmpegError as e:
                if stop.is_set():
                    break
                status["lost"] = status.get("lost", 0) + 1
                status["last_error"] = f"{type(e).__name__}: {e}"
                save_status()
                g = None
                for _ in range(REOPEN_TRIES):
                    if stop.is_set():
                        break
                    try:
                        g = open_fn()
                        break
                    except av.error.FFmpegError:
                        time.sleep(1.0)
                if g is None:
                    status["gave_up"] = True
                    break
                fresh = True
                continue
            now = time.perf_counter()
            if t0 is None:
                t0 = now - (fr.time or 0.0)
                status["video_t0"] = t0
                save_status()
                stream = container.add_stream(name, options=opts)
                stream.width, stream.height = fr.width, fr.height
                stream.pix_fmt = "bgra" if name in ("h264_nvenc", "hevc_nvenc") else "yuv420p"
                stream.time_base = Fraction(1, 1000)
                stream.codec_context.time_base = Fraction(1, 1000)
                stream.codec_context.framerate = Fraction(fps, 1)
            elif fresh:
                offset = max(now - t0, (last + 1000 / fps) / 1000) - (fr.time or 0.0)   # after the last frame
            fresh = False
            pts = round(((fr.time or 0.0) + offset) * 1000)
            if pts <= last:
                continue
            last = pts
            if (fr.width, fr.height) != (stream.width, stream.height):
                fr = fr.reformat(width=stream.width, height=stream.height)
            fr.pts, fr.time_base = pts, Fraction(1, 1000)
            if stream.pix_fmt != "bgra":
                fr = fr.reformat(format="yuv420p")
                fr.pts, fr.time_base = pts, Fraction(1, 1000)
            for pk in stream.encode(fr):
                container.mux(pk)
            n += 1
            if n % (fps * 10) == 0:
                status["frames"] = n
                save_status()
    except Exception as e:              # noqa: BLE001 - never an error dialog: keep what was recorded
        status["error"] = f"{type(e).__name__}: {e}"
    finally:
        try:
            if stream is not None:
                for pk in stream.encode():
                    container.mux(pk)
        finally:
            container.close()
            status["frames"] = n
            status["stopped"] = time.perf_counter()
            save_status()
