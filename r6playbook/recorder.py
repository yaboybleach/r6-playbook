"""The recorder: screen video plus separate audio tracks, one MP4 per match.

    r6playbook record                 # waits for Siege; one file per match in replays/
    r6playbook record --mode session  # one file for the whole time Siege is open
    r6playbook record --now           # start now (testing); Ctrl+C stops

Everything is captured from outside the game:
- **Video:** Windows Desktop Duplication of the monitor the game is on, encoded by the
  graphics card (r6playbook.capture.video, its own process).
- **Audio:** Windows' own audio system (r6playbook.capture.wasapi): the game's sound (with in-game
  voice and the announcer) and Discord's, each through process loopback, which takes what a
  program plays from the audio engine without opening the program; and your microphone.

Each MP4 has these audio tracks, in the order the readers expect (r6playbook.audio):
1 mix (everything), 2 game, 3 mic, 4 Discord.

While Siege is open everything is recorded in one-minute pieces in a session folder
(video_00000.mkv..., game_00000.pcm..., session.json). In match mode a watcher looks at the
HUD about once a second (r6playbook.capture.matchwatch); when a match ends, the pieces from PRE s
before it to POST s after it become one MP4, and pieces outside any match (menus, queue) are
deleted. Each audio packet is placed by the time Windows stamped on it, so a program that goes
quiet, closes or starts late leaves silence, not a shift. If the recorder is stopped hard, the
folder stays and `r6playbook record --finish <folder>` builds one MP4 from what's there.
"""
from __future__ import annotations

import csv
import json
import os
import multiprocessing as mp
import queue
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from .capture import displays, matchwatch, procs, video, wasapi

RATE, BLOCK = wasapi.RATE, wasapi.BLOCK
TRACKS = ("game", "mic", "discord")             # raw files; the mix is made when building
TITLES = {"mix": "Mix", "game": "Game (with in-game voice)", "mic": "Microphone", "discord": "Discord"}
DRIFT = RATE // 25                              # 40 ms: re-place a packet only beyond this
CHECK_S = 2.0                                   # how often programs are looked for
GONE_S = 15.0                                   # the game must be gone this long to stop
CHUNK_S = 60                                    # audio piece length (s)
WATCH_S = 1.0                                   # how often the match watcher looks
KEEP_IDLE_S = matchwatch.PRE + 60               # outside a match, older pieces are deleted
MODES = ("match", "session")


# --- audio pieces ------------------------------------------------------------------------------

