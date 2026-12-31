import asyncio
import math
import shutil
import wave
from array import array
from unittest.mock import Mock

import pytest

import app
import local_music
from dialogs import FolderPicker, LibraryFilter
from player import Player
from startup import Record


def tone(path, frequency):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 44100, 0, "NONE", ""))
        f.writeframes(
            array(
                "h",
                (
                    int(14000 * math.sin(2 * math.pi * frequency * i / 44100))
                    for i in range(66150)
                ),
            ).tobytes()
        )


def test_playlist_roundtrip(tmp_path):
    tone(tmp_path / "one.wav", 100)
    tone(tmp_path / "two.wav", 1100)
    (tmp_path / "import.m3u").write_text(
        "one.wav\n../outside.wav\nhttps://example.invalid/\n"
    )
    c = local_music.Catalog(tmp_path)
    imported = c.playlists[0]["playlistId"]
    assert len(c.fetch("Playlist", imported)) == 1
    with pytest.raises(ValueError):
        c.edit_playlist([], imported)
    key, _ = c.edit_playlist(c.songs, name="Demo")
    key, _ = c.edit_playlist(c.songs[::-1], key, "Renamed")
    assert local_music.Catalog(tmp_path).fetch("Playlist", key) == c.songs[::-1]
    with pytest.raises(FileExistsError):
        c.edit_playlist([], name="Renamed")


def test_splash_and_setup(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("STATIK_SPLASH", "1")
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: None)
    record = Record()
    assert record.frame(0).tobytes() != record.frame(12).tobytes()

    async def exercise():
        ui = app.Music()
        async with ui.run_test(size=(110, 34)) as pilot:
            await pilot.pause(0.1)
            assert ui.splash
            await pilot.press("escape")
            assert not ui.splash
            await pilot.press("f2")
            await pilot.pause(0.2)
            assert isinstance(ui.screen, FolderPicker)
            assert ui.catalog is None and not local_music.chosen()
            await pilot.press("escape")
            tone(tmp_path / "song.wav", 1000)
            await ui.change_source(True, tmp_path)
            await pilot.pause(0.2)
            assert local_music.chosen() == tmp_path and len(ui.items) == 1
            await pilot.press("ctrl+f")
            assert isinstance(ui.screen, LibraryFilter)
            await pilot.press("s", "o", "enter")
            assert ui.listing.highlighted == 0

    asyncio.run(exercise())


