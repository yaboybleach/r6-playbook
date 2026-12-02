"""Recorder pieces that don't need a screen or sound card: placing audio packets by their
timestamps, one-minute pieces, the match tracker, finding a program's top process, and
cutting a match out of the pieces (with a synthetic video made on the CPU)."""
import json
import time
import threading

import numpy as np
import pytest

from r6playbook import recorder
from r6playbook.capture import procs
from r6playbook.capture.matchwatch import MatchTracker
from r6playbook.capture.procs import Proc

BLOCK, RATE = recorder.BLOCK, recorder.RATE


def frames(folder, name="a"):
    """A track's pieces joined."""
    return np.concatenate([np.frombuffer(f.read_bytes(), np.int16)
                           for f in sorted(folder.glob(f"{name}_*.pcm"))]).reshape(-1, 2)


def stamp(t0, seconds):
    return t0 + round(seconds * 10_000_000)


def test_a_late_packet_leaves_silence_before_it(tmp_path):
    t = recorder.Track(tmp_path, "a", t0=1000)
    tone = np.full(480 * 2, 1000, np.int16).tobytes()          # 10 ms
    t.write(tone, stamp(1000, 0.0))
    t.write(tone, stamp(1000, 1.0))                             # the program was quiet for a second
    t.close()
    a = frames(tmp_path)
    assert len(a) == RATE + 480
    assert a[480:RATE].max() == 0 and a[RATE:].min() == 1000


def test_small_jitter_is_not_corrected_and_overlap_is_dropped(tmp_path):
    t = recorder.Track(tmp_path, "a", t0=0)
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
    assert len(frames(tmp_path)) == RATE // 10


