"""Bounded RGB frames. Encoders never receive the original file or URL."""

import struct
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 16_777_216


@dataclass(frozen=True, slots=True, eq=False)
class Pixels:
    width: int
    height: int
    data: bytes

    def __post_init__(self):
        if not (
            self.width > 0
            and self.height > 0
            and self.width * self.height <= MAX_PIXELS
            and len(self.data) == 3 * self.width * self.height
        ):
            raise ValueError("Invalid RGB frame")

    @property
    def size(self):
        return self.width, self.height

    def tobytes(self):
        return self.data

    def encode(self, *options):
        return subprocess.run(
            [
                "/usr/bin/magick",
                "-limit",
                "thread",
                "1",
                "-size",
                f"{self.width}x{self.height}",
                "-depth",
                "8",
                "rgb:-",
                *options,
            ],
            input=self.data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=4,
        ).stdout

    def samples(self, w, h):
        for y in range(h):
            row = ((2 * y + 1) * self.height // (2 * h)) * self.width
            for x in range(w):
                i = 3 * (row + (2 * x + 1) * self.width // (2 * w))
                yield tuple(self.data[i : i + 3])


def decode(data, limit=MAX_PIXELS, *, square=True):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Invalid image size")
    result = subprocess.run(
        [
            "/usr/bin/python3",
            "-I",
            str(Path(__file__).with_name("glycin_decode.py")),
            str(limit),
            str(int(square)),
        ],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=5,
    )
    if len(result.stdout) < 8:
        raise ValueError("Missing image header")
    w, h = struct.unpack(">II", result.stdout[:8])
    if w * h > limit or (square and (w != h or w > 640)):
        raise ValueError("Unexpected image dimensions")
    return Pixels(w, h, result.stdout[8:])


@lru_cache(maxsize=2)
def logo(path):
    try:
        return decode(path.read_bytes(), square=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
