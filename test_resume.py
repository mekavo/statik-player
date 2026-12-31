import asyncio
from unittest.mock import AsyncMock, Mock

from textual.events import MouseScrollDown, MouseScrollUp

import app
import resume


def test_restart_and_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    api = Mock()
    api.get_account_info.return_value = {"channelHandle": "@one"}
    monkeypatch.setattr(app, "connect", lambda: (api, []))
    song = {
        "videoId": "abcdefghijk",
        "title": "Track",
        "artists": [{"name": "Artist"}],
        "album": {"name": "Record"},
        "stream_url": "never store this",
    }
    monkeypatch.setattr(app, "fetch", lambda *args: [song])
    play = Mock()
    monkeypatch.setattr(app.Player, "play", play)

    async def exercise():
        first = app.Music()
        async with first.run_test() as pilot:
            await pilot.pause(0.2)
            await pilot.press("enter")
            p = first.player
            p.state, p.video, p.position, p.duration = (
                "Playing",
                song["videoId"],
                33,
                190,
            )
            p.changed()
            p.position = 41.25
        path = resume.bookmark_path(api)
        assert "never store" not in path.read_text()
        assert path.stat().st_mode & 0o777 == 0o600
        play.reset_mock()
        second = app.Music()
        async with second.run_test() as pilot:
            await pilot.pause(0.2)
            assert second.current["videoId"] == song["videoId"]
            assert second.player.position == 41.25
            assert second.player.duration == 190
            assert "Resume" in second.toggle_button.tooltip
            play.assert_not_called()
            await pilot.press("space")
            play.assert_called_once_with(song["videoId"], 41.25)
        api.get_account_info.return_value = {"channelHandle": "@two"}
        assert not resume.bookmark_path(api).exists()
        path.write_text("bad data")
        assert resume.load(path) is None
        resume.save(path, song, 189, 190)
        assert resume.load(path)[1] == 0

    asyncio.run(exercise())


def test_missing_session_and_scrolling(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: None)
    fetch = Mock(
        return_value=[
            {"title": f"Track {i}", "videoId": "abcdefghijk"} for i in range(250)
        ]
    )
    monkeypatch.setattr(app, "fetch", fetch)

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(120, 32)) as pilot:
            await pilot.pause(0.15)
            fetch.assert_not_called()
            assert "reconnect" in str(m.query_one("#heading").content)
            m.go("Explore")
            await pilot.pause(0.2)
            listing = m.listing
            m.queue, m.index = m.items[:2], 0
            m.preview = Mock()
            for _ in range(8):
                listing.post_message(
                    MouseScrollDown(listing, 5, 3, 0, 1, 0, False, False, False)
                )
            await pilot.pause()
            assert listing.scroll_offset.y > 8 * 9
            # Sample and reverse in the same frame so a pending glide cannot
            # move the list between the baseline and the reversal.
            before = listing.scroll_offset.y
            listing.on_mouse_scroll_up(
                MouseScrollUp(listing, 5, 3, 0, -1, 0, False, False, False)
            )
            await pilot.pause()
            assert listing.scroll_offset.y == before - 9
            await pilot.pause(0.2)
            assert listing.scroll_offset.y == before - 9

            # A quick pair glides beyond the immediate steps, then settles.
            def down():
                return MouseScrollDown(listing, 5, 3, 0, 1, 0, False, False, False)

            listing.on_mouse_scroll_down(down())
            listing.on_mouse_scroll_down(down())
            start = listing.scroll_offset.y
            await pilot.pause(0.32)
            assert listing.scroll_offset.y == start + 7
            assert listing.glide_timer is None
            for _ in range(4):
                listing.on_mouse_scroll_down(down())
            start = listing.scroll_offset.y
            await pilot.pause(0.42)
            assert listing.scroll_offset.y == start + 27
            assert listing.glide_timer is None
            listing.on_mouse_scroll_down(down())
            listing.on_mouse_scroll_down(down())
            listing.on_mouse_down(None)
            stopped = listing.scroll_offset.y
            await pilot.pause(0.2)
            assert listing.scroll_offset.y == stopped
            listing.scroll_to(
                y=listing.max_scroll_y - 22, animate=False, immediate=True
            )
            listing.on_mouse_scroll_down(down())
            listing.on_mouse_scroll_down(down())
            await pilot.pause(0.32)
            assert listing.scroll_offset.y == listing.max_scroll_y
            assert listing.glide_timer is None
            m.playlists = [
                {"playlistId": str(i), "title": f"Mix {i}"} for i in range(50)
            ]
            m.build_nav()
            await pilot.pause()
            m.nav.post_message(
                MouseScrollDown(m.nav, 5, 3, 0, 1, 0, False, False, False)
            )
            await pilot.pause()
            assert m.nav.scroll_offset.y == 4
            for _ in range(30):
                listing.action_cursor_down()
            await pilot.pause(0.12)
            assert listing.highlighted == 30
            m.preview.assert_not_called()

    asyncio.run(exercise())


