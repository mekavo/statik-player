"""Turn the grooves under the stationary tonearm of the Technics dot map."""

import math
from pathlib import Path
from time import monotonic

from textual.containers import Container

from cover_widget import CoverImage, get_cell_size
from pixels import Pixels, logo

LOGO = Path(__file__).parent / "assets" / "STATIK.png"
LOGO_RATIO = 851 / 522
DURATION = 1.8
FRAMES = 45


class Record:
    def __init__(self):
        self.image = logo(LOGO)
        self.dots = []
        # The spindle is at (338, 146). Rotate in the plane of the record,
        # then project back to the camera angle and sample the fixed dot grid.
        for y in range(2, 21):
            for x in range(12, 87):
                px = round((x + 1) * 19.31329126 * 0.35)
                py = round((y + 0.6) * 36.43716357 * 0.35)
                u, v = (px - 338) / 244, (py - 146) / 116
                radius = math.hypot(u, v)
                if not 0.39 < radius < 0.94 or (
                    px > 437 and abs(py - (598 - 0.84 * px)) < 25
                ):
                    continue
                self.dots.append((px, py, radius, math.atan2(v, u)))

    def frame(self, index):
        if not self.image or index % FRAMES == 0:
            return self.image
        angle = math.tau * index / FRAMES
        frame = bytearray(self.image.data)

        def dot(x, y, r, color):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if dx * dx + dy * dy <= r * r:
                        i = ((y + dy) * self.image.width + x + dx) * 3
                        frame[i : i + 3] = color

        for x, y, radius, theta in self.dots:
            # Two unequal bands of reflected light move across the grooves.
            phase = theta - angle + 0.35 * radius
            strength = (
                max(0, math.cos(phase)) ** 44 + 0.52 * max(0, -math.cos(phase)) ** 55
            )
            if strength > 0.08:
                value = round(72 + strength * 157)
                r = 2 if strength > 0.6 else 1
                dot(x, y, r, bytes([value]) * 3)
        # Registration mark on the rotating paper label.
        for offset in (0, 0.14, 0.28):
            x = round(338 + 60 * math.cos(angle + offset))
            y = round(146 + 28 * math.sin(angle + offset))
            dot(x, y, 3, bytes.fromhex("dd595f"))
        return Pixels(*self.image.size, bytes(frame))


class Startup(Container):
    DEFAULT_CSS = """
    Startup {position:absolute; layer:splash; width:100%; height:100%; background:#161616; align:center middle;}
    #turntable {width:1; height:auto;}
    """

    def compose(self):
        yield CoverImage(LOGO, id="turntable")

    def on_mount(self):
        self.initial_size = None
        self.record = Record()
        self.started = monotonic()
        self.tick = self.set_interval(DURATION / FRAMES, self.spin)

    def on_resize(self, event):
        if self.record is None:
            return
        # Foot can grow from the bar animation's tiny initial rectangle.
        # Never rescale an active graphics layer over the newly laid-out UI.
        if (
            event.size.width < 40
            or event.size.height < 12
            or (self.initial_size is not None and event.size != self.initial_size)
        ):
            self.finish()
            return
        self.initial_size = event.size
        cell = get_cell_size()
        self.query_one("#turntable").styles.width = max(
            1,
            min(
                event.size.width - 2,
                100,
                int((event.size.height - 1) * cell.height * LOGO_RATIO / cell.width),
            ),
        )

    def spin(self):
        if self.record is None or self.initial_size is None:
            return
        phase = (monotonic() - self.started) / DURATION
        if phase >= 1:
            self.finish()
        elif self.app.app_focus:
            self.query_one("#turntable").image = self.record.frame(int(phase * FRAMES))

    def finish(self):
        if self.app.splash is not self:
            return
        if hasattr(self, "tick"):
            self.tick.stop()
        self.display = False
        self.record = None
        self.app.splash = None
        self.remove()
        self.screen.refresh(layout=True)
