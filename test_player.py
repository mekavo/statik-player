import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

import streams
from audio_levels import AudioLevels
from player import Player


def test_prepared_url_reused_and_expired(monkeypatch):
    calls = []

    async def resolve(video, profile):
        calls.append(video)
        return "https://example.invalid/" + video

    monkeypatch.setattr(streams, "resolve", resolve)

    async def exercise():
        s = streams.Streams()
        s.prepare("one")
        await asyncio.sleep(0)
        assert await s.get("one") == "https://example.invalid/one"
        await s.get("one")
        assert calls == ["one"]
        s.cache["one"] = (0, "stale")
        await s.get("one")
        assert calls == ["one", "one"]
        await s.close()
        assert not s.cache

    asyncio.run(exercise())


def test_cancel_skipped_resolver(monkeypatch):
    async def exercise():
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def resolve(video, profile):
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                stopped.set()

        monkeypatch.setattr(streams, "resolve", resolve)
        p = Player(Mock(), Mock())
        p.play("abcdefghijk")
        await started.wait()
        await p.close()
        assert stopped.is_set()

    asyncio.run(exercise())


def test_timestamped_levels():
    async def exercise():
        p = Player(Mock(), Mock())
        p.state = "Playing"
        p.meter = Mock()
        p.meter_interval = lambda: 1 / 30
        levels = AudioLevels(p)
        stream = asyncio.StreamReader()
        stream.feed_data(
            b"frame:0 pts:0 pts_time:0\nlavfi.astats.1.RMS_level=-9\n"
            b"lavfi.astats.2.RMS_level=-29\n"
            b"frame:1 pts:960 pts_time:0.02\nlavfi.astats.1.RMS_level=-inf\n"
            b"frame:2 pts:1920 pts_time:0.04\nlavfi.astats.1.RMS_level=-19\n"
            b"frame:3 pts:2880 pts_time:0.06\nlavfi.astats.1.RMS_level=-inf\n"
        )
        stream.feed_eof()
        await levels.read(stream)
        levels.sync(0.021)
        p.meter.assert_called_once_with((7, 3))
        assert levels.timer is not None
        levels.stop()
        levels.sync(0.041)
        p.meter.assert_called_with((5, 5))
        levels.stop()
        levels.sync(0.061)
        p.meter.assert_called_with((0, 0))
        assert levels.timer is None

    asyncio.run(exercise())


def test_meter_skips_stale_samples_and_stops():
    async def exercise():
        p = Player(Mock(), Mock())
        p.meter = Mock()
        p.state = "Playing"
        levels = AudioLevels(p)
        levels.add(1, 8, 8)
        levels.add(1.3, 2, 4)
        levels.sync(1.3)
        p.meter.assert_called_once_with((2, 4))
        levels.add(1.4, 3, 3)
        levels.add(0, 1, 2)
        p.paused = True
        levels.sync(0)
        assert levels.timer is None
        p.paused = False
        p.meter_interval = lambda: None
        levels.sync(0)
        p.meter.assert_called_once_with((2, 4))
        assert levels.timer is None
        assert list(levels.frames) == [(0, 1, 2)]

    asyncio.run(exercise())


def test_retry_original_path(monkeypatch):
    async def exercise():
        calls = []

        async def resolve(video, profile):
            return "stale"

        async def play(video, url):
            calls.append(url)
            return not url

        monkeypatch.setattr(streams, "resolve", resolve)
        p = Player(Mock(), Mock())
        p.run_mpv = play
        await p.stream("abcdefghijk")
        assert calls == ["stale", None]
        assert not p.streams.cache
        p.advance.assert_called_once()
        await p.close()

    asyncio.run(exercise())


def test_repeated_selection_during_resolution(monkeypatch):
    async def exercise():
        started = asyncio.Event()
        release = asyncio.Event()
        calls = []

        async def resolve(video, profile):
            calls.append(video)
            started.set()
            await release.wait()
            return "direct"

        monkeypatch.setattr(streams, "resolve", resolve)
        p = Player(Mock(), Mock())

        async def playback(video, url):
            assert url == "direct"
            return True

        p.run_mpv = playback
        p.play("abcdefghijk")
        await started.wait()
        p.play("abcdefghijk")
        release.set()
        await p.task
        assert calls == ["abcdefghijk"]
        p.advance.assert_called_once()
        assert p.state == "Finished"
        await p.close()

    asyncio.run(exercise())


def test_rapid_skip_back_during_cancel(monkeypatch):
    async def exercise():
        started = asyncio.Event()
        calls = []

        async def resolve(video, profile):
            calls.append(video)
            if len(calls) == 1:
                started.set()
                try:
                    await asyncio.sleep(30)
                finally:
                    await asyncio.sleep(0.01)
            return "direct"

        monkeypatch.setattr(streams, "resolve", resolve)
        p = Player(Mock(), Mock())

        async def playback(video, url):
            return True

        p.run_mpv = playback
        p.play("abcdefghijk")
        await started.wait()
        p.play("12345678901")
        p.play("abcdefghijk")
        await asyncio.wait_for(p.task, 1)
        assert p.state == "Finished"
        assert calls == ["abcdefghijk", "abcdefghijk"]
        await p.close()

    asyncio.run(exercise())