def test_audio_is_cut_into_pieces(tmp_path):
    t = recorder.Track(tmp_path, "game", t0=0, chunk_s=1)
    tone = np.full(RATE // 2 * 2, 7, np.int16).tobytes()       # 0.5 s
    for i in range(5):
        t.write(tone, stamp(0, i * 0.5))
    t.close()
    assert sorted(p.name for p in tmp_path.glob("game_*.pcm")) == ["game_00000.pcm", "game_00001.pcm", "game_00002.pcm"]
    assert len(frames(tmp_path, "game")) == RATE * 5 // 2
    across = recorder.read_track(tmp_path, "game", RATE - 10, 20, chunk_s=1)     # across a boundary
    assert (across == 7).all()
    past = recorder.read_track(tmp_path, "game", RATE * 3, 100, chunk_s=1)       # past the end: silence
    assert not past.any()
    again = recorder.Track(tmp_path, "game", t0=0, chunk_s=1)                    # picks up where it was
    assert again.written == RATE * 5 // 2


def test_tracker_starts_on_a_steady_hud_and_ends_after_a_long_gap():
    m = MatchTracker(end_gap=240)
    ev = []
    for t in range(0, 30):
        ev += m.update(t, t in (5, 20, 21, 22))                # one stray look at 5 s isn't a match
    assert ev == [("start", 20)]
    for t in range(30, 300):
        ev += m.update(t, t < 100 or 250 <= t < 260)          # 150 s between rounds: the same match
    assert len(ev) == 1 and m.in_match
    for t in range(300, 520):
        ev += m.update(t, False)
    assert ev[-1] == ("end", 20, 259)                          # 240 s after the last HUD
    assert m.update(600, False) == []
    for t in (700, 701, 702):
        m.update(t, True)
    assert m.close(710) == [("end", 700, 702)]                 # Siege closed mid-match
    assert m.close(711) == []


def test_root_process_is_the_top_of_its_tree():
    plist = [Proc(10, 1, "Discord.exe"), Proc(11, 10, "Discord.exe"), Proc(12, 10, "Discord.exe"),
             Proc(20, 1, "RainbowSix.exe"), Proc(30, 1, "explorer.exe")]
    assert procs.discord(plist).pid == 10
    assert procs.game(plist).pid == 20
    assert procs.find_root(["obs64.exe"], plist) is None


def _record_pieces(folder, seconds=7, segment_s=2):
    """Real video pieces from a synthetic source (CPU encoder), a session.json on the video's
    clock (offset 0), and a game track with a beep at 4.5 s."""
    pytest.importorskip("av")
    from r6playbook.capture import video
    folder.mkdir()
    video.run(str(folder), 0, 10, threading.Event(), str(folder / "video.json"), encoder="libx264",
              segment_s=segment_s, source=f"testsrc=size=160x120:rate=10:duration={seconds}")
    t0 = round(json.loads((folder / "video.json").read_text())["video_t0"] * 1e7)
    (folder / "session.json").write_text(json.dumps({"t0_100ns": t0, "started": "2026-11-27T21:00:00", "fps": 10,
                                                     "tracks": ["game", "mic", "discord"]}))
    game = recorder.Track(folder, "game", t0=t0)
    a = np.zeros((seconds * RATE, 2), np.int16)
    a[int(4.5 * RATE): int(4.6 * RATE)] = 8000
    game.write(a.tobytes(), t0)
    game.close()
    return folder


def test_video_is_written_in_pieces_with_their_times(tmp_path):
    pieces = recorder.video_pieces(_record_pieces(tmp_path / "session_x"))
    assert len(pieces) >= 3 and pieces[0]["start"] == 0.0
    assert all(p["end"] is not None for p in pieces)


def test_a_match_is_cut_from_the_pieces_with_its_sound_in_place(tmp_path):
    av = pytest.importorskip("av")
    folder = _record_pieces(tmp_path / "session_x")
    out = recorder.build(folder, tmp_path / "match.mp4", 2.5, 5.5, log=lambda *_: None)
    c = av.open(str(out))
    assert [s.metadata.get("title") or s.metadata.get("handler_name") for s in c.streams.audio] == \
        ["Mix", "Game (with in-game voice)", "Microphone", "Discord"]
    times = [f.time for f in c.decode(video=0)]
    dur = times[-1]
    assert times[0] == 0.0 and 0.5 < dur <= 3.0               # from a keyframe at/after 2.5 s to 5.5 s
    start = 5.5 - dur                                          # where the file starts, in session time (+-0.1)
    c = av.open(str(out))
    a = np.concatenate([f.to_ndarray().reshape(-1)[::2] for f in c.decode(audio=1)])
    loud = np.flatnonzero(np.abs(a) > 0.05)
    assert abs(loud[0] / RATE - (4.5 - start)) < 0.15          # the beep at 4.5 s lands where it should


def test_old_pieces_are_deleted_and_finish_takes_the_rest(tmp_path):
    pytest.importorskip("av")
    folder = _record_pieces(tmp_path / "session_x")
    before = len(recorder.video_pieces(folder))
    recorder.delete_pieces(folder, before=4.5)
    left = recorder.video_pieces(folder)
    assert 0 < len(left) < before and all(p["start"] >= 2.0 for p in left)
    out = recorder.finish(folder, log=lambda *_: None)
    assert out.name == "R6Playbook_11-27-2026_21-00-00.mp4" and out.exists()
    assert not folder.exists()                                 # pieces cleaned up


def test_video_keeps_recording_when_the_capture_is_lost(tmp_path):
    """Windows takes Desktop Duplication away (the game leaves fullscreen, a resolution change):
    the capture is opened again, at a new size, and the video carries on at its first size.
    An error used to end the process with a traceback (an error dialog in the installed app)."""
    av = pytest.importorskip("av")
    from r6playbook.capture import video
    sizes = iter(["160x120", "320x200"])
    graphs = []

    class Lost:
        """The first graph: a few frames, then the error ddagrab gives when access is lost."""
        def __init__(self, g):
            self.g, self.n = g, 0

        def pull(self):
            self.n += 1
            if self.n > 15:
                raise av.error.ExternalError(-542398533, "Generic error in an external library")
            return self.g.pull()

    def open_fn():
        g = video.open_graph(0, 10, f"testsrc=size={next(sizes)}:rate=10:duration=2")
        graphs.append(g)
        return Lost(g) if len(graphs) == 1 else g

    folder = tmp_path / "s"
    folder.mkdir()
    video.run(str(folder), 0, 10, threading.Event(), str(folder / "video.json"), encoder="libx264",
              segment_s=60, open_fn=open_fn)
    st = json.loads((folder / "video.json").read_text())
    assert len(graphs) == 2 and st["lost"] == 1 and "error" not in st and st["frames"] >= 30
    with av.open(str(folder / "video_00000.mkv")) as c:
        frames = list(c.decode(video=0))
    assert len(frames) == st["frames"] and {(f.width, f.height) for f in frames} == {(160, 120)}
    ts = [f.time for f in frames]
    assert ts == sorted(ts) and len(set(ts)) == len(ts)


def test_video_error_never_escapes(tmp_path):
    av = pytest.importorskip("av")
    from r6playbook.capture import video

    class Broken:
        def pull(self):
            raise RuntimeError("something unexpected")

    folder = tmp_path / "s"
    folder.mkdir()
    video.run(str(folder), 0, 10, threading.Event(), str(folder / "video.json"), encoder="libx264",
              open_fn=Broken)
    st = json.loads((folder / "video.json").read_text())
    assert st["error"] == "RuntimeError: something unexpected" and st["frames"] == 0


def test_a_failed_save_leaves_no_broken_mp4(tmp_path, monkeypatch):
    """A save that fails half way used to leave a broken .mp4 in the recordings folder, which
    the app then tried to scan ("could not open video")."""
    folder = _record_pieces(tmp_path / "session_x")
    out = tmp_path / "R6Playbook_x.mp4"
    real = recorder.read_track
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) > 3:              # reads are a second at a time: fail in the second second
            raise OSError("disk full")
        return real(*a, **k)
    monkeypatch.setattr(recorder, "read_track", flaky)
    with pytest.raises(OSError, match="disk full"):
        recorder.build(folder, out, log=lambda *_: None)
    monkeypatch.setattr(recorder, "read_track", real)
    assert not list(tmp_path.glob("R6Playbook_x.mp4*"))
    recorder.build(folder, out, 1.0, 3.0, log=lambda *_: None)
    assert out.is_file() and not list(tmp_path.glob("*.part"))


