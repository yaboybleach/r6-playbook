"""Frame pairs 0.1 s apart and the Python motion estimate for each (test/parity/motion.test.ts):
for frames of dump_frames.py with the round clock, the frame 0.1 s later is saved beside it."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import cv2
from r6playbook.app.service import Service
from r6playbook.frames import FrameReader
from r6playbook.layout import load_layout
from r6playbook.motion import estimate, tracked_points
d_dir = Path(sys.argv[2])
frames = [f for f in json.load(open(d_dir / "frames.json")) if f["res"].get("clock_s") is not None]
videos = {str(m["id"]): m["video"] for m in Service()._history_matches() if m["video"]}
out = {}
for fr in frames[:80]:
    mid, t = fr["file"].split("_")[0], float(fr["file"].split("_")[1][:-4])
    v = videos.get(mid)
    if not v or not os.path.exists(v):
        continue
    with FrameReader(v) as r:
        a = r.at(t)
        a = None if a is None else a.copy()
        b = r.at(t + 0.1)
    if a is None or b is None:
        continue
    lay = load_layout(fr.get("layout") or "16x9")
    name = fr["file"][:-4] + "_b.png"
    cv2.imwrite(str(d_dir / name), b)
    m = estimate(a, b, lay)
    tp = tracked_points(a, b, lay)
    import numpy as np
    from r6playbook.motion import _small, _mask
    sa = _small(a)
    p0 = cv2.goodFeaturesToTrack(sa, maxCorners=200, qualityLevel=0.01, minDistance=6, mask=_mask(sa.shape, lay, a.shape[1], a.shape[0]))
    out[fr["file"]] = {"b": name, **m.as_dict(), "tracked": 0 if tp is None else len(tp[0]),
                       "corners": [] if p0 is None else p0.reshape(-1, 2).tolist()}
json.dump(out, open(d_dir / "motion.json", "w"))
from collections import Counter
print(len(out), "pairs", Counter(v["motion"] for v in out.values()))
