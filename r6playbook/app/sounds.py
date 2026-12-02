"""The app's key sounds: short, soft chimes made here (no sound files shipped).

winsound.Beep plays a hard-edged tone at full loudness. These are sine notes with a 5 ms
fade-in (no click) and a quick fall-off, like a small mallet on wood or glass, in a middle
register and at a volume the player sets (Settings > Hotkeys). Each sound is written once as
a WAV in the data folder and played asynchronously, so a key press never waits for it.
"""
from __future__ import annotations

import io
import math
import struct
import sys
import wave
from pathlib import Path

RATE = 44100
VERSION = 1                     # bump when the sounds change (new cached files)
DEFAULT_VOLUME = 35             # percent

# note frequencies
C5, E5, G5, A4, A5, C6, D4 = 523.25, 659.25, 783.99, 440.0, 880.0, 1046.5, 293.66
# kind -> notes as (frequency, start s, loudness 0-1, decay s)
SOUNDS = {
    "ok":      [(E5, 0.0, 1.0, 0.12)],                                        # a single soft tick
    "back":    [(A4, 0.0, 0.9, 0.14)],                                        # lower: taken back
    "attack":  [(C5, 0.0, 0.85, 0.10), (G5, 0.07, 1.0, 0.13)],                # rising
    "defense": [(G5, 0.0, 0.85, 0.10), (C5, 0.07, 1.0, 0.13)],                # falling
    "on":      [(C5, 0.0, 0.7, 0.10), (E5, 0.06, 0.8, 0.10), (G5, 0.12, 1.0, 0.16)],   # up: started
    "off":     [(G5, 0.0, 0.7, 0.10), (E5, 0.06, 0.8, 0.10), (C5, 0.12, 1.0, 0.16)],   # down: stopped / saved
    "error":   [(D4, 0.0, 0.9, 0.07), (D4, 0.13, 0.9, 0.07)],                 # two short low knocks
}


def gain(volume: int) -> float:
    """Volume percent -> peak amplitude (0-1). Ears hear loudness roughly logarithmically, so
    the slider's middle is about a quarter of full scale, and 100 % is still below clipping."""
    v = max(0, min(100, int(volume))) / 100
    return 0.7 * v ** 2


def samples(kind: str, volume: int = DEFAULT_VOLUME) -> list[float]:
    notes = SOUNDS.get(kind, SOUNDS["ok"])
    length = max(start + decay * 5 for _, start, _, decay in notes) + 0.01
    n = int(length * RATE)
    out = [0.0] * n
    attack = int(0.005 * RATE)
    for f, start, loud, decay in notes:
        i0 = int(start * RATE)
        for i in range(n - i0):
            t = i / RATE
            env = math.exp(-t / decay) * (i / attack if i < attack else 1.0)
            # the note, a quieter octave that dies faster (the mallet's brightness), a touch of 3x
            v = (math.sin(2 * math.pi * f * t)
                 + 0.18 * math.exp(-t / (decay / 3)) * math.sin(2 * math.pi * 2 * f * t)
                 + 0.05 * math.exp(-t / (decay / 4)) * math.sin(2 * math.pi * 3 * f * t))
            out[i0 + i] += loud * env * v
    peak = max(1e-9, max(abs(x) for x in out))
    g = gain(volume) / peak
    fade = int(0.008 * RATE)                       # the very end fades to exactly zero
    for i in range(fade):
        out[n - 1 - i] *= i / fade
    return [x * g for x in out]


def wav_bytes(kind: str, volume: int = DEFAULT_VOLUME) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, x)) * 32767))
                               for x in samples(kind, volume)))
    return buf.getvalue()


def sound_file(kind: str, volume: int, folder: Path | None = None) -> Path:
    if folder is None:
        from ..paths import data
        folder = data("sounds")
    kind = kind if kind in SOUNDS else "ok"
    p = Path(folder) / f"{kind}_{int(volume)}_v{VERSION}.wav"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(wav_bytes(kind, volume))
        tmp.replace(p)
    return p


def play(kind: str = "ok", volume: int = DEFAULT_VOLUME) -> None:
    """Play a sound without waiting for it. Volume 0: nothing."""
    if sys.platform != "win32" or int(volume) <= 0:
        return
    import winsound
    try:
        winsound.PlaySound(str(sound_file(kind, volume)),
                           winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except (RuntimeError, OSError):
        pass