def test_channel_change_drops_playback_and_prepared_streams(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "fetch", lambda *_: [])
    first = Mock(ytm_path=tmp_path / "a.json")
    second = Mock(ytm_path=tmp_path / "b.json")
    unknown = Mock(ytm_path=None)
    unknown.get_account_info.return_value = {}
    sessions = iter([first, first, second, unknown])
    monkeypatch.setattr(app, "connect", lambda: (next(sessions), []))
    song = {"title": "Second account", "videoId": "abcdefghij3"}
    resume.save(second.ytm_path, song, 25, 180)

    async def exercise():
        m = app.Music()
        async with m.run_test() as pilot:
            await pilot.pause(0.2)
            assert m.api is first
            m.queue = [
                {"videoId": "abcdefghij1", "title": "First account"},
                {"videoId": "abcdefghij2", "title": "First upcoming"},
            ]
            m.index = 0
            m.playback_api = first
            m.repeat = 1
            p = m.player
            p.state, p.paused, p.video, p.position, p.duration = (
                "Playing",
                True,
                m.current["videoId"],
                30,
                180,
            )
            p.task = asyncio.create_task(asyncio.sleep(60))
            old_task = p.task
            m.update_next()
            p.streams.cache[p.video] = (float("inf"), "synthetic")
            await m.login(False)
            assert (
                m.api is first
                and p.paused
                and len(m.queue) == 2
                and not old_task.done()
            )
            await m.login(False)
            assert m.api is second and old_task.cancelled()
            assert p.state == "Resume" and not p.paused and not p.streams.cache
            assert p.next_video is None and m.repeat == 0 and len(m.queue) == 1
            assert m.current["videoId"] == song["videoId"]
            m.control("next")
            m.checkpoint(force=True)
            assert resume.load(second.ytm_path)[0]["title"] == "Second account"
            assert resume.load(first.ytm_path)[0]["title"] == "First account"
            await m.login(False)
            assert not m.queue and not m.bookmark and p.state == "Ready"

    asyncio.run(exercise())


def test_page_result_after_shutdown_does_not_touch_widgets(monkeypatch):
    player = Mock(page=("Search", "query", "Search"), local=False, is_running=True)

    def finish_after_shutdown(*args):
        player.is_running = False
        return []

    monkeypatch.setattr(app, "fetch", finish_after_shutdown)
    asyncio.run(app.Music.load_page(player))
    player.show_rows.assert_not_called()
    player.query_one.assert_not_called()


def test_local_only_card_play_cold_starts_even_with_deleted_bookmark(
    tmp_path, monkeypatch
):
    from test_statik import tone

    for deleted in (False, True):
        state = tmp_path / str(deleted)
        state.mkdir()
        folder = state / "music"
        folder.mkdir()
        keep = folder / "keep.wav"
        tone(keep, 300)

        monkeypatch.setenv("XDG_STATE_HOME", str(state))
        monkeypatch.setenv("STATIK_CARD_RESUME", "play")
        monkeypatch.setattr(app, "RUNTIME", state)
        monkeypatch.setattr(app, "connect", lambda: None)
        monkeypatch.setattr(app.OutputVolume, "watch", AsyncMock())
        play = Mock()
        monkeypatch.setattr(app.Player, "play", play)
        app.library.write(app.local_music.settings(), {"folder": str(folder)})
        if deleted:
            catalog = app.local_music.Catalog(folder)
            missing = {**catalog.songs[0], "videoId": "deadtrack00"}
            resume.save(catalog.path, missing, 8, 90)

        async def exercise(play=play, keep=keep):
            ui = app.Music()
            async with ui.run_test() as pilot:
                for _ in range(30):
                    if play.called:
                        break
                    await pilot.pause(0.03)
                assert ui.local and ui.current["title"] == keep.stem
                assert ui.card_status != "connect"
                play.assert_called_once()

        asyncio.run(exercise())


def test_signed_in_card_play_without_channel_handle(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("STATIK_CARD_RESUME", "play")
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app.OutputVolume, "watch", AsyncMock())
    monkeypatch.setattr(app, "approved_browser", lambda: "firefox:current")
    api = Mock()
    api.get_account_info.return_value = {"accountName": "Example"}
    monkeypatch.setattr(app, "connect", lambda: (api, []))
    song = {"videoId": "abcdefghijk", "title": "Track"}
    monkeypatch.setattr(app, "fetch", lambda *args: [song])
    monkeypatch.setattr(app.Music, "request_mix", Mock())
    play = Mock()
    monkeypatch.setattr(app.Player, "play", play)

    async def exercise():
        ui = app.Music()
        async with ui.run_test() as pilot:
            for _ in range(30):
                if play.called:
                    break
                await pilot.pause(0.03)
            assert ui.signed and ui.bookmark is None
            assert ui.card_status != "connect"
            assert ui.player.streams.profile == "firefox:current"
            play.assert_called_once()

    asyncio.run(exercise())