def test_startup_timeout_retries_once(monkeypatch):
    async def exercise():
        async def resolve(video, profile):
            return "direct"

        monkeypatch.setattr(streams, "resolve", resolve)
        p = Player(Mock(), Mock())
        calls = []

        async def playback(video, url):
            calls.append(url)
            raise TimeoutError

        p.run_mpv = playback
        p.play("abcdefghijk")
        await p.task
        assert calls == ["direct", None]
        assert p.state == "Failed"
        p.fail.assert_called_once()
        await p.close()

    asyncio.run(exercise())


def test_network_interruption_resolves_again_at_last_position(monkeypatch):
    async def exercise():
        p = Player(Mock(), Mock())
        calls = []

        async def resolve(video, profile):
            return "link-" + str(len(calls))

        async def playback(video, url):
            calls.append((url, p.offset))
            p.state = "Playing"
            if len(calls) == 1:
                p.position = 42.125
                raise ConnectionResetError
            return True

        monkeypatch.setattr(streams, "resolve", resolve)
        p.run_mpv = playback
        p.play("abcdefghijk")
        await p.task
        assert calls == [("link-0", 0), ("link-1", 42.125)]
        p.advance.assert_called_once()
        p.fail.assert_not_called()
        await p.close()

    asyncio.run(exercise())


def test_failed_preparation_goes_straight_to_fallback(monkeypatch):
    async def exercise():
        calls = []

        async def resolve(video, profile):
            calls.append(video)

        monkeypatch.setattr(streams, "resolve", resolve)
        p = Player(Mock(), Mock())
        video = "abcdefghijk"
        p.streams.prepare(video)
        await p.streams.pending

        async def fallback(track, url):
            assert track == video and url is None
            return True

        p.run_mpv = fallback
        await p.stream(video)
        assert calls == [video]
        assert not p.streams.cache
        await p.streams.get(video)
        assert calls == [video, video]
        await p.close()

    asyncio.run(exercise())


def test_reconnect_preload_error_uses_fallback(monkeypatch):
    async def exercise():
        p = Player(Mock(), Mock())
        calls = []

        async def playback(video, url):
            calls.append(url)
            if len(calls) == 1:
                p.state = "Playing"
                p.position = 32
                raise ConnectionError
            if len(calls) == 2:
                assert p.state == "Reconnecting"
                raise TimeoutError
            assert p.offset == 32
            return True

        monkeypatch.setattr(streams, "resolve", AsyncMock(return_value="direct"))
        p.run_mpv = playback
        p.play("abcdefghijk")
        await p.task
        assert calls == ["direct", "direct", None]
        p.advance.assert_called_once()
        p.fail.assert_not_called()
        await p.close()

    asyncio.run(exercise())


def test_mpv_rejects_delimiters_in_browser_profile(monkeypatch):
    spawn = AsyncMock(side_effect=OSError)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        p = Player(Mock(), Mock())
        for value in (
            "firefox:/a,b",
            "firefox:/a\nb",
            "firefox:/a\rb",
            "firefox:/a\0b",
            "firefox:/valid dir",
        ):
            p.streams.set_profile(value)
            with pytest.raises(OSError):
                await p.run_mpv("abcdefghijk", None)
            options = next(
                x for x in spawn.call_args.args if x.startswith("--ytdl-raw-options=")
            )
            assert options == "--ytdl-raw-options=js-runtimes=node" + (
                ",cookies-from-browser=" + value if value.endswith("dir") else ""
            )

    asyncio.run(exercise())


def test_stream_profile_change_clears_cache_and_pending(monkeypatch):
    async def exercise():
        s = streams.Streams()
        s.set_profile("brave")
        s.cache["old"] = (float("inf"), "old-link")
        pending_started = asyncio.Event()

        async def resolve(video, profile):
            if profile == "brave":
                pending_started.set()
                await asyncio.Future()
            return "new-link"

        monkeypatch.setattr(streams, "resolve", resolve)
        waiter = asyncio.create_task(s.get("next"))
        await pending_started.wait()
        s.set_profile("firefox")
        assert s.cache == {}
        assert await waiter is None
        assert await s.get("next") == "new-link"

    asyncio.run(exercise())


def test_local_playback_failure_omits_browser_hint():
    async def exercise():
        p = Player(Mock(), Mock())
        p.local_files = {}
        p.play("abcdefghijk")
        await p.task
        assert p.state == "Failed"
        message = p.fail.call_args.args[0]
        assert "audio file" in message and "browser" not in message
        await p.close()

    asyncio.run(exercise())


def test_mpv_cleanup_awaits_reader_and_writer(monkeypatch):
    async def exercise():
        p = Player(Mock(), Mock())
        cleaned = asyncio.Event()
        reader = Mock()
        writer = Mock(wait_closed=AsyncMock())

        async def end_stream():
            await asyncio.sleep(0)
            return b""

        async def read_levels(*args):
            try:
                await asyncio.Future()
            finally:
                await asyncio.sleep(0)
                cleaned.set()

        reader.readline = end_stream
        monkeypatch.setattr(AudioLevels, "read", read_levels)
        monkeypatch.setattr(
            asyncio, "open_connection", AsyncMock(return_value=(reader, writer))
        )
        proc = Mock(returncode=0, wait=AsyncMock(return_value=0))
        monkeypatch.setattr(
            asyncio, "create_subprocess_exec", AsyncMock(return_value=proc)
        )

        assert not await p.run_mpv("abcdefghijk", None)
        assert cleaned.is_set()
        writer.close.assert_called_once()
        writer.wait_closed.assert_awaited_once()
        assert p.writer is None

    asyncio.run(exercise())