def test_scanning_a_damaged_file_says_so(tmp_path, capsys):
    from r6playbook import cli
    bad = tmp_path / "R6Playbook_bad.mp4"
    bad.write_bytes(b"\0" * 1000)
    with pytest.raises(SystemExit) as e:
        cli.main(["scan", str(bad), "--out", str(tmp_path / "scan" / "x")])
    assert e.value.code == 2 and "damaged or wasn't saved completely" in capsys.readouterr().out


def test_sound_encoded_while_recording_is_copied_into_the_match(tmp_path):
    """The encoder thread's AAC files make saving a copy: the beep lands where it does when the
    sound is encoded at saving time."""
    av = pytest.importorskip("av")
    folder = _record_pieces(tmp_path / "session_x")
    a = recorder.AudioAhead(folder, recorder.TRACKS, lambda: 0.0, log=lambda *_: None).start()
    a.stop(end_s=7.0)
    assert a.error is None and 6.9 < a.encoded_s() < 7.2
    assert abs(recorder.encoded_s(folder) - a.encoded_s()) < 0.03
    logs = []
    out = recorder.build(folder, tmp_path / "fast.mp4", 2.5, 5.5, log=logs.append)
    assert "encoded at saving" not in logs[-1]
    slow = recorder.build(folder, tmp_path / "slow.mp4", 2.5, 5.5, log=logs.append, audio_reach=0.0)
    assert "encoded at saving" in logs[-1]

    def beep(p):
        c = av.open(str(p))
        assert [s.metadata.get("title") or s.metadata.get("handler_name") for s in c.streams.audio] == \
            ["Mix", "Game (with in-game voice)", "Microphone", "Discord"]
        x = np.concatenate([f.to_ndarray().reshape(-1)[::2] for f in c.decode(audio=1)])
        return np.flatnonzero(np.abs(x) > 0.05)[0] / RATE
    assert abs(beep(out) - beep(slow)) < 0.025                   # within one AAC frame
    # the encoder can't reach t_to (a crash): saving encodes the rest instead
    assert recorder.build(folder, tmp_path / "late.mp4", 2.5, 5.5, log=logs.append, audio_reach=4.0).is_file()
    assert "encoded at saving" in logs[-1]
    recorder.delete_pieces(folder)
    assert not folder.exists()


def test_adts_header_is_valid_for_the_reader():
    h = recorder._adts_header(300)
    assert h[0] == 0xFF and (h[1] & 0xF6) == 0xF0
    assert ((h[3] & 3) << 11) | (h[4] << 3) | (h[5] >> 5) == 307


