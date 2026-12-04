"""Fragmented MP4 recordings -> ordinary MP4, so the app's video player can play and seek them.

Overwolf's recorder (desktop/src/recorder.ts) writes fragmented MP4: a crash still leaves a playable
file, but there's no index, only hundreds of moof/mdat fragments. The browser in the app can't seek
such a file over its byte-range stream and sits buffering on a grey frame. Once a recording is saved,
its streams are copied (no re-encoding: same picture, all four audio tracks) into an MP4 with the
index at the front ("faststart"), and the new file takes the old one's place.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path


def is_fragmented(path: str | Path, look: int = 8) -> bool:
    """True when the file's first top-level boxes include a movie fragment (moof)."""
    try:
        with open(path, "rb") as f:
            pos = 0
            for _ in range(look):
                f.seek(pos)
                h = f.read(16)
                if len(h) < 8:
                    return False
                size, typ = struct.unpack(">I4s", h[:8])
                if size == 1:
                    size = struct.unpack(">Q", h[8:16])[0]
                if typ == b"moof":
                    return True
                if size < 8:
                    return False
                pos += size
    except OSError:
        return False
    return False


def remux(path: str | Path, log=print) -> bool:
    """Rewrite a fragmented MP4 in place as an ordinary MP4 with its index first. False when it
    isn't fragmented, or the copy failed (the original is then left as it was)."""
    import av
    src = Path(path)
    if not is_fragmented(src):
        return False
    tmp = src.with_name(src.stem + ".remux.mp4")
    try:
        with av.open(str(src)) as inp, av.open(str(tmp), "w", format="mp4", options={"movflags": "+faststart"}) as out:
            streams = [s for s in inp.streams if s.type in ("video", "audio")]
            mapping = {s.index: out.add_stream_from_template(s) for s in streams}
            for pkt in inp.demux(*streams):
                if pkt.dts is None:            # the demuxer's end-of-stream flush packets
                    continue
                pkt.stream = mapping[pkt.stream.index]
                out.mux(pkt)
        with av.open(str(tmp)) as chk:          # the copy has every stream and its length
            if len([s for s in chk.streams if s.type in ("video", "audio")]) != len(streams) or not chk.duration:
                raise ValueError("the copy is incomplete")
        os.replace(tmp, src)
        log(f"recording made seekable: {src.name}")
        return True
    except Exception as e:                      # noqa: BLE001 - the fragmented file still plays elsewhere
        log(f"couldn't rewrite {src.name} for the player: {type(e).__name__}: {e}")
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False
