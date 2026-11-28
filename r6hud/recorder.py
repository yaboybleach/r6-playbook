"""The recorder: screen video plus separate audio tracks, then one MP4 per session.

    r6hud record                 # waits for Siege, records while it runs, saves to replays/
    r6hud record --now           # start now (testing); Ctrl+C stops

Everything is captured from outside the game:
- **Video:** Windows Desktop Duplication of the monitor the game is on, encoded by the
  graphics card (r6hud.capture.video, its own process).
- **Audio:** Windows' own audio system (r6hud.capture.wasapi): the game's sound (with in-game
  voice and the announcer) and Discord's, each through process loopback, which takes what a
  program plays from the audio engine without opening the program; and your microphone.

The final file has these audio tracks, in the order the readers expect (r6hud.audio):
1 mix (everything), 2 game, 3 mic, 4 Discord.

While recording, a session folder holds video.mkv, one raw .pcm per track and session.json.
Each audio packet is placed by the time Windows stamped on it, so a program that goes quiet,
closes, or starts late leaves silence, not a shift. If the recorder is stopped hard, the
folder stays and `r6hud record --finish <folder>` builds the MP4 from it.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from .capture import displays, procs, video, wasapi

RATE, BLOCK = wasapi.RATE, wasapi.BLOCK
TRACKS = ("game", "mic", "discord")             # raw files; the mix is made when finishing
TITLES = {"mix": "Mix", "game": "Game (with in-game voice)", "mic": "Microphone", "discord": "Discord"}
DRIFT = RATE // 25                              # 40 ms: re-place a packet only beyond this
CHECK_S = 2.0                                   # how often programs are looked for
GONE_S = 15.0                                   # the game must be gone this long to stop


class Track:
    """One raw audio file, filled by packet timestamps (100 ns QPC) relative to t0."""

    def __init__(self, path: Path, t0: int):
        self.path, self.t0 = path, t0
        self.fh = open(path, "ab")
        self.written = path.stat().st_size // BLOCK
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
            self.fh.write(buf)
            self.written += frames
            self.packets += 1

    def pad_to(self, stamp: int) -> None:
        with self.lock:
            target = (stamp - self.t0) * RATE // 10_000_000
            if target > self.written:
                self._zeros(target - self.written)

    def _zeros(self, n: int) -> None:
        chunk = RATE * BLOCK
        left = n * BLOCK
        while left > 0:
            k = min(left, chunk)
            self.fh.write(bytes(k))
            left -= k
        self.written += n

    def close(self):
        with self.lock:
            self.fh.close()


class Session:
    """One recording: start(), supervise() every few seconds, stop()."""

    def __init__(self, folder: Path, game_pid: int | None = None, monitor: int | None = None,
                 mic: str | None = None, fps: int = 60, quality: int = 23, log=print):
        self.folder, self.mic, self.fps, self.quality, self.log = folder, mic, fps, quality, log
        folder.mkdir(parents=True, exist_ok=True)
        self.t0 = wasapi.qpc_now_100ns()
        centre = displays.window_centre(game_pid) if game_pid else None
        self.output = displays.output_for(monitor, centre)
        self.tracks = {k: Track(folder / f"{k}.pcm", self.t0) for k in TRACKS}
        self.captures: dict[str, wasapi._Capture | None] = {k: None for k in TRACKS}
        self.targets: dict[str, int | None] = {"game": None, "discord": None}
        self.notes: list[str] = []
        self._mic_retry = 0.0
        self._stop_video = mp.Event()
        self._video = None
        self.started = datetime.now()

    # --- start / stop --------------------------------------------------------------------
    def start(self):
        self._write_session()
        self._video = mp.Process(target=video.run, daemon=True, name="r6hud-video",
                                 args=(str(self.folder / "video.mkv"), self.output.index, self.fps,
                                       self._stop_video, str(self.folder / "video.json"), self.quality))
        self._video.start()
        self.log(f"recording monitor {self.output.name} ({self.output.right - self.output.left}x"
                 f"{self.output.bottom - self.output.top}) -> {self.folder}")
        self.supervise()
        return self

    def stop(self):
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
                if not (self.folder / "video.json").exists() or not json.loads(
                        (self.folder / "video.json").read_text(encoding="utf-8")).get("video_t0"):
                    self.notes.append("video: no frame arrived (the monitor never changed)")
        self._write_session(stopped=datetime.now().isoformat(timespec="seconds"))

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
                "monitor": self.output.name, "output_idx": self.output.index, "fps": self.fps,
                "rate": RATE, "channels": wasapi.CHANNELS, "tracks": list(TRACKS), "notes": self.notes, **extra}
        (self.folder / "session.json").write_text(json.dumps(data, indent=1), encoding="utf-8")


# --- finishing: one MP4 -----------------------------------------------------------------------

def finish(folder: Path, out: Path | None = None, keep: bool = False, log=print) -> Path:
    """Video + the raw tracks (and their mix) -> one MP4 next to the session folder."""
    import av
    folder = Path(folder)
    sess = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    vinfo = json.loads((folder / "video.json").read_text(encoding="utf-8"))
    if not vinfo.get("video_t0"):
        raise RuntimeError(f"{folder}: the video never started")
    started = datetime.fromisoformat(sess["started"])
    out = out or folder.parent / f"r6hud_{started:%m-%d-%Y_%H-%M-%S}.mp4"
    src = av.open(str(folder / "video.mkv"))
    vin = src.streams.video[0]
    # the video clock starts before its first frame arrives (ddagrab waits for the monitor to
    # change): the file starts at the first frame, and the audio is cut to match
    first = next((pk.pts for pk in src.demux(vin) if pk.pts is not None), 0)
    src.seek(0)
    lead = float(first * vin.time_base)
    skip = max(0, round((vinfo["video_t0"] + lead - sess["t0_100ns"] / 1e7) * RATE))   # audio before the first frame
    dst = av.open(str(out), "w", format="mp4")
    vout = dst.add_stream_from_template(vin)
    names = ["mix"] + list(sess["tracks"])
    aouts = {}
    for n in names:
        s = dst.add_stream("aac", rate=RATE, layout="stereo")
        s.bit_rate = 160_000
        s.metadata["title"] = TITLES.get(n, n)
        s.metadata["handler_name"] = TITLES.get(n, n)
        aouts[n] = s
    files = {n: open(folder / f"{n}.pcm", "rb") for n in sess["tracks"] if (folder / f"{n}.pcm").exists()}
    for fh in files.values():
        fh.seek(skip * BLOCK)
    chunk = 1024
    done = 0                                    # audio frames written per track

    def audio_until(t_s: float):
        nonlocal done
        while done < t_s * RATE:
            parts = {}
            for n in sess["tracks"]:
                raw = files[n].read(chunk * BLOCK) if n in files else b""
                a = np.frombuffer(raw, np.int16)
                if len(a) < chunk * 2:
                    a = np.concatenate([a, np.zeros(chunk * 2 - len(a), np.int16)])
                parts[n] = a
            parts["mix"] = np.clip(sum(p.astype(np.int32) for p in parts.values()), -32768, 32767).astype(np.int16)
            for n in names:
                fr = av.AudioFrame.from_ndarray(parts[n].reshape(1, -1), format="s16", layout="stereo")
                fr.sample_rate, fr.pts = RATE, done
                for pk in aouts[n].encode(fr):
                    dst.mux(pk)
            done += chunk

    last = 0.0
    for pk in src.demux(vin):
        if pk.dts is None:
            continue
        pk.pts = pk.pts - first if pk.pts is not None else None
        pk.dts = pk.dts - first
        t = float(pk.pts * pk.time_base) if pk.pts is not None else last
        audio_until(t + 0.2)
        last = max(last, t)
        pk.stream = vout
        dst.mux(pk)
    audio_until(last + 1.0 / max(1, sess.get("fps", 60)))
    for s in aouts.values():
        for pk in s.encode():
            dst.mux(pk)
    dst.close()
    src.close()
    for fh in files.values():
        fh.close()
    log(f"saved {out} ({out.stat().st_size / 1e9:.2f} GB, {last / 60:.1f} min, tracks: "
        + ", ".join(TITLES[n] for n in names) + ")")
    if not keep:
        for f in list(files and [folder / f"{n}.pcm" for n in files]) + [folder / "video.mkv"]:
            f.unlink(missing_ok=True)
        for f in ("session.json", "video.json"):
            (folder / f).unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            pass
    return out


def unfinished(root: Path) -> list[Path]:
    """Session folders left by a recorder that was stopped hard."""
    return sorted(p.parent for p in Path(root).glob("session_*/session.json"))


def record(root: Path, now: bool = False, once: bool = False, monitor: int | None = None,
           mic: str | None = None, fps: int = 60, quality: int = 23, keep: bool = False,
           after=None, log=print, duration: float | None = None, stop=None, on_state=None) -> list[Path]:
    """Wait for the game, record while it runs, finish each session. now: start at once and
    record until Ctrl+C. after(path): called with each finished MP4 (e.g. scan it).
    duration: stop after this many seconds of recording (tests). stop: a threading.Event that
    ends it like Ctrl+C (the app). on_state(state, info): 'waiting', 'recording' (folder,
    started), 'finishing', 'saved' (path), 'stopped'."""
    def state(name, **info):
        if on_state:
            on_state(name, info)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    saved = []
    for left in unfinished(root):
        log(f"finishing a recording left from before: {left}")
        try:
            saved.append(finish(left, keep=keep, log=log))
        except Exception as e:      # noqa: BLE001
            log(f"  couldn't: {e}")
    session = None
    gone_since = None
    if not now:
        log("waiting for Rainbow Six Siege to start (Ctrl+C to quit)")
        state("waiting")
    stopped = (lambda: stop.is_set()) if stop is not None else (lambda: False)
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
                session = Session(folder, game.pid if game else None, monitor, mic, fps, quality, log).start()
                state("recording", folder=str(folder), started=session.started.isoformat(timespec="seconds"),
                      monitor=session.output.name)
                gone_since = None
            elif session is not None:
                session.supervise()
                if duration and (datetime.now() - session.started).total_seconds() >= duration:
                    break
                if not now:
                    gone_since = (gone_since or time.monotonic()) if game is None else None
                    if gone_since and time.monotonic() - gone_since > GONE_S:
                        log("game closed: finishing the recording")
                        state("finishing")
                        saved.append(_close(session, keep, after, log))
                        state("saved", path=str(saved[-1]) if saved[-1] else None)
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
        state("finishing")
        saved.append(_close(session, keep, after, log))
        state("saved", path=str(saved[-1]) if saved[-1] else None)
    state("stopped")
    return [p for p in saved if p]


def _close(session: Session, keep, after, log):
    session.stop()
    for n in session.notes:
        log(f"  note: {n}")
    try:
        from .priority import lower
        lower("below_normal")
        out = finish(session.folder, keep=keep, log=log)
    except Exception as e:      # noqa: BLE001
        log(f"couldn't finish {session.folder}: {e}. It's kept: r6hud record --finish \"{session.folder}\"")
        return None
    if after:
        after(out)
    return out