class Track:
    """One audio track as one-minute raw pieces (<name>_00000.pcm, ...), filled by packet
    timestamps (100 ns QPC) relative to t0: sample i of the session is in piece i // chunk."""

    def __init__(self, folder: Path, name: str, t0: int, chunk_s: int = CHUNK_S):
        self.folder, self.name, self.t0 = Path(folder), name, t0
        self.chunk = chunk_s * RATE
        have = sorted(self.folder.glob(f"{name}_*.pcm"))
        self.written = (int(have[-1].stem.rsplit("_", 1)[1]) * self.chunk + have[-1].stat().st_size // BLOCK) if have else 0
        self.fh, self.k = None, None
        self.lock = threading.Lock()
        self.packets = 0

    def write(self, buf: bytes, stamp: int | None, silent: bool = False) -> None:
        with self.lock:
            frames = len(buf) // BLOCK
            if stamp is not None:
                target = (stamp - self.t0) * RATE // 10_000_000
                if target - self.written > DRIFT:          # a gap: silence up to this packet
                    self._zeros(target - self.written)
                elif self.written - target > DRIFT:        # overlaps what's written: drop the start
                    cut = self.written - target
                    if cut >= frames:
                        return
                    buf, frames = buf[cut * BLOCK:], frames - cut
            self._out(buf)
            self.packets += 1

    def pad_to(self, stamp: int) -> None:
        with self.lock:
            target = (stamp - self.t0) * RATE // 10_000_000
            if target > self.written:
                self._zeros(target - self.written)

    def _zeros(self, n: int) -> None:
        while n > 0:
            k = min(n, RATE)
            self._out(bytes(k * BLOCK))
            n -= k

    def _out(self, data: bytes) -> None:
        """Append, starting a new piece at every chunk boundary."""
        while data:
            k = self.written // self.chunk
            if k != self.k:
                if self.fh is not None:
                    self.fh.close()
                self.fh, self.k = open(self.folder / f"{self.name}_{k:05d}.pcm", "ab"), k
            room = (self.chunk - self.written % self.chunk) * BLOCK
            part, data = data[:room], data[room:]
            self.fh.write(part)
            self.written += len(part) // BLOCK

    def close(self):
        with self.lock:
            if self.fh is not None:
                self.fh.close()
                self.fh = None


def read_track(folder: Path, name: str, start: int, n: int, chunk_s: int = CHUNK_S) -> np.ndarray:
    """n samples (int16, interleaved stereo) of a track from sample `start`, silence where a
    piece is missing or short."""
    chunk = chunk_s * RATE
    out = np.zeros(n * 2, np.int16)
    i = 0
    while i < n:
        s = start + i
        k, pos = divmod(s, chunk)
        take = min(n - i, chunk - pos)
        f = Path(folder) / f"{name}_{k:05d}.pcm"
        if s >= 0 and f.exists():
            with open(f, "rb") as fh:
                fh.seek(pos * BLOCK)
                a = np.frombuffer(fh.read(take * BLOCK), np.int16)
            out[i * 2: i * 2 + len(a)] = a
        elif s < 0:
            take = min(take, -s)
        i += take
    return out


# --- video pieces ------------------------------------------------------------------------------

def video_pieces(folder: Path) -> list[dict]:
    """[{file, start, end}] in video seconds (end None for the piece still being written or one
    a crash left out of the list), in order."""
    folder = Path(folder)
    listed = {}
    f = folder / "video_segments.csv"
    if f.exists():
        for row in csv.reader(open(f, encoding="utf-8")):
            if len(row) >= 3:
                listed[row[0]] = (float(row[1]), float(row[2]))
    out = []
    for p in sorted(folder.glob("video_*.mkv")):
        s, e = listed.get(p.name, (None, None))
        out.append({"file": p, "start": s, "end": e})
    return out


def _session_info(folder: Path) -> tuple[dict, dict, float]:
    """session.json, video.json and the video clock's offset from the session start (s)."""
    sess = json.loads((Path(folder) / "session.json").read_text(encoding="utf-8"))
    vf = Path(folder) / "video.json"
    vinfo = json.loads(vf.read_text(encoding="utf-8")) if vf.exists() else {}
    off = (vinfo["video_t0"] - sess["t0_100ns"] / 1e7) if vinfo.get("video_t0") else None
    return sess, vinfo, off


def build(folder: Path, out: Path, t_from: float | None = None, t_to: float | None = None, log=print) -> Path:
    """One MP4 from a session folder's pieces, from session second t_from to t_to (None: all).
    The file starts at the first keyframe at or after t_from; the audio is cut to match."""
    import av
    folder = Path(folder)
    sess, vinfo, off = _session_info(folder)
    if off is None:
        raise RuntimeError(f"{folder}: the video never started")
    pieces = video_pieces(folder)
    if t_from is not None or t_to is not None:
        lo, hi = (t_from if t_from is not None else -1e18), (t_to if t_to is not None else 1e18)
        pieces = [p for p in pieces if (p["end"] is None or p["end"] + off >= lo) and (p["start"] is None or p["start"] + off <= hi)]
    else:
        lo, hi = -1e18, 1e18
    if not pieces:
        raise RuntimeError(f"{folder}: no video between {t_from} and {t_to} s")
    out = Path(out)
    part = out.with_name(out.name + ".part")     # renamed when it's whole: a failed save never leaves a broken .mp4 to scan
    dst = av.open(str(part), "w", format="mp4")
    ok = False
    vout = None
    names = ["mix"] + list(sess["tracks"])
    aouts = {}
    first = None                                 # first packet's pts (video ms)
    first_sample = 0
    done = 0
    last = 0.0
    chunk = 1024

    def audio_until(t_s: float):
        nonlocal done
        while done < t_s * RATE:
            parts = {n: read_track(folder, n, first_sample + done, chunk) for n in sess["tracks"]}
            parts["mix"] = np.clip(sum(p.astype(np.int32) for p in parts.values()), -32768, 32767).astype(np.int16)
            for n in names:
                fr = av.AudioFrame.from_ndarray(parts[n].reshape(1, -1), format="s16", layout="stereo")
                fr.sample_rate, fr.pts = RATE, done
                for pk in aouts[n].encode(fr):
                    dst.mux(pk)
            done += chunk

    try:
        for piece in pieces:
            try:
                src = av.open(str(piece["file"]))
            except av.error.FFmpegError:
                continue                         # an empty or broken last piece
            vin = src.streams.video[0]
            if vout is None:
                vout = dst.add_stream_from_template(vin)
                for n in names:
                    s = dst.add_stream("aac", rate=RATE, layout="stereo")
                    s.bit_rate = 160_000
                    s.metadata["title"] = s.metadata["handler_name"] = TITLES.get(n, n)
                    aouts[n] = s
            tb = vin.time_base
            try:
                for pk in src.demux(vin):
                    if pk.dts is None or pk.pts is None:
                        continue
                    t_sess = float(pk.pts * tb) + off
                    if first is None:
                        if t_sess < lo or not pk.is_keyframe:
                            continue
                        first = pk.pts
                        first_sample = max(0, round(t_sess * RATE))
                    if t_sess > hi:
                        break
                    rel = float((pk.pts - first) * tb)
                    pk.pts -= first
                    pk.dts -= first
                    audio_until(rel + 0.2)
                    last = max(last, rel)
                    pk.stream = vout
                    dst.mux(pk)
            except av.error.FFmpegError:
                pass                             # a piece cut short by a crash: keep what was read
            finally:
                src.close()
            if first is not None and piece["end"] is not None and piece["end"] + off > hi:
                break
        if first is None:
            raise RuntimeError(f"{folder}: no keyframe between {t_from} and {t_to} s")
        audio_until(last + 1.0 / max(1, sess.get("fps", 60)))
        for s in aouts.values():
            for pk in s.encode():
                dst.mux(pk)
        ok = True
    finally:
        dst.close()
        if ok:
            os.replace(part, out)
        else:
            part.unlink(missing_ok=True)
    log(f"saved {out} ({out.stat().st_size / 1e9:.2f} GB, {last / 60:.1f} min, tracks: "
        + ", ".join(TITLES[n] for n in names) + ")")
    return out


def delete_pieces(folder: Path, before: float | None = None) -> int:
    """Delete pieces that end before session second `before` (None: all, and the folder)."""
    folder = Path(folder)
    n = 0
    if before is None:
        for f in list(folder.glob("video_*.mkv")) + list(folder.glob("*.pcm")):
            f.unlink(missing_ok=True)
            n += 1
        for f in ("session.json", "video.json", "video_segments.csv"):
            (folder / f).unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            pass
        return n
    sess, _, off = _session_info(folder)
    if off is not None:
        for p in video_pieces(folder):
            if p["end"] is not None and p["end"] + off < before:
                p["file"].unlink(missing_ok=True)
                n += 1
    last_whole = int(before // CHUNK_S)          # audio pieces k cover [60k, 60k + 60)
    for name in sess["tracks"]:
        for f in folder.glob(f"{name}_*.pcm"):
            if int(f.stem.rsplit("_", 1)[1]) < last_whole:
                f.unlink(missing_ok=True)
                n += 1
    return n


def finish(folder: Path, out: Path | None = None, keep: bool = False, log=print) -> Path:
    """Everything in a session folder -> one MP4 next to it (recovery after a hard stop)."""
    folder = Path(folder)
    sess = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    started = datetime.fromisoformat(sess["started"])
    out = out or folder.parent / f"R6Playbook_{started:%m-%d-%Y_%H-%M-%S}.mp4"
    build(folder, out, log=log)
    if not keep:
        delete_pieces(folder)
    return out


def unfinished(root: Path) -> list[Path]:
    """Session folders left by a recorder that was stopped hard."""
    return sorted(p.parent for p in Path(root).glob("session_*/session.json"))


# --- one recording session ---------------------------------------------------------------------

class Session:
    """Siege open: start(), supervise() every few seconds, stop(). In match mode, saved(path)
    is called with each match's MP4 as soon as it's built."""

    def __init__(self, folder: Path, game_pid: int | None = None, monitor: int | None = None,
                 mic: str | None = None, fps: int = 60, quality: int = 23, log=print,
                 mode: str = "match", saved=None, on_match=None, probe_factory=None,
                 replay_folder: Path | str | None = None):
        self.folder, self.mic, self.fps, self.quality, self.log = folder, mic, fps, quality, log
        self.replay_folder = replay_folder
        self.mode = mode if mode in MODES else "match"
        folder.mkdir(parents=True, exist_ok=True)
        self.t0 = wasapi.qpc_now_100ns()
        centre = displays.window_centre(game_pid) if game_pid else None
        self.output = displays.output_for(monitor, centre)
        self.tracks = {k: Track(folder, k, self.t0) for k in TRACKS}
        self.captures: dict[str, wasapi._Capture | None] = {k: None for k in TRACKS}
        self.targets: dict[str, int | None] = {"game": None, "discord": None}
        self.notes: list[str] = []
        self.saved_files: list[Path] = []
        self._saved_cb, self._on_match = saved, on_match
        self._probe_factory = probe_factory
        self._mic_retry = 0.0
        self._stop_video = mp.Event()
        self._video = None
        self._stop_watch = threading.Event()
        self._watch = None
        self._cuts: queue.Queue = queue.Queue()
        self._cutter = None
        self._building = threading.Event()      # a match is being built: leave the pieces alone
        self._video_done = threading.Event()
        self.tracker = matchwatch.MatchTracker()
        self.watching = False
        self.started = datetime.now()

    def now_s(self) -> float:
        """Seconds since the session started (the clock the pieces use)."""
        return (wasapi.qpc_now_100ns() - self.t0) / 1e7

    # --- start / stop --------------------------------------------------------------------
    def start(self):
        self._write_session()
        self._video = mp.Process(target=video.run, daemon=True, name="r6playbook-video",
                                 args=(str(self.folder), self.output.index, self.fps,
                                       self._stop_video, str(self.folder / "video.json"), self.quality))
        self._video.start()
        self.log(f"recording monitor {self.output.name} ({self.output.right - self.output.left}x"
                 f"{self.output.bottom - self.output.top}) -> {self.folder}"
                 + (" (one file per match)" if self.mode == "match" else " (one file for the session)"))
        self.supervise()
        if self.mode == "match":
            self._cutter = threading.Thread(target=self._cut_loop, name="r6playbook-cutter", daemon=True)
            self._cutter.start()
            self._watch = threading.Thread(target=self._watch_loop, name="r6playbook-matchwatch", daemon=True)
            self._watch.start()
        return self

    def stop(self) -> list[Path]:
        """Stop capturing and build what's left: the match in progress (match mode) or the whole
        session. Returns every MP4 this session saved."""
        self._stop_watch.set()
        if self._watch is not None:
            self._watch.join(10)
        for k, c in self.captures.items():
            if c is not None:
                c.stop()
        end = wasapi.qpc_now_100ns()
        for t in self.tracks.values():
            t.pad_to(end)
            t.close()
        self._stop_video.set()
        if self._video is not None:
            self._video.join(15)
            if self._video.is_alive():           # stuck (no frame yet, or the capture won't let go)
                self._video.kill()
                self._video.join(5)
        self._video_done.set()
        _, vinfo, _ = _session_info(self.folder) if (self.folder / "session.json").exists() else ({}, {}, None)
        if not vinfo.get("video_t0"):
            self.notes.append("video: no frame arrived (the monitor never changed)")
        self._write_session(stopped=datetime.now().isoformat(timespec="seconds"))
        end_s = (end - self.t0) / 1e7
        if self.mode == "match" and self.watching:
            for ev in self.tracker.close(end_s):
                self._cuts.put((ev[1], ev[2], True))
            self._cuts.put(None)
            if self._cutter is not None:
                self._cutter.join()
            if vinfo.get("video_t0") and not getattr(self, "_keep_pieces", False):
                delete_pieces(self.folder)       # everything worth keeping is built
        elif vinfo.get("video_t0"):
            self._save(finish(self.folder, log=self.log))
        return self.saved_files

    # --- match mode ------------------------------------------------------------------------
    def _watch_loop(self):
        try:
            if self._probe_factory is not None:
                probe = self._probe_factory(self.output)
            else:
                o = self.output
                probe = matchwatch.HudProbe((o.left, o.top, o.right, o.bottom))
        except Exception as e:      # noqa: BLE001
            self.notes.append(f"match watcher: {e}")
            self.log(f"match watcher can't start ({e}): this session is saved as one file")
            self.mode = "session"
            return
        self.watching = True
        rw = self._replay_watch()
        next_clean = time.monotonic() + 60
        next_rec = 0.0
        while not self._stop_watch.wait(WATCH_S):
            t = self.now_s()
            try:
                hud = probe.hud()
            except Exception as e:  # noqa: BLE001
                self.log(f"match watcher: {e}")
                continue
            events = self.tracker.update(t, hud)
            if rw is not None and self.tracker.in_match and time.monotonic() >= next_rec:
                next_rec = time.monotonic() + matchwatch.REC_POLL_S
                since = (self.started + timedelta(seconds=self.tracker.start)).timestamp()
                if rw.decided_since(since):
                    self.log("the replay says the match is over: saving it")
                    for ev in self.tracker.finish(t):
                        self._cuts.put((ev[1], ev[2], False, t + matchwatch.END_POST))
                        if self._on_match:
                            self._on_match(False, None)
                    continue
            for ev in events:
                if ev[0] == "start":
                    when = self.started + timedelta(seconds=ev[1])
                    self.log(f"match started ({when:%H:%M:%S})")
                    if self._on_match:
                        self._on_match(True, when)
                else:
                    self.log("match over: saving it")
                    self._cuts.put((ev[1], ev[2], False))
                    if self._on_match:
                        self._on_match(False, None)
            if (not self.tracker.in_match and time.monotonic() >= next_clean and self._cuts.empty()
                    and not self._building.is_set() and not getattr(self, "_keep_pieces", False)):
                next_clean = time.monotonic() + 60
                try:
                    delete_pieces(self.folder, before=t - KEEP_IDLE_S)
                except Exception as e:  # noqa: BLE001
                    self.log(f"cleaning up pieces: {e}")

    def _cut_loop(self):
        while True:
            job = self._cuts.get()
            if job is None:
                return
            self._building.set()
            start, last, stopping = job[:3]
            t_from = max(0.0, start - matchwatch.PRE)
            t_to = job[3] if len(job) > 3 else last + matchwatch.POST
            # wait until the video piece holding t_to is closed (or the video has stopped)
            while not self._video_done.is_set() and not self._covered(t_to):
                time.sleep(2)
            when = self.started + timedelta(seconds=start)
            out = self.folder.parent / f"R6Playbook_{when:%m-%d-%Y_%H-%M-%S}.mp4"
            try:
                self._save(build(self.folder, out, t_from, t_to, log=self.log))
                if not stopping:
                    delete_pieces(self.folder, before=t_to)
            except Exception as e:  # noqa: BLE001
                self.notes.append(f"saving the match from {when:%H:%M}: {e}")
                self.log(f"couldn't save the match from {when:%H:%M}: {e} (the pieces are kept)")
                self._keep_pieces = True
            finally:
                self._building.clear()

    def _replay_watch(self):
        """Siege's replay folder, to know a match is over as soon as it is (None: not found)."""
        try:
            from . import replays
            folder = Path(self.replay_folder) if self.replay_folder else replays.find_folder()
        except Exception:           # noqa: BLE001
            folder = None
        if folder is None or not Path(folder).is_dir():
            self.log("no replay folder: a match is saved 4 min after its last round")
            return None
        return matchwatch.ReplayWatch(folder)

    def _covered(self, t_to: float) -> bool:
        try:
            _, _, off = _session_info(self.folder)
        except (OSError, ValueError, KeyError):
            return False
        return off is not None and any(p["end"] is not None and p["end"] + off >= t_to for p in video_pieces(self.folder))

    def _save(self, path: Path):
        self.saved_files.append(path)
        if self._saved_cb:
            self._saved_cb(path)

    # --- keep the audio sources attached ---------------------------------------------------
    def supervise(self):
        plist = procs.processes()
        for key, find in (("game", procs.game), ("discord", procs.discord)):
            p = find(plist)
            pid = p.pid if p else None
            cap = self.captures[key]
            if pid == self.targets[key] and (cap is None or cap.alive):
                continue
            if cap is not None:
                cap.stop()
                self.captures[key] = None
            self.targets[key] = pid
            if pid is None:
                continue
            try:
                self.captures[key] = wasapi.ProcessCapture(pid, self.tracks[key].write,
                                                           self._lost(key)).start()
                self.log(f"{key}: capturing {p.name} (pid {pid})")
            except Exception as e:      # noqa: BLE001
                self.notes.append(f"{key}: {e}")
                self.log(f"{key}: can't capture {p.name}: {e}")
        cap = self.captures["mic"]
        if (cap is None or not cap.alive) and time.monotonic() >= self._mic_retry:
            try:
                self.captures["mic"] = wasapi.DeviceCapture(self.mic, self.tracks["mic"].write, self._lost("mic")).start()
                self.log(f"mic: {self.captures['mic'].label}")
            except Exception as e:      # noqa: BLE001
                self._mic_retry = time.monotonic() + 10
                self.notes.append(f"mic: {e}")
                self.log(f"mic: {e}")

    def _lost(self, key):
        def on_error(e):
            self.log(f"{key}: stream ended ({e}); will reattach")
            if key in self.targets:
                self.targets[key] = None
        return on_error

    def _write_session(self, **extra):
        data = {"t0_100ns": self.t0, "started": self.started.isoformat(timespec="seconds"),
                "monitor": self.output.name, "output_idx": self.output.index, "fps": self.fps, "mode": self.mode,
                "rate": RATE, "channels": wasapi.CHANNELS, "chunk_s": CHUNK_S, "tracks": list(TRACKS),
                "notes": self.notes, **extra}
        (self.folder / "session.json").write_text(json.dumps(data, indent=1), encoding="utf-8")


# --- the loop: wait for Siege, record while it's open --------------------------------------------

def record(root: Path, now: bool = False, once: bool = False, monitor: int | None = None,
           mic: str | None = None, fps: int = 60, quality: int = 23, keep: bool = False,
           after=None, log=print, duration: float | None = None, stop=None, on_state=None,
           mode: str = "match", replay_folder: Path | str | None = None) -> list[Path]:
    """Wait for the game, record while it runs. mode 'match': one MP4 per match, saved as each
    match ends; 'session': one MP4 when the game closes. now: start at once and record until
    Ctrl+C. after(path): called with each MP4 (e.g. scan it). duration: stop after this many
    seconds (tests). stop: a threading.Event that ends it like Ctrl+C (the app).
    on_state(state, info): 'waiting', 'recording' (folder, started, monitor, mode), 'match'
    (in_match, since), 'finishing', 'saved' (path), 'stopped'."""
    def state(name, **info):
        if on_state:
            on_state(name, info)

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    saved = []

    def on_saved(path):
        saved.append(path)
        state("saved", path=str(path))
        if after:
            after(path)

    def on_match(in_match, since):
        state("match", in_match=in_match, since=since.isoformat(timespec="seconds") if since else None)

    for left in unfinished(root):
        log(f"finishing a recording left from before: {left}")
        try:
            on_saved(finish(left, keep=keep, log=log))
        except Exception as e:      # noqa: BLE001
            log(f"  couldn't: {e}")
    session = None
    gone_since = None
    if not now:
        log("waiting for Rainbow Six Siege to start (Ctrl+C to quit)")
        state("waiting")
    stopped = (lambda: stop.is_set()) if stop is not None else (lambda: False)

    def close():
        state("finishing")
        session.stop()
        for n in session.notes:
            log(f"  note: {n}")

    try:
        while not stopped():
            game = procs.game()
            if session is None and (now or game):
                if game and not now:
                    if stop is not None and stop.wait(10):      # let the game open its window first
                        break
                    if stop is None:
                        time.sleep(10)
                folder = root / f"session_{datetime.now():%Y-%m-%d_%H-%M-%S}"
                session = Session(folder, game.pid if game else None, monitor, mic, fps, quality, log,
                                  mode=mode, saved=on_saved, on_match=on_match,
                                  replay_folder=replay_folder).start()
                state("recording", folder=str(folder), started=session.started.isoformat(timespec="seconds"),
                      monitor=session.output.name, mode=session.mode)
                gone_since = None
            elif session is not None:
                session.supervise()
                if duration and (datetime.now() - session.started).total_seconds() >= duration:
                    break
                if not now:
                    gone_since = (gone_since or time.monotonic()) if game is None else None
                    if gone_since and time.monotonic() - gone_since > GONE_S:
                        log("game closed: finishing the recording")
                        close()
                        session = None
                        if once:
                            break
                        log("waiting for Rainbow Six Siege to start (Ctrl+C to quit)")
                        state("waiting")
            if stop is not None:
                stop.wait(CHECK_S)
            else:
                time.sleep(CHECK_S)
    except KeyboardInterrupt:
        log("stopping")
    if session is not None:
        close()
    state("stopped")
    return saved
