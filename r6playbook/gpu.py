"""Is the graphics card doing its part? (Settings > General > Graphics card)

Two parts of a scan can use the GPU, and each quietly falls back to the CPU when it can't:
- the HUD model (onnxruntime: DirectML on any Windows card, or CUDA). Without a GPU the app
  doesn't use the model at all and the OCR readers do the work: slower and less accurate.
- voice transcription (faster-whisper: CUDA, so NVIDIA cards only). On the CPU it's slower.
Video decoding stays on the CPU on purpose: measured on a 1080p recording, the CPU decodes at
24x real time and the card's decoders at 7-11x, because every frame has to be copied back.

The check loads the model, so it runs in its own process (`r6playbook gpu-check`), not in the
app's tray process, and its answer is kept in <data>/gpu.json until the app's version changes.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from . import __version__


def adapter_name() -> str | None:
    try:
        from .capture import displays
        outs = displays.outputs()
        return outs[0].adapter if outs else None
    except Exception:                   # noqa: BLE001
        return None


def check() -> dict:
    """What each part runs on, here and now."""
    out = {"version": __version__, "checked": time.strftime("%Y-%m-%dT%H:%M:%S"), "adapter": adapter_name(),
           "hud": {"provider": None, "gpu": False, "error": None},
           "voice": {"device": None, "gpu": False, "error": None},
           "decode": "cpu"}
    try:
        import onnxruntime as ort
        out["hud"]["available"] = ort.get_available_providers()
        from .hud_model import HudModel
        m = HudModel()
        out["hud"]["provider"] = m.device
        out["hud"]["gpu"] = m.device not in ("CPUExecutionProvider", "cpu")
    except Exception as e:              # noqa: BLE001
        out["hud"]["error"] = f"{type(e).__name__}: {e}"[:300]
    try:
        from .audio import _cuda_dlls
        _cuda_dlls()
        import ctranslate2
        n = ctranslate2.get_cuda_device_count()
        out["voice"]["device"] = "cuda" if n > 0 else "cpu"
        out["voice"]["gpu"] = n > 0
    except Exception as e:              # noqa: BLE001
        out["voice"]["error"] = f"{type(e).__name__}: {e}"[:300]
    return out


def summary(c: dict | None) -> list[dict]:
    """[{"part", "ok", "text"}] for the page."""
    if not c:
        return []
    hud, voice = c.get("hud") or {}, c.get("voice") or {}
    prov = {"DmlExecutionProvider": "DirectML", "CUDAExecutionProvider": "CUDA"}.get(hud.get("provider"), hud.get("provider"))
    rows = []
    if hud.get("gpu"):
        rows.append({"part": "HUD reading", "ok": True, "text": f"on the graphics card ({prov})"})
    elif hud.get("error"):
        rows.append({"part": "HUD reading", "ok": False,
                     "text": "the HUD model couldn't start, so scans read the HUD with text recognition only "
                             f"(slower, less accurate). {hud['error']}"})
    else:
        rows.append({"part": "HUD reading", "ok": False,
                     "text": "no graphics card the model can use (DirectML or CUDA): scans read the HUD with text "
                             "recognition only, which is slower and less accurate. Updating the graphics driver may help."})
    if voice.get("gpu"):
        rows.append({"part": "Voice", "ok": True, "text": "transcribed on the graphics card (CUDA)"})
    else:
        rows.append({"part": "Voice", "ok": None,
                     "text": "transcribed on the CPU: it works, a scan's listening step just takes longer "
                             "(the GPU needs an NVIDIA card)."})
    rows.append({"part": "Video", "ok": True, "text": "decoded on the CPU, ahead of the HUD reading (faster than the "
                                                     "card's decoder here, which has to copy every frame back)"})
    return rows


def load(path: Path) -> dict | None:
    try:
        c = json.loads(Path(path).read_text(encoding="utf-8"))
        return c if isinstance(c, dict) else None
    except (OSError, ValueError):
        return None


def save(path: Path, c: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(c, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def stale(c: dict | None) -> bool:
    return not c or c.get("version") != __version__


def start_check(path: Path) -> subprocess.Popen:
    """`r6playbook gpu-check --out path` in the background (no window)."""
    from .paths import cli_cmd
    return subprocess.Popen(cli_cmd("gpu-check", "--out", str(path)), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