@pytest.mark.skipif(not shutil.which("mpv"), reason="requires mpv")
def test_mpv_live_bands_and_transition(tmp_path, monkeypatch):
    spawn = asyncio.create_subprocess_exec

    async def quiet(cmd, *args, **kwargs):
        assert cmd == "mpv"
        return await spawn(cmd, "--ao=null", *args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", quiet)

    async def exercise():
        p = Player(Mock(), Mock())
        p.local_files = {}
        ids = ["abcdefghij" + str(i) for i in range(3)]
        for video, hz in zip(ids, [80, 1000, 9000]):
            path = tmp_path / (video + ".wav")
            tone(path, hz)
            p.local_files[video] = str(path)
        bands = set()

        def sample(values):
            if len(values) == 2:
                p.set_spectrum(True)
            elif max(values) > 2:
                bands.add((p.video, values.index(max(values))))

        p.meter = sample

        def transition(video):
            p.set_next(ids[2] if video == ids[1] else None)
            return True

        p.transition = transition
        p.set_next(ids[1])
        p.play(ids[0])
        try:
            await asyncio.wait_for(p.task, 10)
            assert p.state == "Finished"
            assert all((video, i) in bands for i, video in enumerate(ids)), bands
        finally:
            await p.close()

    asyncio.run(exercise())


def test_sidebar_uses_approved_logo(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: None)
    monkeypatch.setenv("STATIK_SPLASH", "0")

    async def exercise():
        ui = app.Music()
        async with ui.run_test(size=(120, 36)) as pilot:
            brand = ui.query_one("#brand")
            deck = ui.query_one("#brand-deck", app.CoverImage)
            wordmark = ui.query_one("#wordmark")
            assert deck.image == app.LOGO.with_name("turntable.png")
            assert wordmark.content == "STATIK"
            for width, columns in [(120, 24), (80, 20)]:
                await pilot.resize_terminal(width, 32)
                assert brand.region.size == (columns, 3)
                assert deck.region.right <= wordmark.region.x
                assert wordmark.region.right <= ui.search.region.x
                assert brand.region.right == ui.search.region.x == ui.nav.region.right
                assert brand.region.bottom == ui.nav.region.y == 3
            await pilot.resize_terminal(60, 24)
            assert not brand.display and ui.search.region.x == 0
            await pilot.resize_terminal(120, 36)
            await pilot.press("m")
            assert ui.query_one("#top").region.height == 0

    asyncio.run(exercise())


def test_now_playing_moves_between_sidebar_and_bottom(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: None)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    image = app.CoverImage(app.LOGO).frame()
    load = Mock(return_value=(image, app.DEFAULT))
    monkeypatch.setattr(app, "artwork", load)

    async def exercise():
        ui = app.Music()
        async with ui.run_test(size=(120, 32)) as pilot:
            ui.queue = [
                {
                    "title": "Test track",
                    "videoId": "abcdefghijk",
                    "thumbnails": [{"url": "https://example.invalid/cover.png"}],
                }
            ]
            ui.index = 0
            ui.preview()
            await pilot.pause()
            art = ui.query_one("#art", app.CoverImage)
            deck = ui.query_one("#deck")
            transport = ui.query_one("#transport")
            for width, height in (
                (120, 32),
                (98, 24),
                (97, 24),
                (120, 19),
                (60, 19),
                (40, 14),
                (120, 32),
            ):
                await pilot.resize_terminal(width, height)
                assert art.image is image
                assert 0 < art.region.height and art.region.bottom <= deck.region.bottom
                if width >= 98 and height >= 24:
                    assert ui.listing.region.right <= deck.region.x
                    assert deck.region.y < ui.listing.region.y
                else:
                    assert ui.listing.region.bottom <= deck.region.y
                    assert deck.region.width == width
                assert deck.region.bottom == transport.region.y
                assert transport.region.bottom < height
            await pilot.press("m")
            assert art.image is image and art.region.height > 0
            await pilot.press("m")
            assert deck.region.bottom == transport.region.y
            load.assert_called_once()

    asyncio.run(exercise())


def test_transport(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: None)

    async def exercise():
        ui = app.Music()
        async with ui.run_test(size=(120, 32)) as pilot:
            songs = [
                {
                    "title": f"Track {i}",
                    "artists": [{"name": "Artist"}],
                    "videoId": f"abcdefghij{i}",
                }
                for i in range(5)
            ]
            ui.queue = songs.copy()
            ui.index = 0
            p = ui.player
            p.state = "Connecting"
            p.video = songs[0]["videoId"]
            p.command = Mock()
            ui.draw_player()
            assert ui.loading_timer and "Loading" in ui.status_line.content
            p.state = "Playing"
            p.duration = 180
            ui.draw_player()
            assert not ui.loading_timer
            await pilot.click("#shuffle")
            assert ui.queue != songs and ui.current is songs[0]
            assert ui.buttons["shuffle"].has_class("active")
            await pilot.press("s")
            assert ui.queue == songs
            await pilot.click("#repeat")
            assert ui.repeat == 1
            await pilot.press("l")
            assert ui.repeat == 2 and ui.buttons["repeat"].content == "󰑘"
            p.command.reset_mock()
            last = ui.timeline.size.width - 1
            await pilot.mouse_down("#timeline", offset=(2, 0))
            await pilot.hover("#timeline", offset=(last, 0))
            assert ui.timeline.preview_position == 179.9
            p.command.assert_not_called()
            await pilot.mouse_up("#timeline", offset=(last, 0))
            p.command.assert_called_once_with("seek", 179.9, "absolute+exact")
            assert ui.timeline.preview_position is None
            for w, h in [
                (105, 30),
                (104, 30),
                (98, 30),
                (94, 30),
                (90, 30),
                (80, 28),
                (76, 26),
                (68, 26),
                (54, 24),
                (46, 20),
                (40, 20),
            ]:
                await pilot.resize_terminal(w, h)
                await pilot.pause()
                assert ui.buttons["volume-up"].region.right <= w - 1
                assert ui.toggle_button.region.height == (1 if h < 24 else 3)
                rows = ui.screen._compositor.render_strips()
                region = ui.toggle_button.region
                center = region.y + region.height // 2
                assert ui.volume_label.content in rows[center].text
                for button in ui.buttons.values():
                    if button.display:
                        assert button.content in rows[center].text
                if region.height == 3:
                    assert "▀" in rows[center - 1].text
                    assert "▄" in rows[center + 1].text
                assert ui.track_title.content == "Track 0"
                assert ui.track_artist.content == "Artist"
                assert ui.track_title.region.width >= 20
                assert ui.status_line.region.y < ui.timeline.region.y
            await pilot.press("m")
            assert ui.timeline.region.width > 10 and ui.toggle_button.region.width >= 10

    asyncio.run(exercise())


def test_splash_dismissed_on_window_transition(tmp_path, monkeypatch):
    monkeypatch.setenv("STATIK_SPLASH", "1")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: None)

    async def exercise():
        for size in ((86, 25), (6, 2)):
            ui = app.Music()
            async with ui.run_test(size=size) as pilot:
                await pilot.pause()
                if size == (86, 25):
                    assert ui.splash
                    assert ui.search.placeholder == "/ Search"
                else:
                    assert not ui.splash
                await pilot.resize_terminal(110, 34)
                await pilot.pause()
                assert not ui.splash and not ui.query("#turntable")
                assert ui.screen.get_widget_at(30, 1)[0] is ui.search
                await pilot.resize_terminal(86, 25)
                assert not ui.splash

    asyncio.run(exercise())


