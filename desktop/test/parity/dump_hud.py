"""The HUD model's readings for test/parity/hud.test.ts on the frames of dump_frames.py: raw
detections and the reader fields (popups, killfeed, kf_boxes), into hud.json."""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import cv2
from r6playbook.hud_model import HudModel, readings
from r6playbook.killfeed import encode_boxes
from r6playbook.reader import killfeed_code
d_dir = Path(sys.argv[2])
m = HudModel()
print("device", m.device, file=sys.stderr)
out = {"names": m.names}
for fr in json.load(open(d_dir / "frames.json")):
    img = cv2.imread(str(d_dir / fr["file"]))
    dets = m.detect(img)
    r = readings(dets, img.shape[1], img.shape[0])
    out[fr["file"]] = {"dets": [[n, c, list(b)] for n, c, b in dets], "popups": r["popups"], "killfeed": killfeed_code(r["killfeed"]),
                       "kf_boxes": encode_boxes(r["killfeed_boxes"])}
json.dump(out, open(d_dir / "hud.json", "w"))
print(sum(len(v["dets"]) for k, v in out.items() if k != "names"), "detections")
