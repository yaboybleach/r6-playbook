"""The phones' light stream (r6playbook.phonevideo): HLS pieces made on request."""
import io
from fractions import Fraction

import av
import numpy as np
import pytest

from r6playbook import phonevideo as pv


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    """3.5 s of 60 fps video with a variable gap, plus stereo sound, like a recording."""
    path = tmp_path_factory.mktemp("v") / "rec.mp4"
    with av.open(str(path), "w") as out:
        v = out.add_stream("libx264", rate=60, options={"g": "120"})
        v.width, v.height, v.pix_fmt = 320, 180, "yuv420p"
        v.time_base = Fraction(1, 1000)
        a = out.add_stream("aac", rate=48000)
        a.layout = "stereo"
        times = [i / 60 for i in range(210) if not 100 <= i < 106]           # a skipped stretch
        for i, t in enumerate(times):
            f = av.VideoFrame.from_ndarray(np.full((180, 320, 3), i % 255, np.uint8), format="rgb24")
            f.pts, f.time_base = round(t * 1000), Fraction(1, 1000)
            for p in v.encode(f.reformat(format="yuv420p")):
                out.mux(p)
        for p in v.encode():
            out.mux(p)
        for k in range(0, 48000 * 3 + 24000, 1024):
            af = av.AudioFrame.from_ndarray(np.zeros((2, 1024), np.float32), format="fltp", layout="stereo")
            af.sample_rate, af.pts, af.time_base = 48000, k, Fraction(1, 48000)
            for p in a.encode(af):
                out.mux(p)
        for p in a.encode():
            out.mux(p)
    return path


def test_playlist_lists_every_piece():
    text = pv.playlist(13.0, 6.0)
    assert text.startswith("#EXTM3U") and text.rstrip().endswith("#EXT-X-ENDLIST")
    assert [ln for ln in text.splitlines() if ln.endswith(".ts")] == ["0.ts", "1.ts", "2.ts"]
    assert "#EXTINF:1.000," in text and "#EXT-X-TARGETDURATION:6" in text


def test_pieces_join_up(clip):
    assert pv.duration(clip) == pytest.approx(3.5, abs=0.1)
    starts = []
    for n in (0, 1, 2):
        b = pv.segment(clip, n, seg_s=1.0, encoder="libx264")
        c = av.open(io.BytesIO(b), format="mpegts")
        assert (c.streams.video[0].codec_context.width, c.streams.video[0].codec_context.height) == (pv.WIDTH, pv.HEIGHT)
        vt = [f.time for f in c.decode(video=0)]
        assert len(vt) == pv.FPS and vt[0] == pytest.approx(n, abs=0.03)       # 30 a second, on the grid
        at = [f.time for f in av.open(io.BytesIO(b), format="mpegts").decode(audio=0)]
        assert at and at[0] == pytest.approx(n, abs=0.03)
        starts.append(vt[0])
    assert starts == sorted(starts)


def test_cache_makes_each_piece_once(tmp_path):
    made = []
    f = tmp_path / "x.mp4"
    f.write_bytes(b"x")
    s = pv.Segments(maker=lambda v, n, threads=0: made.append(n) or b"piece%d" % n, size=2)
    s.duration = lambda v: 30.0
    assert s.get(f, 1, ahead=0) == b"piece1" and s.get(f, 1, ahead=0) == b"piece1" and made == [1]
    s.get(f, 2, ahead=0), s.get(f, 3, ahead=0), s.get(f, 1, ahead=0)
    assert made == [1, 2, 3, 1]                                               # only the last 2 kept
