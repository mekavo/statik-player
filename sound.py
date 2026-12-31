"""Small, validated desktop-independent playback preferences."""

import json
import os
from pathlib import Path

import library

RATES = (0.75, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
BANDS = (60, 250, 1000, 4000, 12000)
PRESETS = {
    "Flat": (0, 0, 0, 0, 0),
    "Bass boost": (5, 2, 0, 0, 0),
    "Warm": (3, 2, 0, -1, -2),
    "Vocal clarity": (-3, -1, 2, 3, 0),
    "Bright": (-1, 0, 0, 2, 4),
    "Rock": (4, 1, -2, 2, 3),
}


class Sound:
    def __init__(self):
        self.path = (
            Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
            / "ytm-tui"
            / "sound.json"
        )
        self.rate = 1.0
        self.gains = PRESETS["Flat"]
        try:
            data = json.loads(self.path.read_text())
            if type(data.get("rate")) in (int, float) and data["rate"] in RATES:
                self.rate = float(data["rate"])
            values = data.get("gains")
            if (
                isinstance(values, list)
                and len(values) == len(BANDS)
                and all(type(n) is int and -6 <= n <= 6 for n in values)
            ):
                self.gains = tuple(values)
        except (OSError, ValueError, AttributeError):
            pass

    @property
    def preset(self):
        return next((k for k, v in PRESETS.items() if v == self.gains), "Custom")

    def save(self):
        library.write(self.path, {"rate": self.rate, "gains": self.gains})


def equalizer(gains):
    # Reserve headroom before boosting adjoining bands. Flat bypasses DSP.
    filters = []
    if max(gains) > 0:
        filters.append(f"volume=-{max(gains) + 1}dB")
    for freq, gain in zip(BANDS, gains, strict=True):
        if gain:
            filters.append(f"equalizer=f={freq}:t=q:w=1:g={gain}")
    return ",".join(filters)