def test_folder_picker_starts_at_existing_path_and_validates(tmp_path, monkeypatch):
    from textual.app import App
    from textual.widgets import Input, Static

    import dialogs
    from dialogs import Folders

    home = tmp_path / "home"
    folder = tmp_path / "library"
    home.mkdir()
    folder.mkdir()
    track = folder / "song.wav"
    track.touch()
    monkeypatch.setenv("HOME", str(home))

    class PickerApp(App):
        def get_theme_variable_defaults(self):
            return {**super().get_theme_variable_defaults(), **app.Music.colors}

    async def exercise():
        ui = PickerApp()
        async with ui.run_test() as pilot:
            picker = FolderPicker(folder)
            selected = Mock()
            ui.push_screen(picker, selected)
            await pilot.pause()
            assert picker.query_one(Folders).path == folder
            field = picker.query_one(Input)
            for path in (track, folder / "missing"):
                field.value = str(path)
                picker.confirm()
                assert ui.screen is picker
                assert "existing folder" in str(
                    picker.query_one("#feedback", Static).content
                )
            field.value = str(folder)
            with monkeypatch.context() as patch:
                patch.setattr(dialogs.os, "access", lambda *_: False)
                picker.confirm()
                assert ui.screen is picker
            picker.confirm()
            await pilot.pause()
            selected.assert_called_once_with(folder)
            fallback = FolderPicker(folder / "missing")
            ui.push_screen(fallback)
            await pilot.pause()
            assert fallback.query_one(Folders).path == home

    asyncio.run(exercise())


