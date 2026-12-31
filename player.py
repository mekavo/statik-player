import asyncio
import json
import os
import re
import socket
import time
from pathlib import Path

from audio_levels import AudioLevels, meter_filter
from sound import PRESETS, equalizer
from streams import Streams

RUNTIME = Path(os.getenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "ytm-tui"


class Player:
    def __init__(self, advance, fail):
        self.changed = lambda: None
        self.streams = Streams()
        self.local_files = None
        self.next_video = None
        self.appended = None
        self.transition = lambda video: False
        self.progress = lambda position: None
        self.spectrum = False
        self.analysis = True
        self.gains = PRESETS["Flat"]
        self.rate = 1.0
        self.on_battery = lambda: False
        self.meter = lambda levels: None
        self.meter_interval = lambda: 0.115
        self.advance = advance
        self.fail = fail
        self.volume = 65
        self.muted = False
        self.paused = False
        self.position = self.duration = 0
        self.state = "Ready"
        self.task = self.writer = None
        self.video = None
        self.offset = 0

    def command(self, *args):
        if self.writer and not self.writer.is_closing():
            self.writer.write((json.dumps({"command": args}) + "\n").encode())

    def play(self, video, offset=0):
        # Repeated clicks while resolving should share the same startup.
        if (
            self.state == "Connecting"
            and self.video == video
            and self.task
            and not self.task.done()
            and not self.task.cancelling()
        ):
            return
        self.video = video
        self.offset = offset
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
        self.writer = None
        self.state = "Connecting"
        self.position = self.duration = 0
        self.paused = False
        self.task = asyncio.create_task(self.stream(video))
        self.task.add_done_callback(self._finished)

    def _finished(self, task):
        error = None if task.cancelled() else task.exception()
        if task is self.task and (task.cancelled() or error):
            self.state = "Failed"
            self.changed()
            self.fail("Playback interrupted. Press Play to retry.")

    async def close(self):
        task, self.task = self.task, None
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self.streams.close()

    def stop(self):
        if self.task:
            self.task.cancel()
            self.task = None
        self.writer = None
        self.streams.prepare(None)
        self.state = "Ready"
        self.position = self.offset = 0
        self.paused = False
        self.changed()

    def set_rate(self, speed):
        if speed != self.rate:
            self.rate = speed
            self.command("set_property", "speed", speed)

    def filters(self):
        return meter_filter(self.spectrum, equalizer(self.gains), self.analysis)

    def configure_filters(self, *, spectrum=None, enabled=None, gains=None):
        settings = (
            self.spectrum if spectrum is None else spectrum,
            self.analysis if enabled is None else enabled,
            self.gains if gains is None else gains,
        )
        if settings != (self.spectrum, self.analysis, self.gains):
            self.spectrum, self.analysis, self.gains = settings
            self.command("af", "set", self.filters())

    def set_spectrum(self, enabled):
        self.configure_filters(spectrum=enabled)

    def should_prepare(self, position, remaining):
        # Give rapid skips a short debounce on battery. A single prepared
        # link can then serve both an early skip and the gapless handoff.
        if self.local_files is not None or not self.on_battery():
            return True
        return position >= 1 or 0 < remaining <= 30

    def set_next(self, video):
        if video != self.next_video:
            if self.appended:
                self.command("playlist-clear")
                self.appended = None
            self.next_video = video
            if self.state == "Playing":
                self.streams.prepare(None)

    async def stream(self, video):
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
            self.state = "Unavailable"
            self.changed()
            self.fail("This track has no playable video.")
            return
        for attempt in range(3):
            try:
                if self.local_files is not None:
                    url = self.local_files.get(video)
                    if not url or not await self.run_mpv(video, url):
                        raise RuntimeError
                    self.state = "Finished"
                    self.changed()
                    self.advance()
                    return
                url = await self.streams.get(video)
                direct = False
                if url:
                    try:
                        direct = await self.run_mpv(video, url)
                    except (ConnectionError, TimeoutError):
                        if self.state not in ("Connecting", "Reconnecting"):
                            raise
                if not direct:
                    self.streams.cache.pop(video, None)
                    if not await self.run_mpv(video, None):
                        raise RuntimeError
                self.state = "Finished"
                self.changed()
                self.advance()
                return
            except (OSError, RuntimeError, ValueError):
                if (
                    self.local_files is not None
                    or attempt == 2
                    or self.state
                    not in (
                        "Playing",
                        "Buffering",
                        "Reconnecting",
                    )
                ):
                    break
                video = self.video or video
                self.streams.cache.pop(video, None)
                self.offset = self.position
                self.state = "Reconnecting"
                self.changed()
                await asyncio.sleep(0.5 * (attempt + 1))
        self.state = "Failed"
        self.changed()
        self.fail(
            "Local playback failed. Check the audio file and press Play to retry."
            if self.local_files is not None
            else "Playback failed. Press Play to retry or b to open in browser."
        )

    async def run_mpv(self, video, url):
        parent, child = socket.socketpair()
        proc = writer = None
        loaded = False
        self.appended = None
        ended = False
        prepared = None
        levels = AudioLevels(self)
        reader_task = None
        try:
            opts = "js-runtimes=node"
            profile = self.streams.profile
            if not url and profile and not any(c in profile for c in ",\r\n\0"):
                opts += ",cookies-from-browser=" + profile
            proc = await asyncio.create_subprocess_exec(
                "mpv",
                "--no-config",
                "--no-video",
                "--no-terminal",
                "--audio-display=no",
                "--idle=once",
                "--gapless-audio=yes",
                "--audio-buffer=0.1",
                "--af=" + self.filters(),
                "--audio-pitch-correction=yes",
                f"--speed={self.rate}",
                "--no-ytdl" if url else "--ytdl=yes",
                f"--input-ipc-client=fd://{child.fileno()}",
                "--ytdl-format=bestaudio/best",
                f"--ytdl-raw-options={opts}",
                f"--volume={self.volume}",
                "--mute=yes" if self.muted else "--mute=no",
                pass_fds=(child.fileno(),),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            reader_task = asyncio.create_task(levels.read(proc.stdout))
            child.close()
            reader, writer = await asyncio.open_connection(sock=parent)
            self.writer = writer
            self.command(
                "loadfile",
                url or f"https://music.youtube.com/watch?v={video}",
                "replace",
                -1,
                {"start": f"{self.offset:.3f}"},
            )
            for i, key in enumerate(
                ["time-pos", "duration", "pause", "paused-for-cache"]
            ):
                self.command("observe_property", i, key)
            self.command("set_property", "speed", self.rate)
            self.command("set_property", "pause", self.paused)
            self.command("set_property", "volume", self.volume)
            deadline = asyncio.get_running_loop().time() + (9 if url else 22)
            while True:
                if loaded:
                    if self.paused:
                        line = await reader.readline()
                    else:
                        line = await asyncio.wait_for(reader.readline(), 25)
                else:
                    async with asyncio.timeout_at(deadline):
                        line = await reader.readline()
                if not line:
                    break
                msg = json.loads(line)
                data = msg.get("data")
                if msg.get("event") == "end-file":
                    if msg.get("reason") == "error" and loaded:
                        if ended:
                            break
                        raise RuntimeError
                    ended = msg.get("reason") == "eof"
                if msg.get("event") == "file-loaded":
                    if loaded:
                        following = self.appended
                        self.appended = prepared = None
                        if not following or following != self.next_video:
                            break
                        self.video = following
                        self.position = self.duration = self.offset = 0
                        levels.stop()
                        levels.frames.clear()
                        if not self.transition(following):
                            break
                    ended = False
                    loaded = True
                    self.state = "Playing"
                    self.changed()
                if data is None:
                    continue
                match msg.get("name"):
                    case "duration":
                        self.duration = data
                    case "time-pos":
                        old = int(self.position)
                        self.position = data
                        self.progress(data)
                        if not self.paused and self.state == "Playing":
                            levels.sync(data)
                            remaining = self.duration - data
                            if (
                                self.next_video
                                and not self.appended
                                and (remaining > 0 or not self.duration)
                                and self.should_prepare(data, remaining)
                            ):
                                # Warm one link for manual skips. Only enqueue it near EOF
                                # so changes to the upcoming queue remain inexpensive.
                                upcoming = self.next_video
                                if self.local_files is not None:
                                    url_next = self.local_files.get(upcoming)
                                else:
                                    expires, url_next = self.streams.cache.get(
                                        upcoming, (0, None)
                                    )
                                    stale = expires and expires <= time.monotonic()
                                    if (
                                        upcoming != prepared
                                        or self.streams.video != upcoming
                                        or (stale and 0 < remaining <= 15)
                                    ):
                                        prepared = upcoming
                                        self.streams.prepare(upcoming)
                                    if stale:
                                        url_next = None
                                if 0 < remaining <= 15 and url_next:
                                    self.appended = upcoming
                                    self.command("loadfile", url_next, "append")
                        if int(data) == old:
                            continue
                    case "pause":
                        self.paused = data
                    case "paused-for-cache":
                        if loaded:
                            self.state = "Buffering" if data else "Playing"
                    case _:
                        continue
                if self.paused or self.state != "Playing":
                    levels.stop()
                self.changed()
            result = await asyncio.wait_for(proc.wait(), 2)
            # Only retry a rejected direct URL before playback, never restart midway.
            if loaded and (result or not ended):
                raise RuntimeError
            return loaded and result == 0
        except (ConnectionError, TimeoutError):
            if loaded:
                raise RuntimeError(
                    "mpv connection lost after playback started"
                ) from None
            raise
        finally:
            if self.writer is writer:
                self.writer = None
                self.appended = None
            levels.stop()
            if reader_task:
                reader_task.cancel()
            child.close()
            if writer:
                writer.close()
            else:
                parent.close()
            if proc and proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), 1)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
            if reader_task:
                await asyncio.gather(reader_task, return_exceptions=True)
            if writer:
                try:
                    await writer.wait_closed()
                except OSError:
                    pass
