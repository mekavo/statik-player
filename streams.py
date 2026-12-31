"""Resolve audio links without putting signed URLs in argv or on disk."""

import asyncio
import os
import signal
import time
from urllib.parse import urlsplit

from music import approved_browser


async def resolve(video, profile):
    args = [
        "yt-dlp",
        "--ignore-config",
        "--no-playlist",
        "--js-runtimes",
        "node",
        "--no-warnings",
        "-f",
        "bestaudio[protocol=https]",
        "--get-url",
    ]
    if profile and not any(c in profile for c in "\0\r\n"):
        args.extend(
            [
                "--cookies-from-browser=" + profile,
                "--extractor-args",
                "youtube:player_client=web_music;player_skip=webpage",
            ]
        )
    proc = await asyncio.create_subprocess_exec(
        *args,
        f"https://www.youtube.com/watch?v={video}",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), 12)
        url = output.decode().strip()
        parsed = urlsplit(url)
        if (
            not proc.returncode
            and parsed.scheme == "https"
            and (parsed.hostname or "").endswith(".googlevideo.com")
            and not any(c.isspace() for c in url)
        ):
            return url
    except (TimeoutError, ValueError):
        return None
    finally:
        if proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.wait()
    return None


class Streams:
    def __init__(self):
        self.cache = {}
        self.pending = None
        self.video = None
        self.profile = approved_browser()

    def set_profile(self, profile):
        if profile != self.profile:
            self.profile = profile
            self.prepare(None)
            self.cache.clear()

    def prepare(self, video):
        if (
            self.video == video
            and self.pending is not None
            and not self.pending.cancelling()
            and not self.pending.cancelled()
            and (
                not self.pending.done()
                or self.cache.get(video, (0, None))[0] > time.monotonic()
            )
        ):
            return
        if self.pending:
            self.pending.cancel()
        self.video = video
        self.pending = asyncio.create_task(self._get(video)) if video else None

    async def _get(self, video):
        now = time.monotonic()
        self.cache = {key: value for key, value in self.cache.items() if value[0] > now}
        if video in self.cache:
            return self.cache[video][1]
        try:
            url = await resolve(video, self.profile)
        except OSError:
            url = None
        # Consume a recent failed prefetch once instead of making a manual
        # skip wait for the same resolver again before mpv's fallback.
        if len(self.cache) >= 4:
            self.cache.pop(next(iter(self.cache)))
        self.cache[video] = (time.monotonic() + (300 if url else 30), url)
        return url

    async def get(self, video):
        self.prepare(video)
        task = self.pending
        profile = self.profile
        try:
            url = await task
            if not url and self.pending is task:
                self.cache.pop(video, None)
            return url
        except asyncio.CancelledError:
            if profile != self.profile and not asyncio.current_task().cancelling():
                return None
            raise
        finally:
            if self.pending is task:
                self.pending = None

    async def close(self):
        task = self.pending
        self.prepare(None)
        if task:
            await asyncio.gather(task, return_exceptions=True)
        self.cache.clear()