def test_local_catalog_reuses_and_validates_private_metadata(tmp_path, monkeypatch):
    import json
    import os

    import library

    root = tmp_path / "Music"
    root.mkdir()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    one, two = root / "one.wav", root / "two.wav"
    tone(one, 100)
    tone(two, 200)
    read_tags = Mock(wraps=local_music.mutagen.File)
    monkeypatch.setattr(local_music.mutagen, "File", read_tags)

    first = local_music.Catalog(root)
    assert read_tags.call_count == 2
    cache = library.snapshot(first.path, "Catalog")
    assert cache.stat().st_mode & 0o777 == 0o600
    assert set(json.loads(cache.read_text())["tracks"]) == {"one.wav", "two.wav"}

    read_tags.reset_mock()
    assert local_music.Catalog(root).songs == first.songs
    read_tags.assert_not_called()

    original = one.stat()
    os.utime(one, ns=(original.st_atime_ns, original.st_mtime_ns + 1_000_000_000))
    local_music.Catalog(root)
    read_tags.assert_called_once_with(one, easy=True)

    read_tags.reset_mock()
    bad = json.loads(cache.read_text())
    bad["tracks"]["one.wav"][2]["artists"] = []
    library.write(cache, bad)
    assert len(local_music.Catalog(root).songs) == 2
    read_tags.assert_called_once_with(one, easy=True)

    read_tags.reset_mock()
    cache.write_text("{")
    assert len(local_music.Catalog(root).songs) == 2
    assert read_tags.call_count == 2
    two.unlink()
    local_music.Catalog(root)
    assert set(json.loads(cache.read_text())["tracks"]) == {"one.wav"}

    cache.unlink()
    monkeypatch.setattr(library, "write", Mock(side_effect=PermissionError))
    assert len(local_music.Catalog(root).songs) == 1


def test_folder_picture_cache_shares_cover_and_invalidates(tmp_path, monkeypatch):
    import os

    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"cover")
    monkeypatch.setattr(local_music.mutagen, "File", Mock(return_value=None))
    first, second = object(), object()
    palette = local_music.DEFAULT
    decode = Mock(side_effect=[(first, palette), (second, palette)])
    monkeypatch.setattr(local_music, "decode_cover", decode)
    local_music.picture.cache_clear()
    try:
        assert local_music.picture(tmp_path / "one.flac")[0] is first
        assert local_music.picture(tmp_path / "two.flac")[0] is first
        decode.assert_called_once_with(cover)
        original = cover.stat()
        cover.write_bytes(b"other")
        os.utime(cover, ns=(original.st_atime_ns, original.st_mtime_ns + 1_000_000_000))
        assert local_music.picture(tmp_path / "two.flac")[0] is second
        assert decode.call_count == 2
    finally:
        local_music.picture.cache_clear()


def test_embedded_picture_cache_retries_and_shares_identical_bytes(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    art = SimpleNamespace(pictures=[SimpleNamespace(data=b"embedded")])
    monkeypatch.setattr(local_music.mutagen, "File", Mock(return_value=art))
    image, palette = object(), local_music.DEFAULT
    decode = Mock(side_effect=[(None, palette), (image, palette)])
    monkeypatch.setattr(local_music, "decode_cover", decode)

    local_music.picture.cache_clear()
    try:
        assert local_music.picture(tmp_path / "one.flac")[0] is None
        assert local_music.picture(tmp_path / "one.flac")[0] is image
        assert local_music.picture(tmp_path / "two.flac")[0] is image
        assert decode.call_count == 2
    finally:
        local_music.picture.cache_clear()


def test_local_search_matches_out_of_order_across_fields(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    track = tmp_path / "song.wav"
    track.touch()
    audio = SimpleNamespace(
        info=SimpleNamespace(length=42),
        tags={
            "artist": ["Example Artist"],
            "title": ["Some Song"],
            "album": ["First Record"],
            "genre": ["Jazz"],
        },
    )
    monkeypatch.setattr(local_music.mutagen, "File", Mock(return_value=audio))
    catalog = local_music.Catalog(tmp_path)
    assert catalog.fetch("Search", "artist song") == catalog.songs
    assert catalog.fetch("Search", "JAZZ record example") == catalog.songs
    assert catalog.fetch("Search", "artist metal") == []
