import asyncio
import json
from unittest.mock import AsyncMock, Mock, call

import app
import listening
import music
import resume
from dialogs import Actions


def song(i):
    return {
        "title": f"Song {i}",
        "videoId": f"{i:011d}",
        "artists": [{"name": f"Artist {i % 2}"}],
    }


def test_recommendations():
    seed = song(0)
    api = Mock()
    api.get_watch_playlist.return_value = {
        "tracks": [
            seed,
            song(1),
            song(1),
            dict(song(2), isAvailable=False),
            song(3),
            song(4),
        ]
    }
    assert listening.recommendations(
        api, False, seed, {song(3)["videoId"]}, {song(1)["videoId"]}, 1
    ) == [song(4), song(1)]
    api.songs = [song(0), song(1), song(2)]
    assert listening.recommendations(api, True, seed, set(), set())[0] == song(2)
    api.get_watch_playlist.assert_called_once()


def test_stats(tmp_path, monkeypatch):
    times = iter(range(35))
    monkeypatch.setattr(listening, "monotonic", lambda: next(times))
    path = tmp_path / "one.json"
    stats = listening.Listening(path)
    for i in [*range(31), 400, 4, 5]:
        stats.sample(song(0), i, 480)
    stats.flush()
    saved = listening.Listening(path)
    assert saved.tracks[song(0)["videoId"]]["seconds"] == 31
    assert "1 play" in saved.summary()
    assert not listening.Listening(tmp_path / "two.json").tracks


def test_podcasts():
    api = Mock()
    api.get_library_podcasts.return_value = [
        {"title": "News", "browseId": "VLRDPN"},
        {"title": "Show", "browseId": "MPSP123"},
    ]
    shows = music.fetch(api, "Podcasts", "")
    assert all(music.kind(r) == "Podcast" for r in shows)
    api.get_podcast.return_value = {"title": "Show", "episodes": [song(0)]}
    api.get_episodes_playlist.return_value = {"episodes": [song(1)]}
    api.get_saved_episodes.return_value = {"tracks": [song(2)]}
    for show, n in zip(shows, [2, 1, 0], strict=True):
        item = music.fetch(api, "Podcast", show["browseId"])[0]
        assert item["videoId"] == song(n)["videoId"] and music.episode(item)
    api.search.return_value = [song(3)]
    assert music.episode(music.fetch(api, "Search", "episode: space")[0])
    api.search.assert_called_with("space", filter="episodes", limit=50)


def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app.Music, "login", AsyncMock())
    monkeypatch.setattr(app.OutputVolume, "watch", AsyncMock())
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    return app.Music()


def test_features(monkeypatch, tmp_path):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test(size=(98, 36)) as pilot:
            ui.api = Mock()
            ui.api.get_watch_playlist.return_value = {
                "tracks": [song(0), song(1), song(2)]
            }
            ui.player.play = Mock()
            ui.queue = [song(0), song(9)]
            ui.index = 0
            ui.player.video = song(0)["videoId"]
            ui.player.state = "Playing"
            ui.player.position = 123
            ui.show_rows([song(0), song(1)])
            await pilot.pause()
            await pilot.click("#songs", offset=(4, 1), button=3)
            assert isinstance(ui.screen, Actions)
            ui.player.play.assert_not_called()
            await pilot.press("down", "down", "enter")
            await pilot.pause()
            assert ui.queue[1] == song(0)
            await pilot.click("#mix")
            await pilot.press("enter")
            await pilot.pause()
            assert ui.mixing and ui.queue == [song(0), song(1), song(2)]
            ui.player.play.assert_not_called()
            assert ui.player.position == 123
            await pilot.press("S")
            assert isinstance(ui.screen, Actions)
            await pilot.press("escape")
            ui.stop_mix()
            ui.api.get_watch_playlist.return_value = {"tracks": [song(3)]}
            ui.index = 2
            await pilot.press("E")
            await pilot.pause()
            assert ui.endless and ui.queue[-1] == song(3)
            await pilot.press("E")
            assert not ui.endless
            ui.api.get_watch_playlist.side_effect = OSError()
            ui.request_mix(song(9))
            await pilot.pause()
            assert not ui.mixing and ui.queue[-1] == song(3)
            ui.bookmark = tmp_path / "account.json"
            ui.playback_api = ui.api
            ui.queue = [dict(song(0), resultType="episode")]
            ui.index = 0
            ui.checkpoint(force=True)
            assert resume.episode_position(ui.bookmark, ui.player.video) == 123
            ui.start(0)
            ui.player.play.assert_called_once_with(ui.player.video, 123)
            reader, writer = await asyncio.open_unix_connection(tmp_path / "control")
            writer.write(b"watch")
            data = json.loads(await asyncio.wait_for(reader.readline(), 2))
            assert data["title"] == "Song 0" and data["position"] == 123
            writer.close()
            await writer.wait_closed()

    asyncio.run(exercise())


