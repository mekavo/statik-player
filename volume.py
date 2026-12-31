"""Follow the default PipeWire output without polling while idle."""

import asyncio
import os
import re


async def run_audio(*args):
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={**os.environ, "LC_ALL": "C"},
    )
    try:
        async with asyncio.timeout(3):
            output, _ = await proc.communicate()
        if proc.returncode:
            raise OSError("Audio control unavailable")
        return output.decode()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


class OutputVolume:
    def __init__(self, player, changed):
        self.player = player
        self.changed = changed
        self.percent = None
        self.muted = False
        self.lock = asyncio.Lock()

    @property
    def label(self):
        if self.percent is None:
            return f"App {self.player.volume}%"
        return f"{'Mute' if self.muted else 'Vol'} {self.percent}%"

    async def refresh(self):
        output = await run_audio("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")
        match = re.search(r"Volume: ([0-9.]+)", output)
        if not match:
            raise OSError("No default audio output")
        if self.player.muted:
            self.player.muted = False
            self.player.command("set_property", "mute", False)
        self.percent = round(float(match[1]) * 100)
        self.muted = "[MUTED]" in output
        # Use unity gain so mpv doesn't attenuate the system level a second time.
        if self.player.volume != 100:
            self.player.volume = 100
            self.player.command("set_property", "volume", 100)
        self.changed()

    async def toggle_mute(self):
        async with self.lock:
            if self.percent is None:
                self.player.muted = self.muted = not self.muted
                self.player.command("set_property", "mute", self.muted)
                self.changed()
                return
            try:
                await run_audio("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")
                await self.refresh()
            except (OSError, TimeoutError):
                self.player.fail("Could not change system mute.")

    async def adjust(self, direction):
        async with self.lock:
            await self.set_volume(
                "5%+" if direction > 0 else "5%-", self.player.volume + direction * 5
            )

    async def set_volume(self, value, fallback):
        if self.percent is None:
            p = self.player
            p.volume = max(0, min(100, fallback))
            p.command("set_property", "volume", p.volume)
            self.changed()
            return
        try:
            await run_audio(
                "wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", value, "--limit", "1.0"
            )
            await self.refresh()
        except (OSError, TimeoutError):
            self.player.fail("Could not adjust system volume.")

    async def set_percent(self, percent):
        async with self.lock:
            await self.set_volume(f"{percent}%", percent)

    async def watch(self):
        while True:
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    "pactl",
                    "subscribe",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env={**os.environ, "LC_ALL": "C"},
                )
                async with self.lock:
                    await self.refresh()
                async for event in proc.stdout:
                    if b" on sink " in event or b" on server " in event:
                        async with self.lock:
                            await self.refresh()
            except FileNotFoundError:
                return
            except (OSError, TimeoutError):
                pass
            finally:
                if proc and proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
            await asyncio.sleep(3)
