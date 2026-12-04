"""r6playbook.remux: fragmented MP4 (Overwolf's recorder) -> an ordinary MP4 the player can seek."""
import av
import numpy as np

from r6playbook import remux


def make_fragmented(path, seconds=2, fps=10, audio_tracks=2):
    with av.open(str(path), "w", format="mp4", options={"movflags": "frag_keyframe+empty_moov"}) as out:
        v = out.add_stream("mpeg4", rate=fps)
        v.width, v.height, v.pix_fmt = 64, 48, "yuv420p"
        auds = []
        for _ in range(audio_tracks):
            a = out.add_stream("aac", rate=48000)
            a.layout = "stereo"
            auds.append(a)
        for i in range(seconds * fps):
            frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 5 % 255, np.uint8), format="rgb24")
            for p in v.encode(frame):
                out.mux(p)
        for a in auds:
            for k in range(seconds * 48000 // 1024):
                af = av.AudioFrame.from_ndarray(np.zeros((1, 1024 * 2), np.float32), format="flt", layout="stereo")
                af.sample_rate, af.pts = 48000, k * 1024
                for p in a.encode(af):
                    out.mux(p)
        for s in [v, *auds]:
            for p in s.encode():
                out.mux(p)


def test_a_fragmented_recording_becomes_seekable(tmp_path):
    f = tmp_path / "rec.mp4"
    make_fragmented(f)
    assert remux.is_fragmented(f)
    assert remux.remux(f, log=lambda *_: None) is True
    assert not remux.is_fragmented(f) and not list(tmp_path.glob("*.remux.mp4"))
    with av.open(str(f)) as c:
        assert [s.type for s in c.streams] == ["video", "audio", "audio"] and c.duration / 1e6 > 1.5
    assert remux.remux(f, log=lambda *_: None) is False            # already ordinary: left alone


def test_a_broken_file_is_left_as_it_was(tmp_path):
    f = tmp_path / "bad.mp4"
    f.write_bytes(b"\x00\x00\x00\x10moof" + b"\x00" * 8 + b"junk" * 10)
    before = f.read_bytes()
    assert remux.is_fragmented(f)
    assert remux.remux(f, log=lambda *_: None) is False
    assert f.read_bytes() == before and not list(tmp_path.glob("*.remux.mp4"))
