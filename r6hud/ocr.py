"""Thin wrapper around tesseract so the rest of the code works (minus OCR) when it's missing."""
from __future__ import annotations

import os
import shutil

import cv2

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None

_WIN_DEFAULT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def _find_tesseract() -> str | None:
    if pytesseract is None:
        return None
    for cand in (os.environ.get("TESSERACT_CMD"), shutil.which("tesseract"), _WIN_DEFAULT):
        if cand and (os.path.exists(cand) or shutil.which(cand)):
            pytesseract.pytesseract.tesseract_cmd = cand
            return cand
    return None


TESSERACT = _find_tesseract()
AVAILABLE = TESSERACT is not None


def ocr(img, psm: int = 7, whitelist: str | None = None) -> str:
    """Run tesseract on a prepared (dark text on light) image. Returns '' without tesseract."""
    if not AVAILABLE:
        return ""
    cfg = f"--psm {psm}"
    if whitelist:
        cfg += f" -c tessedit_char_whitelist={whitelist}"
    return pytesseract.image_to_string(img, config=cfg).strip()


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
