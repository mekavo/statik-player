"""A sample-driven stereo meter. All timing comes from incoming audio events."""

from collections import deque
from functools import lru_cache
from time import monotonic

from rich.text import Text
from textual.color import Color
from textual.widgets import Static

from desktop import Power
from palette import hex_color, mix


def getrgb(value):
    return Color.parse(value).rgb


STEPS = "·▁▂▃▄▅▆▇█"
MODES = ("Stereo wave", "Stereo levels", "Level history", "Spectrum", "Meter off")


@lru_cache(maxsize=8)
def color_ramp(accent, detail, count):
    start, end = getrgb(accent), getrgb(detail)
    return tuple(
        hex_color(mix(start, end, (i / count) ** 2)) for i in range(1, count + 1)
    )


# Each Braille cell contributes four vertical dots. Keep a column of
# space between samples, with a shared baseline between the two banks.
@lru_cache(maxsize=7)
def wave_column(height):
    if not height:
        return " · "
    dots = (1, 2, 4, 64)
    return "".join(
        chr(
            0x2800
            + sum(
                dots[y % 4] for y in range(row, row + 4) if 6 - height <= y < 6 + height
            )
        )
        for row in (0, 4, 8)
    )


@lru_cache(maxsize=16)
def wave_colors(accent, detail, muted, count):
    start, end = getrgb(accent), getrgb(muted)
    return (detail,) + tuple(
        hex_color(mix(start, end, (i / count) ** 1.6)) for i in range(1, count)
    )


def stereo_wave(samples, width, accent, detail, muted):
    count = width // 2
    colors = wave_colors(accent, detail, muted, count)
    columns = []
    for side in range(2):
        if side and width % 2:
            columns.append((" │ ", muted))
        for age in range(count) if side else reversed(range(count)):
            height = samples[age][side]
            columns.append((wave_column(height), colors[age] if height else muted))
    line = Text(no_wrap=True)
    for row in range(3):
        if row:
            line.append("\n")
        for glyph, style in columns:
            line.append(glyph[row], style)
    return line


class Envelope:
    def __init__(self):
        self.level = self.peak = self.hold_until = 0.0

    def push(self, value, now, elapsed):
        # Catch transients immediately. Decay in real time even at reduced FPS.
        self.level = max(value, self.level - elapsed * 14)
        if value >= self.peak:
            self.peak = value
            self.hold_until = now + 0.30
        else:
            decay = min(elapsed, max(0, now - self.hold_until))
            self.peak = max(self.level, self.peak - decay * 9)


class AudioMeter(Static):
    def __init__(self):
        super().__init__(id="meter", markup=False)
        self.power = Power()
        self.card_users = 0
        self.mode = MODES[0]
        self.frame = None
        self.reset()
        self.update_tooltip()

    def reset(self):
        self.card_levels = ()
        self.bands = (0, 0, 0)
        self.channels = (Envelope(), Envelope())
        self.history = deque([0] * 17, maxlen=17)
        self.wave = deque([(0, 0)] * 18, maxlen=18)
        self.last = None

    def update_tooltip(self):
        self.tooltip = f"{self.mode}  •  Click or press v to change display"

    def cycle(self):
        self.mode = MODES[(MODES.index(self.mode) + 1) % len(MODES)]
        self.sync_power()
        self.update_tooltip()
        self.reset()
        self.paint_meter()

    def on_click(self, event):
        if event.button == 1:
            event.stop()
            self.cycle()

    def on_resize(self):
        self.paint_meter()

    def sync_power(self):
        enabled = self.mode != "Meter off" and (
            self.card_users > 0 or self.app.app_focus or not self.power.on_battery()
        )
        self.app.player.configure_filters(
            spectrum=self.mode == "Spectrum"
            or bool(self.card_users and not self.app.app_focus),
            enabled=enabled,
        )

    def interval(self):
        if self.mode == "Meter off":
            return None
        battery = self.power.on_battery()
        if self.card_users and not self.app.app_focus:
            return 1 / 16
        if not self.app.app_focus:
            return None if battery else 0.10
        if battery:
            return 1 / 20 if self.mode == "Stereo wave" else 1 / 15
        return 1 / 30 if self.mode == "Stereo wave" else 1 / 24

    def sample(self, levels):
        if self.mode == "Meter off":
            return
        if self.card_users:
            if len(levels) == 3:
                self.card_levels = tuple(round(x) for x in levels)
            else:
                self.card_levels = (*self.card_levels[-11:], round(max(levels)))
        now = monotonic()
        elapsed = now - self.last if self.last is not None else 0
        self.last = now
        if self.mode == "Spectrum":
            if len(levels) != 3:
                return
            self.bands = tuple(round(x * 4) for x in levels)
        elif len(levels) != 2:
            return
        elif self.mode == "Stereo wave":
            # Expand the upper part of the dB scale for compressed music.
            self.wave.appendleft(tuple(round(6 * (value / 8) ** 2) for value in levels))
        elif self.mode == "Level history":
            self.history.append(round(max(levels)))
        else:
            for channel, value in zip(self.channels, levels):
                channel.push(value, now, elapsed)
        self.paint_meter()

    def paint_meter(self):
        width = min(
            37 if self.mode in ("Stereo wave", "Spectrum") else 17, self.size.width
        )
        if not width:
            return
        colors = self.app.colors
        accent, detail, muted = (
            colors["cover-" + key] for key in ("accent", "detail", "scroll")
        )
        banks = tuple((round(c.level * 4), round(c.peak)) for c in self.channels)
        frame = (
            self.mode,
            width,
            self.bands,
            banks,
            tuple(self.history),
            tuple(self.wave),
            accent,
            detail,
            muted,
        )
        if self.frame == frame:
            return
        self.frame = frame
        if self.mode == "Stereo wave":
            self.update(stereo_wave(self.wave, width, accent, detail, muted))
            return
        line = Text(no_wrap=True)
        if self.mode == "Spectrum":
            labels = ("LOW ", "MID ", "HI  ") if width >= 12 else ("L", "M", "H")
            for i, band in enumerate(self.bands):
                if i:
                    line.append("\n")
                line.append(labels[i], detail)
                count = width - len(labels[i])
                cells = round(count * band / 32)
                line.append("━" * cells, accent)
                line.append("·" * (count - cells), muted)
        elif self.mode == "Meter off":
            line.append("Off · v"[:width].center(width), detail)
        elif self.mode == "Level history":
            for age in reversed(range(width)):
                level = self.history[-1 - age]
                style = muted if not level else detail if age == 0 else accent
                if age > width // 2:
                    style = "dim " + style
                line.append(STEPS[level], style)
        else:
            count = width // 2
            ramp = color_ramp(accent, detail, count)
            for side, (level, peak) in enumerate(banks):
                if side and width % 2:
                    line.append("│", muted)
                for i in range(count) if side else reversed(range(count)):
                    fill = min(4, max(0, round(level * count / 8) - 4 * i))
                    if fill:
                        line.append("·▂▄▆█"[fill], ramp[i])
                    elif i + 1 == round(peak * count / 8):
                        line.append("┃", "bold " + detail)
                    else:
                        line.append("·", muted)
        self.update(line)
