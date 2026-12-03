"""Thin wrapper around tesseract so the rest of the code works (minus OCR) when it's missing."""
from __future__ import annotations

import os
import shutil
import threading
from pathlib import Path

import cv2
import numpy as np

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None

_WIN_DEFAULT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def _find_tesseract() -> str | None:
    if pytesseract is None:
        return None
    bundled = Path(__file__).resolve().parent / "bin" / "tesseract" / "tesseract.exe"   # the installed app's copy
    for cand in (os.environ.get("TESSERACT_CMD"), str(bundled), shutil.which("tesseract"), _WIN_DEFAULT):
        if cand and (os.path.exists(cand) or shutil.which(cand)):
            pytesseract.pytesseract.tesseract_cmd = cand
            return cand
    return None


TESSERACT = _find_tesseract()
# The installed app ships only tesseract's English data: tesserocr (below) reads in-process with
# its own copy of the library, so the tesseract program and its ~54 DLLs aren't needed.
BUNDLED_TESSDATA = Path(__file__).resolve().parent / "bin" / "tesseract" / "tessdata"

# tesserocr runs tesseract inside this process: no program started per read (~0.13 s each).
# It uses the installed tesseract's language data; R6PLAYBOOK_OCR=program goes back to the program.
_api = threading.local()


def _tessdata() -> str | None:
    """The English data: the app's own copy, else the installed tesseract's."""
    for d in (BUNDLED_TESSDATA, Path(TESSERACT).resolve().parent / "tessdata" if TESSERACT else None):
        if d is not None and (d / "eng.traineddata").exists():
            return str(d)
    return None


try:
    if os.environ.get("R6PLAYBOOK_OCR") == "program" or not _tessdata():
        raise ImportError
    import tesserocr
except ImportError:
    tesserocr = None
IN_PROCESS = tesserocr is not None
AVAILABLE = IN_PROCESS or TESSERACT is not None


def _read_in_process(img, psm: int, whitelist: str | None) -> str:
    from PIL import Image
    apis = getattr(_api, "apis", None)
    if apis is None:
        apis = _api.apis = {}
    key = (psm, whitelist)
    api = apis.get(key)
    if api is None:
        api = apis[key] = tesserocr.PyTessBaseAPI(path=_tessdata(), lang="eng", psm=psm)
        if whitelist:
            api.SetVariable("tessedit_char_whitelist", whitelist)
    pil = Image.fromarray(img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    api.SetImage(pil)
    return api.GetUTF8Text()


# Each tesseract call starts a program (~0.13 s, whatever the image). An image identical to one
# read moments ago gets that read again instead of a new run. Only identical: tesseract can read
# two near-identical images differently ("2F Attic" / "oa Attic"), and a cache mustn't change results.
CACHE_N = 48             # recent reads kept
STATS = {"runs": 0, "reused": 0}
_recent: list = []       # [(key, image, text)], newest last
_lock = threading.Lock()


def _cached(key, img):
    for i in range(len(_recent) - 1, -1, -1):
        k, im, text = _recent[i]
        if k != key:
            continue
        if np.array_equal(im, img):
            return text
    return None


def ocr(img, psm: int = 7, whitelist: str | None = None, cache: bool = True) -> str:
    """Run tesseract on a prepared (dark text on light) image. Returns '' without tesseract."""
    if not AVAILABLE:
        return ""
    key = (psm, whitelist, img.shape, img.dtype.str)
    if cache:
        with _lock:
            hit = _cached(key, img)
        if hit is not None:
            STATS["reused"] += 1
            return hit
    if IN_PROCESS:
        text = _read_in_process(img, psm, whitelist).strip()
    else:
        cfg = f"--psm {psm}"
        if whitelist:
            cfg += f" -c tessedit_char_whitelist={whitelist}"
        text = pytesseract.image_to_string(img, config=cfg).strip()
    STATS["runs"] += 1
    if cache:
        with _lock:
            _recent.append((key, img.copy(), text))
            del _recent[:-CACHE_N]
    return text


def prep(img, scale: int = 4, thresh: int | None = None):
    """Grayscale, upscale, binarise, and make sure text is dark on a light background."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if thresh is None:
        _, g = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    else:
        _, g = cv2.threshold(g, thresh, 255, cv2.THRESH_BINARY)
    if g.mean() < 127:
        g = 255 - g
    return cv2.copyMakeBorder(g, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
