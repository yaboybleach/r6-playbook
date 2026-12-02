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

Saving is quick because the work is done while you play: an encoder thread turns the raw sound
into AAC a few seconds behind (enc_<track>.aac, ADTS, readable while it grows), and the video is
already encoded; a match's MP4 is then a copy of packets, seconds instead of minutes. A session
without those files (one left by a crash) is encoded at saving time, as before.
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
KEEP_IDLE_S = matchwatch.REPLAY_BUFFER_S + matchwatch.PRE   # outside a match, older pieces are deleted
                                                # (long enough to start a match when its replay folder appears)
MODES = ("match", "session")
AAC_FRAME = 1024                                # samples per AAC packet
AAC_BITRATE = 160_000
ENC_BEHIND_S = 3.0                              # the encoder stays this far behind live (late packets land first)
ENC_EVERY_S = 1.0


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


def _adts_header(n: int, rate: int = RATE, channels: int = 2) -> bytes:
    """The 7-byte ADTS header of one AAC-LC frame of n bytes (no CRC)."""
    sr = {96000: 0, 88200: 1, 64000: 2, 48000: 3, 44100: 4, 32000: 5, 24000: 6, 22050: 7, 16000: 8}[rate]
    ln = n + 7
    return bytes([0xFF, 0xF1, (1 << 6) | (sr << 2) | (channels >> 2), ((channels & 3) << 6) | (ln >> 11),
                  (ln >> 3) & 0xFF, ((ln & 7) << 5) | 0x1F, 0xFC])


