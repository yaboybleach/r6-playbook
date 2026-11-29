from pathlib import Path

import numpy as np
import pytest

from r6playbook.hud_model import MODEL, MODEL_PT
from r6playbook.onnx_yolo import OnnxYolo

SAMPLES = sorted((Path(__file__).parents[1] / "samples").glob("*.png"))


def test_letterbox_like_ultralytics():
    if not MODEL.exists():
        pytest.skip("no hud.onnx")
    m = OnnxYolo(MODEL, providers=["CPUExecutionProvider"])
    img, r, (px, py) = m.letterbox(np.zeros((1080, 1920, 3), np.uint8))
    assert img.shape == (736, 1280, 3) and r == pytest.approx(2 / 3) and (px, py) == (0, 8)
    img, r, _ = m.letterbox(np.zeros((720, 1080, 3), np.uint8))           # 3:2 stretched recordings
    assert img.shape[1] == 1280 and img.shape[0] % 32 == 0


def test_onnx_matches_ultralytics_on_samples():
    pytest.importorskip("ultralytics")
    import cv2
    from ultralytics import YOLO
    if not (MODEL.exists() and MODEL_PT.exists() and SAMPLES):
        pytest.skip("models or samples missing")
    pt, ox = YOLO(str(MODEL_PT)), OnnxYolo(MODEL, providers=["CPUExecutionProvider"])
    n = 0
    for p in SAMPLES[:12]:
        f = cv2.imread(str(p))
        r = pt.predict(f, imgsz=1280, conf=0.3, device="cpu", verbose=False)[0]
        a = sorted((int(k), round(float(c), 2)) for k, c in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist()))
        b = sorted((k, round(c, 2)) for k, c, _ in ox(f, 0.3))
        assert [k for k, _ in a] == [k for k, _ in b], p.name
        assert all(abs(x[1] - y[1]) <= 0.02 for x, y in zip(a, b)), p.name
        n += len(a)
    assert n > 0
