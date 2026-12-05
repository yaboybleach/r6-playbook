"""OCR results for test/parity/ocr.test.ts on the frames of dump_frames.py (argv[2]/frames.json):
each OCR reader's text, and the exact images given to tesseract (to tell a preprocessing difference
from a tesseract one). Writes ocr.json beside frames.json."""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import cv2
from r6playbook import detectors as d, ocr as ocrmod
from r6playbook.layout import load_layout
from r6playbook.lineup import LineupReader, ObjectiveReader
d_dir = Path(sys.argv[2])
frames = json.load(open(d_dir / "frames.json"))
calls = []
orig = ocrmod.ocr
def spy(img, psm=7, whitelist=None, cache=True):
    t = orig(img, psm, whitelist, cache=False)
    calls.append((img, psm, whitelist, t))
    return t
for mod in (ocrmod, d):
    mod.ocr = spy
import r6playbook.lineup as lu
lu.ocr = spy
out = {}
for fr in frames:
    img = cv2.imread(str(d_dir / fr["file"]))
    lay = load_layout(fr.get("layout") or "16x9")
    calls.clear()
    res = {"callout": d.read_callout(img, lay), "round_label": d.read_round_label(img, lay), "death": d.read_death(img, lay),
           "popups": d.read_popups(img, lay), "map_name": d.read_map_name(img, lay) or "",
           "versus": d.read_versus(img) if d.versus_present(img) else "",
           "lineup": LineupReader().read(img), "objective": ObjectiveReader().read(img)}
    imgs = []
    for k, (im, psm, wl, t) in enumerate(calls):
        name = f"{fr['file'][:-4]}_ocr{k}.png"
        cv2.imwrite(str(d_dir / name), im)
        imgs.append({"file": name, "psm": psm, "whitelist": wl, "text": t})
    out[fr["file"]] = {"res": res, "calls": imgs}
json.dump(out, open(d_dir / "ocr.json", "w"), indent=1)
print(len(out), "frames,", sum(len(v["calls"]) for v in out.values()), "tesseract calls")
