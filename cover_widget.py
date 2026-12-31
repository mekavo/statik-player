"""Textual artwork with bounded Foot SIXEL output and a half-block fallback."""

import asyncio
import fcntl
import os
import struct
import subprocess
import termios
from pathlib import Path

from rich.color import Color
from rich.segment import Segment
from rich.style import Style
from textual.errors import NoWidget
from textual.geometry import Size
from textual.strip import Strip
from textual.widget import Widget

from pixels import logo


def get_cell_size():
    try:
        rows, cols, w, h = struct.unpack(
            "HHHH", fcntl.ioctl(1, termios.TIOCGWINSZ, bytes(8))
        )
        if rows and cols and w >= cols and h >= rows:
            return Size(w // cols, h // rows)
    except OSError:
        pass
    return Size(10, 20)


def tmux_supports_sixel():
    try:
        clients = subprocess.check_output(
            [
                "tmux",
                "list-clients",
                "-t",
                "statik",
                "-F",
                "#{sixel_support} #{client_termfeatures}",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1,
        )
        return any(
            row.startswith("1 ") and "sixel" in row[2:].split(",")
            for row in clients.splitlines()
        )
    except (OSError, subprocess.SubprocessError):
        return False


def supports_sixel(app):
    if os.getenv("STATIK_SESSION") == "1":
        return getattr(app, "tmux_sixel", False)
    return not os.getenv("TMUX") and os.getenv("TERM", "").startswith("foot")


def place_sixel(data, x, y):
    # Let tmux track the image with its text grid so repaints preserve it.
    return f"\x1b7\x1b[{y + 1};{x + 1}H{data}\x1b8"


def sixel(image, size, cell, crop, animated=False):
    w, h = size.width * cell.width, size.height * cell.height
    if not 0 < w <= 4096 or not 0 < h <= 4096:
        return ""
    area = f"{crop.width * cell.width}x{crop.height * cell.height}+{crop.x * cell.width}+{crop.y * cell.height}"
    try:
        data = image.encode(
            "-sample" if animated else "-resize",
            f"{w}x{h}!",
            "-crop",
            area,
            "+repage",
            "-colors",
            "128",
            "sixel:-",
        )
        if (
            data.startswith(b"\x1bP")
            and data.endswith(b"\x1b\\")
            and b"\x1b" not in data[1:-2]
        ):
            return data.decode("ascii")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return ""


class CoverImage(Widget):
    def __init__(self, image=None, **kwargs):
        super().__init__(**kwargs)
        self._image = image
        self._key = None
        self._pending = self._encoding = None
        self._drawing = False
        self._data = ""
        self._lines = []
        self._text_key = None
        self._graphics = None

    @property
    def image(self):
        return self._image

    @image.setter
    def image(self, value):
        self._image = value
        if self.id == "turntable" and value and self._key and self._data:
            # The splash has a fixed viewport. Only redraw when encoding finishes.
            self.queue_frame((value, *self._key[1:]))
        else:
            self.refresh(layout=self.id != "turntable")

    def frame(self):
        return logo(self.image) if isinstance(self.image, Path) else self.image

    def get_content_height(self, container, viewport, width):
        image = self.frame()
        cell = get_cell_size()
        return (
            max(
                1,
                round(width * cell.width * image.height / (image.width * cell.height)),
            )
            if image
            else 0
        )

    def queue_frame(self, key):
        if key != self._key and key != self._encoding:
            self._pending = key
            if not self._drawing:
                self._drawing = True
                self.run_worker(self.draw_frames())

    async def draw_frames(self):
        # Coalesce animation frames while the previous encoder is running.
        try:
            while self._pending and self.is_mounted:
                key, self._pending = self._pending, None
                self._encoding = key
                result = await asyncio.to_thread(
                    sixel, *key, animated=self.id == "turntable"
                )
                self._key, self._data = key, result
                self.refresh()
        finally:
            self._encoding = None
            self._drawing = False

    def take_graphics(self):
        frame, self._graphics = self._graphics, None
        if frame is None or not self.display or not self.screen.is_active:
            return ""
        x, y, width, height, command = frame
        return command if self.uncovered(x, y, width, height) else ""

    def uncovered(self, x, y, width, height):
        # A modal or the splash may cover the underlying art.
        try:
            for px, py in (
                (x, y),
                (x + width - 1, y),
                (x, y + height - 1),
                (x + width - 1, y + height - 1),
            ):
                if self.screen.get_widget_at(px, py)[0] is not self:
                    return False
        except NoWidget:
            return False
        return True

    def is_paint_crop(self, crop):
        # Textual also renders a single row for mouse hit testing. Those reads
        # must not change the raster cache or discard a pending screen image.
        try:
            geometry = self.screen.find_widget(self)
        except NoWidget:
            return False
        return crop == geometry.region.intersection(geometry.clip).translate(
            -geometry.region.offset
        )

    def render_lines(self, crop):
        image = self.frame()
        size = self.content_size
        if not image or not size or not crop or not self.screen.is_active:
            self._graphics = None
            return [
                Strip.blank(crop.width, self.rich_style) for _ in range(crop.height)
            ]
        content = self.content_region
        visible = crop.translate(self.region.offset).intersection(content)
        inner = visible.translate(-content.offset)
        blank = Strip.blank(crop.width, self.rich_style)
        if not inner:
            return [blank] * crop.height
        paint = self.is_paint_crop(crop)
        if not paint and self._data and self._key and self._key[:2] == (image, size):
            # Mouse hit tests need only a neutral style, never the low-res
            # pixel colors or a new graphics frame.
            return [blank] * crop.height
        if paint:
            self._graphics = None
        if paint and not self.app.is_headless and supports_sixel(self.app):
            key = (image, size, get_cell_size(), inner)
            self.queue_frame(key)
            if (
                self._key
                and self._key[1:] == key[1:]
                and self._data
                and (self._key == key or self.id == "turntable")
                and self.uncovered(*visible)
            ):
                self._graphics = (
                    visible.x,
                    visible.y,
                    visible.width,
                    visible.height,
                    place_sixel(self._data, visible.x, visible.y),
                )
                # Do not paint a coarse second copy underneath the SIXEL.
                # tmux can expose those cells between terminal updates.
                return [blank] * crop.height
        if self._text_key != (image, size):
            self._text_key = (image, size)
            pixels = iter(image.samples(size.width, size.height * 2))
            self._lines = []
            for _ in range(size.height):
                top = [next(pixels) for _ in range(size.width)]
                self._lines.append(
                    Strip(
                        [
                            Segment(
                                "▀",
                                Style(
                                    color=Color.from_rgb(*rgb),
                                    bgcolor=Color.from_rgb(*next(pixels)),
                                ),
                            )
                            for rgb in top
                        ],
                        size.width,
                    )
                )
        outer = crop.translate(self.region.offset)
        if visible == outer:
            return [
                line.crop(inner.x, inner.right)
                for line in self._lines[inner.y : inner.bottom]
            ]
        left = Strip.blank(visible.x - outer.x, self.rich_style)
        right = Strip.blank(outer.right - visible.right, self.rich_style)
        return [
            blank
            if not visible.y <= y < visible.bottom
            else Strip.join(
                (left, self._lines[y - content.y].crop(inner.x, inner.right), right)
            )
            for y in outer.line_range
        ]
