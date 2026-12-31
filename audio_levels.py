"""Synchronize mpv's decoded RMS measurements with its playback clock."""

import asyncio
import math
from collections import deque

STATS = (
    "astats=metadata=1:reset=1:measure_perchannel=RMS_level:measure_overall=none,"
    "ametadata=mode=print:file=/dev/fd/1:direct=1"
)
# Measure a separate mono copy. The original output keeps its channel layout.
BANDS = (
    "asplit=2[out][analysis];[analysis]aformat=channel_layouts=mono,"
    "acrossover=split=250 4000:order=4th[lo][mid][hi];"
    "[lo][mid][hi]amerge=inputs=3," + STATS + ",anullsink"
)


def meter_filter(spectrum, eq="", enabled=True):
    graph = ",".join(
        part for part in (eq, (BANDS if spectrum else STATS) if enabled else "") if part
    )
    return "@meter:lavfi=[" + graph + "]" if graph else ""


def level(value):
    try:
        db = float(value)
    except (TypeError, ValueError):
        return 0
    return max(0, min(8, (db + 44) / 5)) if math.isfinite(db) else 0


class AudioLevels:
    def __init__(self, player):
        self.player = player
        self.loop = asyncio.get_running_loop()
        self.frames = deque(maxlen=128)
        self.anchor = None
        self.timer = None

    async def read(self, stream):
        # mpv writes a header followed by one RMS line per channel. The next
        # header closes mono frames, which have no second channel line.
        stamp = None
        values = []
        async for line in stream:
            if line.startswith(b"frame:"):
                if stamp is not None and values:
                    self.add(
                        stamp, *((values * 2)[:2] if len(values) == 1 else values[:3])
                    )
                values = []
                try:
                    stamp = float(line.split(b"pts_time:")[1])
                except (IndexError, ValueError):
                    stamp = None
            elif line.startswith(b"lavfi.astats.") and b".RMS_level=" in line:
                values.append(level(line.partition(b"=")[2]))
                channels = 3 if self.player.spectrum else 2
                if len(values) == channels and stamp is not None:
                    self.add(stamp, *values)
                    stamp = None
        if stamp is not None and len(values) == 1:
            self.add(stamp, values[0], values[0])

    def add(self, stamp, *values):
        if len(values) != (3 if self.player.spectrum else 2):
            return
        if not math.isfinite(stamp):
            return
        if self.frames and abs(stamp - self.frames[-1][0]) > 0.5:
            self.frames.clear()
        self.frames.append((stamp, *values))

    def sync(self, position):
        self.anchor = self.loop.time(), position
        if self.timer is None:
            self.tick()

    def stop(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        self.anchor = None

    def tick(self):
        self.timer = None
        interval = self.player.meter_interval()
        if not interval or self.player.paused or self.player.state != "Playing":
            return
        stamp_time, position = self.anchor
        now = position + (self.loop.time() - stamp_time) * self.player.rate
        # Keep short attacks between repaints, but never replay a stale backlog.
        peaks = None
        while self.frames and self.frames[0][0] <= now + 0.010:
            stamp, *values = self.frames.popleft()
            if now - stamp <= max(0.08, interval * self.player.rate) and len(
                values
            ) == (3 if self.player.spectrum else 2):
                peaks = values if peaks is None else list(map(max, peaks, values))
        if peaks is not None:
            self.player.meter(tuple(peaks))
        if self.frames:
            self.timer = self.loop.call_later(interval, self.tick)
