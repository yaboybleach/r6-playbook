import io
import wave

from r6playbook.app import sounds


def test_sounds_are_soft_and_click_free():
    for kind in sounds.SOUNDS:
        s = sounds.samples(kind, 35)
        peak = max(abs(x) for x in s)
        assert abs(peak - sounds.gain(35)) < 1e-6 and peak < 0.1      # quiet at the default
        assert abs(s[0]) < 1e-3 and abs(s[-1]) < 1e-6                 # starts and ends at zero: no click
        assert len(s) / sounds.RATE < 1.0                              # short
    assert sounds.gain(100) <= 0.7 and sounds.gain(0) == 0
    assert sounds.gain(50) < sounds.gain(100) / 2                      # the slider follows the ear


def test_sound_files_are_valid_wavs_cached_per_volume(tmp_path):
    p = sounds.sound_file("on", 40, tmp_path)
    with wave.open(io.BytesIO(p.read_bytes())) as w:
        assert w.getframerate() == sounds.RATE and w.getnchannels() == 1 and w.getnframes() > 1000
    assert sounds.sound_file("on", 40, tmp_path) == p
    assert set(sounds.SOUNDS) == {"on", "off", "error"}
    sounds.play("on", 0)                                               # volume 0: nothing, no error
    sounds.play("ok", 50)                                              # a play called: silent