def test_podcast_navigation_and_resume(tmp_path, monkeypatch):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test(size=(110, 32)) as pilot:
            ui.api = Mock()
            ui.signed = True
            ui.bookmark = tmp_path / "channel.json"
            ui.player.play = Mock()
            ui.player.command = Mock()
            ui.api.get_library_podcasts.return_value = [
                {"title": "One show", "browseId": "MPSPshow"}
            ]
            ui.api.get_podcast.return_value = {
                "title": "One show",
                "episodes": [song(0), song(1)],
            }
            ui.go("Podcasts")
            await pilot.pause(0.15)
            assert len(ui.items) == 2
            await pilot.press("down", "enter")
            await pilot.pause(0.15)
            assert ui.page[:2] == ("Podcast", "MPSPshow")
            await pilot.press("enter", "left", "right")
            ui.player.play.assert_called_once_with(song(0)["videoId"])
            assert ui.player.command.call_args_list[-2:] == [
                call("seek", -15, "relative"),
                call("seek", 30, "relative"),
            ]
            assert not ui.player.next_video
            ui.player.video = song(0)["videoId"]
            ui.player.state = "Playing"
            ui.player.position = 72
            await pilot.press("n")
            assert resume.episode_position(ui.bookmark, song(0)["videoId"]) == 72
            assert (
                resume.episode_position(tmp_path / "another.json", song(0)["videoId"])
                == 0
            )
            await pilot.press("p")
            ui.player.play.assert_called_with(song(0)["videoId"], 72)
            ui.api.get_watch_playlist.assert_not_called()

    asyncio.run(exercise())


def test_local_mix_save_and_wrap(monkeypatch, tmp_path):
    from test_statik import tone

    for n in range(4):
        tone(tmp_path / f"{n}.wav", 200 + n * 100)

    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test(size=(110, 32)) as pilot:
            await ui.change_source(True, tmp_path)
            await pilot.pause(0.12)
            ui.player.play = Mock()
            await pilot.press("g", "enter")
            await pilot.pause(0.12)
            assert ui.mixing and len(ui.queue) == 4
            assert len({r["videoId"] for r in ui.queue}) == 4
            ui.save_mix()
            await pilot.press("m", "i", "x", "enter")
            await pilot.pause()
            assert (tmp_path / "STATIK Playlists" / "mix.m3u8").is_file()
            ui.index = 3
            await pilot.press("E")
            await pilot.pause(0.12)
            assert len(ui.queue) == 7
            assert ui.queue[4] != ui.queue[3]
            await ui.reset_playback()
            assert not ui.mixing and not ui.endless and not ui.stats.tracks

    asyncio.run(exercise())


