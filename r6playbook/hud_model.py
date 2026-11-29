"""The trained HUD detector (YOLO, tools/train_hud.py) as readings, for HUD elements only: the
player's own score pop-ups, death card, drone/camera bar, the round header's enemy roster,
the planted defuser and the kill feed. Nothing in the game world (see r6playbook.guard: that kind of
detection is recordings-only and lives in r6playbook.players).

    from r6playbook.hud_model import HudModel
    m = HudModel()                    # r6playbook/models/hud.onnx (r6playbook.onnx_yolo); GPU when there is one
    m.read(frame)                     # {'popups': [...], 'killfeed': [...], 'planted': bool, ...}

Each reading has the same shape as the reader's (r6playbook.reader), so it can replace one field
at a time where it's better (tools/eval_hud_model.py compares them).
"""
from __future__ import annotations

from pathlib import Path

MODEL = Path(__file__).parent / "models" / "hud.onnx"      # exported from hud.pt (r6playbook.onnx_yolo)
MODEL_PT = MODEL.with_suffix(".pt")                          # the trained one: needs Ultralytics + PyTorch
MIN_CONF = 0.35
SLOT_CONF = 0.2          # roster slots sit at fixed places: a weaker box there is still the slot
POPUP_LABEL = {"popup_kill": "Kill", "popup_headshot": "Head Shot", "popup_assist": "Assist",
               "popup_enemy_identified": "Enemy Identified", "popup_reinforced": "Reinforced",
               "popup_camera_destroyed": "Camera Destroyed", "popup_drone_destroyed": "Drone Destroyed",
               "popup_gadget_destroyed": "Gadget Destroyed", "popup_other": "Other"}
SLOT = {"enemy_unknown": "U", "enemy_known": "K", "enemy_dead": "D"}


class HudModel:
    def __init__(self, path: Path | str | None = None, device: str | None = None, imgsz: int = 1280):
        path = Path(path) if path else (MODEL if MODEL.exists() else MODEL_PT)
        if not path.exists():
            raise FileNotFoundError(f"no HUD model at {path}: train one with tools/train_hud.py")
        self.imgsz = imgsz
        if path.suffix == ".onnx":
            from .onnx_yolo import OnnxYolo
            self.onnx = OnnxYolo(path, imgsz)
            self.names, self.device = self.onnx.names, self.onnx.provider
        else:                          # the .pt, with Ultralytics (training machines)
            from ultralytics import YOLO
            self.onnx, self.model = None, YOLO(str(path))
            self.names = self.model.names
            if device is None:
                try:
                    import torch
                    device = "cuda:0" if torch.cuda.is_available() else "cpu"
                except ImportError:
                    device = "cpu"
            self.device = device
        # the first run on the GPU takes seconds (CUDA start-up): do it now, not on a real frame
        import numpy as np
        self.detect(np.zeros((720, 1280, 3), np.uint8))

    def detect(self, frame) -> list[tuple[str, float, tuple[int, int, int, int]]]:
        """[(class, confidence, (x0, y0, x1, y1))] in frame pixels."""
        if self.onnx is not None:
            return [(self.names[k], c, tuple(int(v) for v in b)) for k, c, b in self.onnx(frame, SLOT_CONF)
                    if c >= (SLOT_CONF if self.names[k] in SLOT else MIN_CONF)]
        res = self.model.predict(frame, imgsz=self.imgsz, conf=SLOT_CONF, device=self.device, verbose=False,
                                 half=self.device.startswith("cuda"))[0]
        out = []
        for b in res.boxes:
            name, conf = self.names[int(b.cls)], float(b.conf)
            if conf < (SLOT_CONF if name in SLOT else MIN_CONF):
                continue
            x0, y0, x1, y1 = (int(v) for v in b.xyxy[0].tolist())
            out.append((name, conf, (x0, y0, x1, y1)))
        return out

    def read(self, frame) -> dict:
        return readings(self.detect(frame), frame.shape[1], frame.shape[0])


def readings(dets, width: int, height: int | None = None) -> dict:
    """Detections -> reader-style fields. 'killfeed_boxes' (with the frame height) are the
    kill feed entries for tracking (r6playbook.killfeed): [side, conf, x0, y0, x1, y1] in fractions."""
    pops = sorted((d for d in dets if d[0] in POPUP_LABEL), key=lambda d: d[2][1])
    feed = sorted((d for d in dets if d[0].startswith("kf_")), key=lambda d: d[2][1])
    slots = sorted((d for d in dets if d[0] in SLOT), key=lambda d: d[2][0])
    # the enemy roster: the five slots right of centre, left to right (best box per slot)
    right = [d for d in slots if (d[2][0] + d[2][2]) / 2 > width / 2]
    roster = "".join(SLOT[d[0]] for d in _one_per_position(right, 5))
    return {"popups": "|".join(POPUP_LABEL[d[0]] for d in pops),
            "killfeed": [("enemy" if d[0] == "kf_enemy_died" else "ally") for d in feed],
            "planted": any(d[0] == "defuser_planted" for d in dets),
            "death_card": any(d[0] == "death_card" for d in dets),
            "drone_view": any(d[0] == "drone_bar" for d in dets),
            "enemies": roster if len(roster) == 5 else "",
            "killfeed_boxes": [["E" if d[0] == "kf_enemy_died" else "A", d[1], d[2][0] / width, d[2][1] / height,
                                d[2][2] / width, d[2][3] / height] for d in feed] if height else []}


def _one_per_position(dets, n):
    """Keep the most confident box where boxes overlap horizontally (one per roster slot)."""
    keep: list = []
    for d in sorted(dets, key=lambda d: -d[1]):
        cx = (d[2][0] + d[2][2]) / 2
        if all(abs(cx - (k[2][0] + k[2][2]) / 2) > (d[2][2] - d[2][0]) * 0.5 for k in keep):
            keep.append(d)
    return sorted(keep, key=lambda d: d[2][0])[:n]
