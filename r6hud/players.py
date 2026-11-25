"""Players in the game view (operators, enemies holding angles or running): post-match review of
recordings only. Blocked in live mode by r6hud.guard; see there for why.

Not built yet: the detection model comes after the HUD model. Everything here goes through
detect_in_recording(), whose first line is the guard.
"""
from __future__ import annotations

from .guard import require_recording


def detect_in_recording(video, **options):
    """Players seen in a recording, frame by frame. The only entry point: it takes a recording
    file and refuses in a live process."""
    path = require_recording(video)
    raise NotImplementedError(f"player detection isn't trained yet ({path.name})")
