"""Players in the game view (enemies, teammates, bodies): post-match review of recordings only.
Blocked in live mode by r6playbook.guard; see there for why.

Everything goes through detect_in_recording(), whose first line is the guard. It takes a
recording file (never a screen frame) and the times to look at, and returns the boxes the
player detector (r6playbook/models/players.pt, tools/train_players.py) finds there.
Labelling and training: docs/player_labelling.md.
"""
from __future__ import annotations

from pathlib import Path

from .guard import require_recording

MODEL = Path(__file__).resolve().parent / "models" / "players.onnx"   # exported from players.pt
CONF = 0.35


def detect_in_recording(video, times=(), model_path=MODEL, conf: float = CONF, imgsz: int = 1280):
    """Players seen in a recording at the given times (s): [{'t': s, 'players': [(name, conf,
    x0, y0, x1, y1), ...]}], coordinates as fractions of the frame. The only entry point: it takes
    a recording file and refuses in a live process."""
    path = require_recording(video)
    model_path = Path(model_path)
    if not model_path.exists() and model_path.with_suffix(".pt").exists():
        model_path = model_path.with_suffix(".pt")
    if not model_path.exists():
        raise FileNotFoundError(f"no player detector yet ({model_path.name}): see docs/player_labelling.md")
    if model_path.suffix == ".onnx":
        from .onnx_yolo import OnnxYolo
        onnx = OnnxYolo(model_path, imgsz)

        def detect(frame):
            return [(onnx.names[k], c, b) for k, c, b in onnx(frame, conf)]
    else:
        from ultralytics import YOLO
        model = YOLO(str(model_path))

        def detect(frame):
            res = model(frame, imgsz=imgsz, conf=conf, verbose=False)[0]
            return [(model.names[int(k)], c, tuple(b)) for b, c, k in
                    zip(res.boxes.xyxy.tolist(), res.boxes.conf.tolist(), res.boxes.cls.tolist())]
    from .frames import FrameReader
    fr = FrameReader(str(path))
    out = []
    try:
        for t in sorted(times):
            frame = fr.at(float(t))
            if frame is None:
                continue
            h, w = frame.shape[:2]
            out.append({"t": float(t), "players": [
                (name, round(c, 3), x0 / w, y0 / h, x1 / w, y1 / h) for name, c, (x0, y0, x1, y1) in detect(frame)]})
    finally:
        fr.close()
    return out
