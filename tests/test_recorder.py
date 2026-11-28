"""Recorder pieces that don't need a screen or sound card: placing audio packets by their
timestamps, finding a program's top process, the session folder -> MP4 step."""
import json

import numpy as np
import pytest

from r6hud import recorder
from r6hud.capture import procs
from r6hud.capture.procs import Proc

BLOCK, RATE = recorder.BLOCK, recorder.RATE


def frames(path):
    return np.frombuffer(path.read_bytes(), np.int16).reshape(-1, 2)


def stamp(t0, seconds):
    return t0 + round(seconds * 10_000_000)


def test_a_late_packet_leaves_silence_before_it(tmp_path):
    t = recorder.Track(tmp_path / "a.pcm", t0=1000)
    tone = np.full(480 * 2, 1000, np.int16).tobytes()          # 10 ms
    t.write(tone, stamp(1000, 0.0))
    t.write(tone, stamp(1000, 1.0))                             # the program was quiet for a second
    t.close()
    a = frames(tmp_path / "a.pcm")
    assert len(a) == RATE + 480
    assert a[480:RATE].max() == 0 and a[RATE:].min() == 1000


def test_small_jitter_is_not_corrected_and_overlap_is_dropped(tmp_path):
    t = recorder.Track(tmp_path / "a.pcm", t0=0)
    pkt = np.ones(480 * 2, np.int16).tobytes()
    t.write(pkt, stamp(0, 0.0))
    t.write(pkt, stamp(0, 0.012))                               # 2 ms late: just appended
    assert t.written == 960
    t.write(pkt, stamp(0, -0.5))                                # far in the past: dropped
    assert t.written == 960
    t.write(pkt, None)                                          # no timestamp: appended
    assert t.written == 1440
    t.pad_to(stamp(0, 0.1))
    t.close()
    assert len(frames(tmp_path / "a.pcm")) == RATE // 10


def test_root_process_is_the_top_of_its_tree():
    plist = [Proc(10, 1, "Discord.exe"), Proc(11, 10, "Discord.exe"), Proc(12, 10, "Discord.exe"),
             Proc(20, 1, "RainbowSix.exe"), Proc(30, 1, "explorer.exe")]
    assert procs.discord(plist).pid == 10
    assert procs.game(plist).pid == 20
    assert procs.find_root(["obs64.exe"], plist) is None


def _session(folder, seconds=2.0, video_late=0.5):
    """A fake session folder: a short video and three tracks, the game one with a beep at 1 s
    after the recorder started."""
    av = pytest.importorskip("av")
    from fractions import Fraction
    folder.mkdir()
    t0 = 10_000_000_000
    c = av.open(str(folder / "video.mkv"), "w", format="matroska")
    s = c.add_stream("libx264" if "libx264" in av.codecs_available else "mpeg4")
    s.width, s.height, s.pix_fmt = 64, 48, "yuv420p"
    s.time_base = Fraction(1, 1000)
    s.codec_context.time_base = Fraction(1, 1000)
    s.codec_context.framerate = Fraction(10, 1)
    for i in range(int(seconds * 10)):
        fr = av.VideoFrame.from_ndarray(np.zeros((48, 64, 3), np.uint8), format="rgb24").reformat(format="yuv420p")
        fr.pts, fr.time_base = i * 100, Fraction(1, 1000)
        for p in s.encode(fr):
            c.mux(p)
    for p in s.encode():
        c.mux(p)
    c.close()
    n = int((seconds + video_late) * RATE)
    game = np.zeros((n, 2), np.int16)
    game[RATE: RATE + RATE // 10] = 8000                         # beep at 1.0 s after t0
    (folder / "game.pcm").write_bytes(game.tobytes())
    (folder / "mic.pcm").write_bytes(np.zeros((n, 2), np.int16).tobytes())
    (folder / "discord.pcm").write_bytes(np.zeros((n // 2, 2), np.int16).tobytes())   # shorter: padded
    (folder / "session.json").write_text(json.dumps({"t0_100ns": t0, "started": "2026-11-27T20:00:00", "fps": 10,
                                                     "tracks": ["game", "mic", "discord"]}))
    (folder / "video.json").write_text(json.dumps({"video_t0": (t0 / 1e7) + video_late}))
    return folder


def test_finish_lines_audio_up_with_the_first_frame(tmp_path):
    av = pytest.importorskip("av")
    out = recorder.finish(_session(tmp_path / "session_x"), log=lambda *_: None)
    assert out.name == "r6hud_11-27-2026_20-00-00.mp4"
    assert not (tmp_path / "session_x").exists()                # raw files cleaned up
    c = av.open(str(out))
    titles = [s.metadata.get("title") or s.metadata.get("handler_name") for s in c.streams.audio]
    assert titles == ["Mix", "Game (with in-game voice)", "Microphone", "Discord"]
    a = np.concatenate([f.to_ndarray().reshape(-1)[::2] for f in c.decode(audio=1)])
    loud = np.flatnonzero(np.abs(a) > 0.05)
    # the beep was 1.0 s after the recorder started and the video began 0.5 s in: 0.5 s into the file
    assert abs(loud[0] / RATE - 0.5) < 0.05
