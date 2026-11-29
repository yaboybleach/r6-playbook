"""YOLO detection with onnxruntime, so the app doesn't need PyTorch or Ultralytics (about 3 GB).

The models are trained with Ultralytics (tools/train_hud.py) and exported once:
    YOLO("hud.pt").export(format="onnx", imgsz=1280, dynamic=True, simplify=True, opset=17)
This does what Ultralytics' predict does for a detection model, the same way:
  - letterbox: scale the frame to fit imgsz, pad to a multiple of 32 with grey (114), RGB, 0-1
  - the output is (1, 4 + classes, boxes): centre x, centre y, width, height, then a score per class
  - a box's class is its best score; boxes under the confidence go; overlapping boxes of the same
    class are merged (NMS at IoU 0.7), at most 300
  - boxes go back to frame pixels
tests/test_onnx_yolo.py checks it against Ultralytics on real frames.

GPU: DirectML (any Windows GPU) or CUDA when onnxruntime has them, else the CPU.
"""
from __future__ import annotations

import ast
from pathlib import Path

import cv2
import numpy as np

IOU = 0.7
MAX_DET = 300
STRIDE = 32


class OnnxYolo:
    def __init__(self, path: Path | str, imgsz: int = 1280, providers: list[str] | None = None):
        import onnxruntime as ort
        avail = ort.get_available_providers()
        want = providers or [p for p in ("CUDAExecutionProvider", "DmlExecutionProvider") if p in avail] + ["CPUExecutionProvider"]
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        self.session = ort.InferenceSession(str(path), opts, providers=want)
        self.provider = self.session.get_providers()[0]
        meta = self.session.get_modelmeta().custom_metadata_map
        self.names = {int(k): v for k, v in ast.literal_eval(meta.get("names", "{}")).items()}
        self.imgsz = imgsz
        self.input = self.session.get_inputs()[0].name

    def letterbox(self, frame):
        """(image, scale, (pad x, pad y)) as Ultralytics' LetterBox(auto=True) makes it."""
        h, w = frame.shape[:2]
        r = min(self.imgsz / h, self.imgsz / w)
        nw, nh = int(round(w * r)), int(round(h * r))
        dw, dh = (self.imgsz - nw) % STRIDE / 2, (self.imgsz - nh) % STRIDE / 2
        img = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR) if (nw, nh) != (w, h) else frame
        top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
        left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
        img = cv2.copyMakeBorder(img, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))
        return img, r, (left, top)

    def __call__(self, frame, conf: float = 0.25) -> list[tuple[int, float, tuple[float, float, float, float]]]:
        """[(class id, confidence, (x0, y0, x1, y1))] in frame pixels, best first."""
        img, r, (px, py) = self.letterbox(frame)
        x = img[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        out = self.session.run(None, {self.input: np.ascontiguousarray(x)})[0][0]      # (4 + nc, n)
        scores = out[4:]
        cls = scores.argmax(0)
        best = scores[cls, np.arange(scores.shape[1])]
        keep = best > conf
        if not keep.any():
            return []
        cx, cy, bw, bh = out[:4, keep]
        cls, best = cls[keep], best[keep]
        boxes = np.stack([cx - bw / 2, cy - bh / 2, bw, bh], 1)
        idx = cv2.dnn.NMSBoxesBatched(boxes.tolist(), best.tolist(), cls.tolist(), conf, IOU, top_k=MAX_DET)
        idx = np.array(idx).reshape(-1)
        h, w = frame.shape[:2]
        dets = []
        for i in idx[np.argsort(-best[idx])][:MAX_DET]:
            x0, y0, bw_, bh_ = boxes[i]
            x0, y0 = (x0 - px) / r, (y0 - py) / r
            x1, y1 = x0 + bw_ / r, y0 + bh_ / r
            dets.append((int(cls[i]), float(best[i]),
                         (min(max(x0, 0), w), min(max(y0, 0), h), min(max(x1, 0), w), min(max(y1, 0), h))))
        return dets
