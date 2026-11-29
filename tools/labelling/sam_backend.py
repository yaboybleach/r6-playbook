"""One-click outlines for Label Studio: a local ML backend that runs Segment Anything (SAM 2.1)
on the GPU and answers with a polygon (docs/scene_labelling.md).

    .venv\\Scripts\\python tools\\labelling\\sam_backend.py            # http://127.0.0.1:9090

In Label Studio: Settings > Model > Connect Model, URL http://127.0.0.1:9090, and turn on
"Interactive preannotations". In the labelling screen, turn on Auto-Annotation, pick a label
under "click" (or "box"), and click the object. Alt+click adds a negative point (not this part).
The outline comes back as a normal polygon of that label, which you can then edit. In the
player project (player_label_config.xml, click tool "pclick") the answer is a box instead.

Everything stays on this PC: it listens on localhost only and reads frames from the project
folder (the same paths Label Studio serves with local files). The weights (sam2.1_b.pt,
about 160 MB) download on the first run. Uses only the standard library plus ultralytics, so
it runs in r6playbook's own .venv. Recordings only, never the live screen (r6playbook.guard).
"""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
MODEL_NAME = "sam2.1_b.pt"
EPSILON = 0.002          # polygon simplification, as a share of the outline's length
WORK_W = 1280            # SAM runs on the frame at this width (outlines are in percent anyway)
MIN_AREA = 0.0005       # ignore mask pieces smaller than this share of the frame

_model = None
_cache: dict = {}        # image path -> image (the last few)


def model():
    global _model
    if _model is None:
        from ultralytics import SAM
        _model = SAM(str(ROOT / "r6playbook" / "models" / MODEL_NAME) if (ROOT / "r6playbook" / "models" / MODEL_NAME).exists()
                     else MODEL_NAME)
    return _model


def image_path(url: str) -> Path:
    """Label Studio's '/data/local-files/?d=datasets/scene/...' -> the file in the project."""
    q = parse_qs(urlparse(url).query)
    rel = unquote(q["d"][0]) if "d" in q else unquote(urlparse(url).path).lstrip("/")
    p = (ROOT / rel).resolve()
    if ROOT.resolve() not in p.parents:
        raise ValueError(f"outside the project: {url}")
    return p


def load(p: Path):
    if p not in _cache:
        if len(_cache) > 8:
            _cache.clear()
        img = cv2.imread(str(p))
        if img is None:
            raise FileNotFoundError(p)
        _cache[p] = img
    return _cache[p]


def mask_to_polygons(mask: np.ndarray) -> list[list[list[float]]]:
    """Outer contours of a mask as polygons in percent of the image (Label Studio's units)."""
    h, w = mask.shape
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in sorted(contours, key=cv2.contourArea, reverse=True):
        if cv2.contourArea(c) < MIN_AREA * h * w:
            continue
        c = cv2.approxPolyDP(c, EPSILON * cv2.arcLength(c, True), True)
        if len(c) >= 3:
            out.append([[round(float(x) * 100 / w, 3), round(float(y) * 100 / h, 3)] for x, y in c[:, 0]])
    return out


BOX_PROMPTS = ("pclick",)   # click tools whose answer is a box (players), not an outline (scene)


def prompts(context: dict):
    """(label, points [[x, y]], point labels [1/0], box or None, want a box?) from the clicks."""
    pts, lab, box, label, as_box = [], [], None, None, False
    for r in context.get("result", []):
        v = r.get("value", {})
        as_box = as_box or r.get("from_name") in BOX_PROMPTS
        W, H = r.get("original_width"), r.get("original_height")
        if r.get("type") == "keypointlabels":
            pts.append([v["x"] * W / 100, v["y"] * H / 100])
            lab.append(0 if r.get("is_positive") is False else 1)
            label = label or (v.get("keypointlabels") or [None])[0]
        elif r.get("type") == "rectanglelabels":
            box = [v["x"] * W / 100, v["y"] * H / 100, (v["x"] + v["width"]) * W / 100, (v["y"] + v["height"]) * H / 100]
            label = (v.get("rectanglelabels") or [label])[0]
    return label, pts, lab, box, as_box


def predict(task: dict, context: dict) -> dict:
    label, pts, lab, box, as_box = prompts(context or {})
    if not label or (not pts and box is None):
        return {"result": [], "score": 0}
    img = load(image_path(task["data"]["image"]))
    h, w = img.shape[:2]
    # SAM gets the frame at WORK size, so its mask and the clicks share one grid (ultralytics
    # reported 1080p frames as 720p and the outlines landed in the wrong place)
    s = WORK_W / w
    small = cv2.resize(img, (WORK_W, round(h * s)), interpolation=cv2.INTER_AREA) if s != 1 else img
    kw = {}
    if box is not None:
        kw["bboxes"] = [[v * s for v in box]]
    if pts:
        kw["points"], kw["labels"] = [[[x * s, y * s] for x, y in pts]], [lab]
    res = model()(small, verbose=False, **kw)[0]
    if res.masks is None:
        return {"result": [], "score": 0}
    mask = res.masks.data[0].cpu().numpy() > 0.5
    if mask.shape != small.shape[:2]:
        mask = cv2.resize(mask.astype(np.uint8), small.shape[1::-1], interpolation=cv2.INTER_NEAREST) > 0
    if as_box:                              # players: the mask's bounding box
        ys, xs = np.nonzero(mask)
        if not len(xs):
            return {"result": [], "score": 0}
        H, W = mask.shape
        x0, x1, y0, y1 = xs.min() / W * 100, (xs.max() + 1) / W * 100, ys.min() / H * 100, (ys.max() + 1) / H * 100
        return {"result": [{"from_name": "label", "to_name": "image", "type": "rectanglelabels",
                            "original_width": w, "original_height": h, "image_rotation": 0,
                            "value": {"x": round(x0, 3), "y": round(y0, 3), "width": round(x1 - x0, 3),
                                      "height": round(y1 - y0, 3), "rotation": 0, "rectanglelabels": [label]}}],
                "score": 1.0, "model_version": MODEL_NAME}
    result = [{"from_name": "label", "to_name": "image", "type": "polygonlabels",
               "original_width": w, "original_height": h, "image_rotation": 0,
               "value": {"points": poly, "polygonlabels": [label], "closed": True}}
              for poly in mask_to_polygons(mask)]
    return {"result": result, "score": 1.0, "model_version": MODEL_NAME}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.rstrip("/") in ("", "/health"):
            return self._send(200, {"status": "UP", "model_class": "SAM", "model_version": MODEL_NAME})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        path = self.path.rstrip("/")
        try:
            if path == "/setup":
                return self._send(200, {"model_version": MODEL_NAME})
            if path == "/predict":
                ctx = (body.get("params") or {}).get("context") or {}
                return self._send(200, {"results": [predict(t, ctx) for t in body.get("tasks", [])],
                                        "model_version": MODEL_NAME})
            if path in ("/webhook", "/train"):
                return self._send(201, {})
        except Exception as e:      # noqa: BLE001 (answer Label Studio instead of hanging up)
            print(f"error: {e!r}", file=sys.stderr)
            return self._send(500, {"error": str(e)})
        self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9090)
    a = ap.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from r6playbook.priority import lower
    lower("below_normal")
    print("loading SAM ...", flush=True)
    m = model()
    m(np.zeros((64, 64, 3), np.uint8), points=[[32, 32]], labels=[1], verbose=False)     # warm-up
    print(f"SAM backend ready on http://localhost:{a.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
