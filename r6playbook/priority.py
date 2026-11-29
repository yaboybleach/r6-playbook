"""Heavy jobs run at low priority, so the game (and anything else you're doing) comes first:
Windows gives an idle / below-normal process only the CPU time nothing else wants. Child
processes (video decoding, PyTorch data workers) inherit it. Never applied to `r6playbook live`,
which has to keep up with the screen and is light anyway."""
from __future__ import annotations

import sys


def lower(level: str = "below_normal") -> bool:
    """Lower this process's priority: 'below_normal' (scans, listening) or 'idle' (training,
    dataset building). Returns False when it couldn't (non-Windows, psutil missing)."""
    try:
        import psutil
        p = psutil.Process()
        if sys.platform == "win32":
            p.nice(psutil.IDLE_PRIORITY_CLASS if level == "idle" else psutil.BELOW_NORMAL_PRIORITY_CLASS)
        else:
            p.nice(19 if level == "idle" else 10)
        return True
    except Exception:
        return False