def test_a_match_started_from_its_replay_or_by_hand_ignores_the_hud_gap():
    from r6playbook.capture.matchwatch import MatchTracker
    tr = MatchTracker(end_gap=10)
    assert tr.begin(5.0, 300.0) == [("start", 5.0)] and tr.held == "replay"
    assert tr.update(400.0, False) == [] and tr.in_match           # no HUD for minutes: still the match
    assert tr.finish(410.0) == [("end", 5.0, 300.0)] and tr.held is None
    tr = MatchTracker(end_gap=10)                                  # the HUD started it; the replay moves it earlier
    for t in (100, 101, 102):
        tr.update(t, True)
    assert tr.begin(40.0, 103.0) == [] and tr.start == 40.0 and tr.held == "replay"
    assert tr.update(200.0, False) == []
    tr = MatchTracker(end_gap=10)                                  # HUD only: ends on the gap, as before
    for t in (100, 101, 102):
        tr.update(t, True)
    assert tr.update(120.0, False) == [("end", 100, 102)]


def test_replay_watch_reports_new_match_folders_once(tmp_path):
    import os
    from r6playbook.capture import matchwatch
    old = tmp_path / "Match-2026-12-01_19-00-00-1"
    old.mkdir()
    (old / "Match-x-R01.rec").write_bytes(b"x")
    rw = matchwatch.ReplayWatch(tmp_path, since_epoch=time.time() + 1)   # the old folder was there first
    assert rw.new_match() is None
    from datetime import datetime, timedelta
    when = datetime.now().replace(microsecond=0) - timedelta(minutes=4)
    d = tmp_path / f"Match-{when:%Y-%m-%d_%H-%M-%S}-39752"
    d.mkdir()
    r1 = d / "R01.rec"
    r1.write_bytes(b"x")
    assert rw.new_match() is None                                  # still being written
    past = time.time() - 5
    os.utime(r1, (past, past))
    name, start = rw.new_match()
    assert name == d.name and abs(start - when.timestamp()) < 1 and rw.new_match() is None
    assert abs(rw.last_round(d.name) - past) < 1
    assert matchwatch.ReplayWatch.folder_time("Match-bad") is None


class _FakeRW:
    def __init__(self):
        self.new, self.decided, self.last = None, False, None

    def new_match(self):
        n, self.new = self.new, None
        return n

    def decided_since(self, since):
        return self.decided

    def last_round(self, name):
        return self.last


def _session(tmp_path):
    from datetime import datetime, timedelta
    s = recorder.Session.__new__(recorder.Session)
    from r6playbook.capture import matchwatch
    s.started = datetime.now() - timedelta(minutes=20)
    s.tracker = matchwatch.MatchTracker()
    s._replay_match, s.mode, s.log = None, "match", lambda *_: None
    import queue as q
    s._marks = q.Queue()
    return s


def test_replay_folders_start_and_end_matches(tmp_path):
    from r6playbook.capture import matchwatch
    s, rw = _session(tmp_path), _FakeRW()
    now = s._sess(time.time())
    rw.new = ("Match-a", s.started.timestamp() + 300)              # began 5 min into the session
    ev = s._replay_events(rw, now)
    assert ev == [("start", 300 - matchwatch.START_MARGIN_S)] and s.tracker.held == "replay"
    rw.decided = True                                              # its last round says it's over
    ev = s._replay_events(rw, now + 60)
    assert ev[0][0] == "end" and ev[0][4] == now + 60 + matchwatch.END_POST and not s.tracker.in_match
    rw.decided = False                                             # the next match: no score rule (custom)
    rw.new = ("Match-b", s.started.timestamp() + 900)
    s._replay_events(rw, now + 100)
    rw.new = ("Match-c", s.started.timestamp() + 1100)             # ...and another folder appears: b is over
    rw.last = s.started.timestamp() + 1350                         # its last round, after its folder was found
    ev = s._replay_events(rw, now + 200)
    assert ev[0][0] == "end" and abs(ev[0][4] - (1350 + matchwatch.END_POST)) < 1e-6 and ev[1][0] == "start"
    rw.last = time.time() - matchwatch.IDLE_END_S - 5             # c: no new round for 10 min
    ev = s._replay_events(rw, now + 900)
    assert ev and ev[0][0] == "end" and not s.tracker.in_match


def test_marks_start_and_end_a_match(tmp_path):
    s = _session(tmp_path)
    assert s.mark("start") and not s.mark("nope")
    ev = s._mark(s._marks.get_nowait(), 500.0)
    assert ev == [("start", 495.0)] and s.tracker.held == "manual"
    assert s.tracker.update(900.0, False) == []                    # no HUD: still the match
    ev = s._mark("end", 1000.0)
    assert ev[0][:2] == ("end", 495.0) and ev[0][4] == 1005.0 and not s.tracker.in_match
    assert s._mark("end", 1100.0) == []
