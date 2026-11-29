"""The scan's speed-ups must not change what it reads: motion measured during the main read,
the OCR cache (identical images only) and the roster icon caches."""
import cv2
import numpy as np

from r6playbook import ocr, roster_icons
from r6playbook.source import VideoSource


def _video(path, n=40, fps=20):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (64, 48))
    for i in range(n):
        w.write(np.full((48, 64, 3), i * 6, np.uint8))         # brightness = frame number
    w.release()


def _n(frame):
    return int(round(frame.mean() / 6))


def test_pairs_come_from_the_frame_gap_seconds_after_each_sample(tmp_path):
    v = tmp_path / "v.avi"
    _video(v)
    got = {}
    src = VideoSource(str(v), fps=4, pair_gap=0.1, on_pair=lambda t, a, b: got.__setitem__(t, (_n(a), b if b is None else _n(b))))
    samples = [(t, _n(f)) for t, f in src]
    plain = [(t, _n(f)) for t, f in VideoSource(str(v), fps=4)]
    assert samples == plain                                    # the samples themselves are unchanged
    assert [t for t, _ in samples] == sorted(got)
    for t, n in samples:
        a, b = got[t]
        assert a == n and (b == n + 2 or (b is None and n + 2 >= 40))   # 0.1 s at 20 fps = 2 frames


def test_pairs_past_the_end_get_none(tmp_path):
    v = tmp_path / "v.avi"
    _video(v, n=21)
    got = {}
    list(VideoSource(str(v), fps=20, start=0.9, pair_gap=0.1, on_pair=lambda t, a, b: got.__setitem__(t, b)))
    assert got[1.0] is None and got[0.9] is not None


def test_ocr_reuses_a_read_only_for_an_identical_image(monkeypatch):
    calls = []
    monkeypatch.setattr(ocr, "AVAILABLE", True)
    monkeypatch.setattr(ocr, "IN_PROCESS", False)
    monkeypatch.setattr(ocr.pytesseract, "image_to_string", lambda img, config="": calls.append(1) or f"read{len(calls)}")
    ocr._recent.clear()
    a = np.full((20, 40), 255, np.uint8)
    b = a.copy()
    b[5, 5] = 0                                                # one pixel off: read again
    assert ocr.ocr(a) == "read1" and ocr.ocr(a.copy()) == "read1"
    assert ocr.ocr(b) == "read2"
    assert ocr.ocr(a, psm=6) == "read3"                       # other settings: read again
    assert ocr.ocr(a, cache=False) == "read4" and len(calls) == 4


def test_roster_slots_are_matched_again_only_when_they_change(monkeypatch):
    from r6playbook.layout import load_layout
    seen = []
    tpl = {"ash": np.zeros((10, 10), np.uint8)}
    monkeypatch.setattr(roster_icons, "all_templates", lambda stretch=1.0: tpl)
    monkeypatch.setattr(roster_icons, "match_slot", lambda img, t=None: seen.append(1) or ("ash", 0.9))
    roster_icons._last_slots.clear()
    lay = load_layout("16x9")
    frame = np.random.default_rng(0).integers(0, 255, (1080, 1920, 3), dtype=np.uint8)
    first = roster_icons.read_team(frame, lay)
    n = len(seen)
    assert n > 0 and roster_icons.read_team(frame.copy(), lay) == first and len(seen) == n   # unchanged: no matching
    other = frame.copy()
    other[:200] = 255 - other[:200]                           # the top bar changed: matched again
    roster_icons.read_team(other, lay)
    assert len(seen) == 2 * n
    t = np.arange(100, dtype=np.uint8).reshape(10, 10)
    assert roster_icons._resized(t, 1.1) is roster_icons._resized(t, 1.1)   # resized once


def test_in_process_ocr_reads_text():
    import pytest
    if not ocr.IN_PROCESS:
        pytest.skip("tesserocr not installed")
    img = np.full((140, 700), 255, np.uint8)
    cv2.putText(img, "2F Kids Dorms", (20, 95), cv2.FONT_HERSHEY_SIMPLEX, 2.2, 0, 5)
    assert ocr.ocr(img, 7, cache=False) == "2F Kids Dorms"
    assert ocr.ocr(img, 7, "0123456789", cache=False).isdigit()     # the whitelist applies