def test_local_rescan_keeps_playback_and_prunes_queue(tmp_path, monkeypatch):
    from test_statik import tone

    folder = tmp_path / "music"
    folder.mkdir()
    for i in range(3):
        tone(folder / f"{i}.wav", 200 + i * 100)
    playlist = folder / "Test.m3u"
    playlist.write_text("0.wav\n1.wav\n2.wav\n")

    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test(size=(110, 32)) as pilot:
            await ui.change_source(True, folder)
            await pilot.pause()
            api = ui.catalog
            key = api.playlists[0]["playlistId"]
            ui.go("Playlist", key, "Test")
            await pilot.pause()
            ui.nav.highlighted = len(ui.routes) + 1
            ui.queue = api.songs.copy()
            ui.index = 1
            current = ui.current["videoId"]
            ui.player.state = "Playing"
            ui.player.video = current
            ui.player.position = 12
            ui.playback_api = api
            ui.player.stop = Mock()
            ui.player.play = Mock()
            (folder / "0.wav").unlink()
            (folder / "2.wav").unlink()
            await pilot.press("f")
            for _ in range(30):
                if ui.catalog is not api:
                    break
                await pilot.pause(0.03)
            assert ui.page[:2] == ("Playlist", key)
            assert ui.nav.highlighted == len(ui.routes) + 1
            assert [x["videoId"] for x in ui.queue] == [current]
            assert ui.index == 0 and ui.player.position == 12
            assert ui.player.state == "Playing" and ui.player.video == current
            assert ui.playback_api is ui.api is ui.catalog
            assert ui.player.local_files is ui.catalog.files
            assert ui.player.next_video is None
            ui.player.stop.assert_not_called()
            ui.player.play.assert_not_called()
            playlist.unlink()
            await ui.rescan_local()
            assert ui.page[0] == "Songs"

    asyncio.run(exercise())


def test_managed_playlist_with_bom_can_be_edited(tmp_path):
    from local_music import Catalog
    from test_statik import tone

    tone(tmp_path / "track.wav", 200)
    playlists = tmp_path / "STATIK Playlists"
    playlists.mkdir()
    path = playlists / "Mix.m3u8"
    path.write_text("#EXTM3U\n#STATIK\n../track.wav\n", encoding="utf-8-sig")
    catalog = Catalog(tmp_path)
    key = catalog.playlists[0]["playlistId"]
    assert key in catalog.managed
    catalog.edit_playlist(catalog.songs, key=key)
    assert len(Catalog(tmp_path).fetch("Playlist", key)) == 1


def test_mix_reopens_on_selected_toggle_and_stats_scroll(tmp_path, monkeypatch):
    from textual.containers import VerticalScroll
    from textual.widgets import OptionList

    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test(size=(88, 15)) as pilot:
            ui.mix_menu(song(0))
            await pilot.pause()
            for action in ("preference", "variety", "timer"):
                modal = ui.screen
                index = next(
                    i for i, (key, _) in enumerate(modal.choices) if key == action
                )
                modal.query_one(OptionList).highlighted = index
                await pilot.press("enter")
                await pilot.pause()
                assert ui.screen is not modal
                assert ui.screen.query_one(OptionList).highlighted == index
            await pilot.press("escape")
            monkeypatch.setattr(
                ui.stats, "summary", lambda: "\n".join(f"Track {n}" for n in range(30))
            )
            ui.stats_dialog()
            await pilot.pause()
            scroll = ui.screen.query_one("#stats-summary", VerticalScroll)
            assert scroll.max_scroll_y > 0

    asyncio.run(exercise())


def test_playlist_refresh_clamps_and_creation_preserves_selection(
    tmp_path, monkeypatch
):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test():
            api = Mock()
            ui.api = api
            ui.bookmark = tmp_path / "channel.json"
            ui.playlists = [{"title": str(i), "playlistId": str(i)} for i in range(3)]
            ui.build_nav()
            first = len(ui.routes) + 1
            ui.nav.highlighted = first + 2
            api.get_library_playlists.return_value = [
                {"title": "Keep", "playlistId": "keep"}
            ]
            await ui.refresh_library(api, ui.bookmark)
            assert ui.nav.highlighted == first
            api.create_playlist.return_value = "new"
            await ui.save_playlist("New", None)
            assert ui.nav.highlighted == first + 1
            assert [
                p["playlistId"] for p in app.library.read(ui.bookmark, "Playlists")
            ] == ["new", "keep"]
            api.get_library_playlists.return_value = []
            await ui.refresh_library(api, ui.bookmark)
            assert not ui.playlists and ui.nav.highlighted == len(ui.routes) - 1

    asyncio.run(exercise())