class AudioAhead:
    """Encodes the session's sound while it's recorded: mix, game, mic and Discord, each into
    enc_<name>.aac (ADTS: plain frames, safe to read while it grows). Frame j of every file holds
    session samples [j*1024, (j+1)*1024), after the encoder's one-frame delay (the files are
    written from frame 1: the delay frame is dropped). encoded_s(): how far it has got."""

    def __init__(self, folder: Path, tracks: tuple = TRACKS, now_s=None, log=print):
        self.folder, self.tracks, self.now_s, self.log = Path(folder), tuple(tracks), now_s, log
        self.names = ["mix"] + list(self.tracks)
        self.frames = 0                     # frames of samples handed to the encoders
        self.written = 0                    # frames written to every file
        self._stop = threading.Event()
        self._thread = None
        self.error = None
        self._enc, self._fh = {}, {}

    def encoded_s(self) -> float:
        return self.written * AAC_FRAME / RATE

    def start(self):
        import av
        for n in self.names:
            c = av.CodecContext.create("aac", "w")
            c.sample_rate, c.layout, c.format, c.bit_rate = RATE, "stereo", "fltp", AAC_BITRATE
            c.open()
            self._enc[n] = c
            self._fh[n] = open(self.folder / f"enc_{n}.aac", "wb")
        self._resample = {n: av.AudioResampler(format="fltp", layout="stereo", rate=RATE) for n in self.names}
        self._skip = {n: 1 for n in self.names}     # the encoder's delay frame
        self._done_pk = {n: 0 for n in self.names}
        self._thread = threading.Thread(target=self._loop, name="r6playbook-audio-encoder", daemon=True)
        self._thread.start()
        return self

    def _loop(self):
        try:                                # the game comes first: this thread runs at the lowest priority
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.SetThreadPriority(k32.GetCurrentThread(), -2)       # THREAD_PRIORITY_LOWEST
        except (AttributeError, OSError):
            pass
        try:
            while not self._stop.wait(ENC_EVERY_S):
                self.encode_until(self.now_s() - ENC_BEHIND_S)
        except Exception as e:      # noqa: BLE001  (saving falls back to encoding at the end)
            self.error = f"{type(e).__name__}: {e}"
            self.log(f"audio encoder stopped ({self.error}): matches are encoded when saved")

    def encode_until(self, t_s: float) -> None:
        import av
        want = int(t_s * RATE) // AAC_FRAME
        while self.frames < want:
            n_frames = min(want - self.frames, RATE // AAC_FRAME)      # about a second at a time
            start, n = self.frames * AAC_FRAME, n_frames * AAC_FRAME
            parts = {k: read_track(self.folder, k, start, n) for k in self.tracks}
            parts["mix"] = np.clip(sum(p.astype(np.int32) for p in parts.values()), -32768, 32767).astype(np.int16)
            for k in self.names:
                for i in range(n_frames):
                    fr = av.AudioFrame.from_ndarray(parts[k][i * AAC_FRAME * 2:(i + 1) * AAC_FRAME * 2].reshape(1, -1),
                                                    format="s16", layout="stereo")
                    fr.sample_rate, fr.pts = RATE, start + i * AAC_FRAME
                    for f2 in self._resample[k].resample(fr):
                        self._put(k, self._enc[k].encode(f2))
            self.frames += n_frames
            for fh in self._fh.values():
                fh.flush()
            self.written = min(self._done_pk.values())

    def _put(self, k, packets):
        for pk in packets:
            if self._skip[k]:
                self._skip[k] -= 1
                continue
            b = bytes(pk)
            self._fh[k].write(_adts_header(len(b)) + b)
            self._done_pk[k] += 1

    def stop(self, end_s: float | None = None) -> None:
        """Encode up to end_s (the recording's end) and close the files."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(30)
        try:
            if end_s is not None and self.error is None:
                self.encode_until(end_s + AAC_FRAME / RATE)
        except Exception as e:      # noqa: BLE001
            self.error = f"{type(e).__name__}: {e}"
        for fh in self._fh.values():
            fh.close()


def encoded_s(folder: Path) -> float:
    """How far a session's enc_*.aac files reach (s), from their sizes' frame counts; 0 without them."""
    folder = Path(folder)
    files = [folder / f"enc_{n}.aac" for n in ["mix"] + list(TRACKS)]
    if not all(f.exists() for f in files):
        return 0.0
    counts = []
    for f in files:
        data, n, i = f.read_bytes(), 0, 0
        while i + 7 <= len(data) and data[i] == 0xFF:
            ln = ((data[i + 3] & 3) << 11) | (data[i + 4] << 3) | (data[i + 5] >> 5)
            if ln < 7 or i + ln > len(data):
                break
            i += ln
            n += 1
        counts.append(n)
    return min(counts) * AAC_FRAME / RATE


class _AdtsReader:
    """Frames of one enc_<name>.aac from frame `first` on: (index, bytes)."""

    def __init__(self, path: Path, first: int):
        self.fh = open(path, "rb")
        self.i = 0
        while self.i < first and self._next() is not None:
            pass

    def _next(self):
        h = self.fh.read(7)
        if len(h) < 7 or h[0] != 0xFF:
            return None
        ln = ((h[3] & 3) << 11) | (h[4] << 3) | (h[5] >> 5)
        body = self.fh.read(ln - 7)
        if len(body) < ln - 7:
            return None
        self.i += 1
        return body

    def next(self):
        i = self.i
        b = self._next()
        return None if b is None else (i, b)

    def close(self):
        self.fh.close()


def _aac_stream(dst, name: str):
    import av
    s = dst.add_stream("aac", rate=RATE, layout="stereo")
    s.bit_rate = AAC_BITRATE
    s.metadata["title"] = s.metadata["handler_name"] = TITLES.get(name, name)
    return s


def build(folder: Path, out: Path, t_from: float | None = None, t_to: float | None = None, log=print,
          progress=None, audio_reach: float | None = None) -> Path:
    """One MP4 from a session folder's pieces, from session second t_from to t_to (None: all).
    The file starts at the first keyframe at or after t_from; the audio is cut to match. When the
    sound was encoded while recording (enc_*.aac reaching t_to), its packets are copied; otherwise
    it's encoded now. progress(fraction): called as the video is copied. audio_reach: how far the
    enc files go, if the caller knows (None: count their frames)."""
    import av
    from fractions import Fraction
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
    names = ["mix"] + list(sess["tracks"])
    if tuple(sess["tracks"]) != TRACKS:
        enc_reach = 0.0
    else:
        enc_reach = encoded_s(folder) if audio_reach is None else audio_reach
    last_piece_end = max((p["end"] + off for p in pieces if p["end"] is not None), default=None)
    need = hi if hi < 1e17 else (last_piece_end if last_piece_end is not None else 1e18)
    copy_audio = enc_reach > 0 and enc_reach >= need - 0.05
    span = (min(hi, need) - max(lo, 0.0)) if need < 1e17 else None
    out = Path(out)
    part = out.with_name(out.name + ".part")     # renamed when it's whole: a failed save never leaves a broken .mp4 to scan
    dst = av.open(str(part), "w", format="mp4")
    ok = False
    vout = None
    aouts = {}
    readers = {}
    first = None                                 # first packet's pts (video ms)
    first_sample = 0
    first_frame = 0
    done = 0
    last = 0.0
    buf = {}                                     # slow path: a second of each track read at once
    buf_at = -1

    def audio_until(t_s: float):
        nonlocal done, buf, buf_at
        while done < t_s * RATE:
            if copy_audio:
                for n in names:
                    got = readers[n].next()
                    if got is None:
                        continue
                    i, b = got
                    pk = av.Packet(b)
                    pk.pts = pk.dts = (i - first_frame) * AAC_FRAME
                    pk.time_base = Fraction(1, RATE)
                    pk.stream = aouts[n]
                    dst.mux(pk)
                done += AAC_FRAME
                continue
            s0 = first_sample + done
            if buf_at < 0 or not (buf_at <= s0 and s0 + AAC_FRAME <= buf_at + RATE):
                buf_at = s0
                buf = {n: read_track(folder, n, s0, RATE) for n in sess["tracks"]}
                buf["mix"] = np.clip(sum(p.astype(np.int32) for p in buf.values()), -32768, 32767).astype(np.int16)
            a, b = (s0 - buf_at) * 2, (s0 - buf_at + AAC_FRAME) * 2
            for n in names:
                fr = av.AudioFrame.from_ndarray(buf[n][a:b].reshape(1, -1), format="s16", layout="stereo")
                fr.sample_rate, fr.pts = RATE, done
                for pk in aouts[n].encode(fr):
                    dst.mux(pk)
            done += AAC_FRAME

    try:
        for piece in pieces:
            try:
                src = av.open(str(piece["file"]))
            except av.error.FFmpegError:
                continue                         # an empty or broken last piece
            vin = src.streams.video[0]
            if vout is None:
                vout = dst.add_stream_from_template(vin)
                for n in names:              # copied packets too: the same encoder settings give the MP4 its AAC config
                    aouts[n] = _aac_stream(dst, n)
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
                        if copy_audio:
                            first_frame = round(first_sample / AAC_FRAME)
                            readers = {n: _AdtsReader(folder / f"enc_{n}.aac", first_frame) for n in names}
                    if t_sess > hi:
                        break
                    rel = float((pk.pts - first) * tb)
                    pk.pts -= first
                    pk.dts -= first
                    audio_until(rel + 0.2)
                    last = max(last, rel)
                    pk.stream = vout
                    dst.mux(pk)
                    if progress and span and int(rel) != int(rel - 0.02):
                        progress(min(1.0, rel / span))
            except av.error.FFmpegError:
                pass                             # a piece cut short by a crash: keep what was read
            finally:
                src.close()
            if first is not None and piece["end"] is not None and piece["end"] + off > hi:
                break
        if first is None:
            raise RuntimeError(f"{folder}: no keyframe between {t_from} and {t_to} s")
        audio_until(last + 1.0 / max(1, sess.get("fps", 60)))
        if not copy_audio:
            for s in aouts.values():
                for pk in s.encode():
                    dst.mux(pk)
        ok = True
    finally:
        for r in readers.values():
            r.close()
        dst.close()
        if ok:
            os.replace(part, out)
        else:
            part.unlink(missing_ok=True)
    log(f"saved {out} ({out.stat().st_size / 1e9:.2f} GB, {last / 60:.1f} min, tracks: "
        + ", ".join(TITLES[n] for n in names) + ("" if copy_audio else "; sound encoded at saving") + ")")
    return out


def delete_pieces(folder: Path, before: float | None = None) -> int:
    """Delete pieces that end before session second `before` (None: all, and the folder)."""
    folder = Path(folder)
    n = 0
    if before is None:
        for f in list(folder.glob("video_*.mkv")) + list(folder.glob("*.pcm")) + list(folder.glob("enc_*.aac")):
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
                 replay_folder: Path | str | None = None, on_saving=None, encode_ahead: bool = True):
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
        self._saved_cb, self._on_match, self._on_saving = saved, on_match, on_saving
        self.encode_ahead = encode_ahead
        self.audio = None
        self.replay_found = None                # True/False once the match watcher has looked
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
        self._marks: queue.Queue = queue.Queue()  # "start" / "end" pressed by the player
        self._replay_match = None                # the replay folder of the match in progress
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
        if self.encode_ahead:
            try:
                self.audio = AudioAhead(self.folder, TRACKS, self.now_s, self.log).start()
            except Exception as e:      # noqa: BLE001  (saving encodes the sound instead)
                self.audio = None
                self.notes.append(f"audio encoder: {e}")
                self.log(f"audio encoder can't start ({e}): matches are encoded when saved")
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
        if self.audio is not None:
            self.audio.stop((end - self.t0) / 1e7)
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
            held = self.tracker.held
            for ev in self.tracker.close(end_s):     # a HUD-only match keeps POST after its last HUD, as before
                self._cuts.put((ev[1], ev[2], True, end_s if held else min(end_s, ev[2] + matchwatch.POST)))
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
            probe = None
            if self._replay_watch() is None:
                self.log(f"match watcher can't start ({e}): this session is saved as one file")
                self.mode = "session"
                return
            self.log(f"the HUD reader can't start ({e}): matches start and end from Siege's replays")
        self.watching = True
        rw = self._replay_watch()
        self.replay_found = rw is not None
        self._saving({"replays": self.replay_found}, quiet=True)
        next_clean = time.monotonic() + 60
        next_rec = 0.0
        while not self._stop_watch.wait(WATCH_S):
            t = self.now_s()
            try:
                hud = probe.hud() if probe is not None else False
            except Exception as e:  # noqa: BLE001
                self.log(f"match watcher: {e}")
                hud = False
            events = self.tracker.update(t, hud)
            while not self._marks.empty():                  # the player's own marks come first
                events += self._mark(self._marks.get_nowait(), t)
            if rw is not None and time.monotonic() >= next_rec:
                next_rec = time.monotonic() + matchwatch.REC_POLL_S
                events += self._replay_events(rw, t)
            for ev in events:
                if ev[0] == "start":
                    when = self.started + timedelta(seconds=ev[1])
                    how = {"replay": " (from its replay)", "manual": " (marked by you)"}.get(self.tracker.held or "", "")
                    self.log(f"match started ({when:%H:%M:%S}){how}")
                    if self._on_match:
                        self._on_match(True, when)
                else:
                    self.log("match over: saving it")
                    self._cuts.put(tuple(ev[1:]) if len(ev) > 3 else (ev[1], ev[2], False))
                    self._replay_match = None
                    if self._on_match:
                        self._on_match(False, None)
            if (not self.tracker.in_match and time.monotonic() >= next_clean and self._cuts.empty()
                    and not self._building.is_set() and not getattr(self, "_keep_pieces", False)):
                next_clean = time.monotonic() + 60
                try:
                    delete_pieces(self.folder, before=t - KEEP_IDLE_S)
                except Exception as e:  # noqa: BLE001
                    self.log(f"cleaning up pieces: {e}")

    def _sess(self, epoch: float) -> float:
        """Wall-clock seconds -> this session's clock."""
        return epoch - self.started.timestamp()

    def _replay_events(self, rw, t: float) -> list[tuple]:
        """Start and end from Siege's replay folder. Ends: ('end', start, last, False, t_to)."""
        out = []
        tr = self.tracker
        new = rw.new_match()
        if new is not None:
            name, start_epoch = new
            if tr.in_match and self._replay_match and self._replay_match != name:   # the next match began
                last = rw.last_round(self._replay_match)
                t_to = self._sess(last) + matchwatch.END_POST if last else t
                for ev in tr.finish(t, quiet_s=0):
                    out.append(("end", ev[1], ev[2], False, max(ev[2] or 0, t_to)))
                self.log("a new match's replay appeared: the last one is over")
            self._replay_match = name
            out += tr.begin(max(0.0, self._sess(start_epoch) - matchwatch.START_MARGIN_S), t, "replay")
        if not tr.in_match:
            return out
        since = (self.started + timedelta(seconds=tr.start)).timestamp()
        if rw.decided_since(since):
            self.log("the replay says the match is over: saving it")
            for ev in tr.finish(t):
                out.append(("end", ev[1], ev[2], False, t + matchwatch.END_POST))
            return out
        if tr.held == "replay" and self._replay_match:
            last = rw.last_round(self._replay_match)
            if last and time.time() - last > matchwatch.IDLE_END_S:             # a forfeit, a mode without a score
                self.log(f"no new round for {matchwatch.IDLE_END_S / 60:.0f} min: the match is over")
                for ev in tr.finish(t):
                    out.append(("end", ev[1], ev[2], False, self._sess(last) + matchwatch.END_POST))
        return out

    def _mark(self, what: str, t: float) -> list[tuple]:
        if what == "start":
            return self.tracker.begin(max(0.0, t - 5.0), t, "manual")
        if what == "end" and self.tracker.in_match:
            return [("end", ev[1], ev[2], False, t + matchwatch.MANUAL_END_POST)
                    for ev in self.tracker.finish(t, quiet_s=30)]
        return []

    def mark(self, what: str) -> bool:
        """The player's "match started" / "match over, save it now" (a hotkey or a button)."""
        if self.mode != "match" or what not in ("start", "end"):
            return False
        self._marks.put(what)
        return True

    def _cut_loop(self):
        while True:
            job = self._cuts.get()
            if job is None:
                return
            self._building.set()
            start, last, stopping = job[:3]
            last = last if last is not None else start
            t_from = max(0.0, start - matchwatch.PRE)
            t_to = job[3] if len(job) > 3 else last + matchwatch.POST
            when = self.started + timedelta(seconds=start)
            self._saving({"match_since": when.isoformat(timespec="seconds"), "progress": 0.0,
                          "since": datetime.now().isoformat(timespec="seconds"), "step": "waiting"})
            # wait until the video piece holding t_to is closed and the sound is encoded that far
            while not self._video_done.is_set() and not (self._covered(t_to) and self._audio_reached(t_to)):
                time.sleep(1)
            out = self.folder.parent / f"R6Playbook_{when:%m-%d-%Y_%H-%M-%S}.mp4"
            self._saving({"match_since": when.isoformat(timespec="seconds"), "progress": 0.0,
                          "since": datetime.now().isoformat(timespec="seconds"), "step": "saving"})
            try:
                prog = lambda f: self._saving({"match_since": when.isoformat(timespec="seconds"),   # noqa: E731
                                               "progress": round(f, 2), "step": "saving"}, quiet=True)
                a = self.audio
                reach = a.encoded_s() if a is not None and a.error is None else 0.0
                self._save(build(self.folder, out, t_from, t_to, log=self.log, progress=prog, audio_reach=reach))
                if not stopping:
                    delete_pieces(self.folder, before=t_to)
            except Exception as e:  # noqa: BLE001
                self.notes.append(f"saving the match from {when:%H:%M}: {e}")
                self.log(f"couldn't save the match from {when:%H:%M}: {e} (the pieces are kept)")
                self._keep_pieces = True
            finally:
                self._building.clear()
                self._saving(None)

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
        return matchwatch.ReplayWatch(folder, since_epoch=self.started.timestamp())

    def _covered(self, t_to: float) -> bool:
        try:
            _, _, off = _session_info(self.folder)
        except (OSError, ValueError, KeyError):
            return False
        return off is not None and any(p["end"] is not None and p["end"] + off >= t_to for p in video_pieces(self.folder))

    def _audio_reached(self, t_to: float) -> bool:
        a = self.audio
        return a is None or a.error is not None or a.encoded_s() >= t_to

    def _saving(self, info, quiet: bool = False):
        """Tell the app a match is being saved (info) or not any more (None)."""
        if self._on_saving:
            try:
                self._on_saving(info, quiet)
            except Exception:       # noqa: BLE001
                pass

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
           mode: str = "match", replay_folder: Path | str | None = None, control: dict | None = None) -> list[Path]:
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

    def on_saving(info, quiet=False):
        state("saving", saving=info, quiet=quiet)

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
                                  replay_folder=replay_folder, on_saving=on_saving).start()
                if control is not None:
                    control["session"] = session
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
                        if control is not None:
                            control["session"] = None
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
