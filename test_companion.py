import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from companion import metadata, watch
from palette import DEFAULT, extract
from pixels import Pixels


def test_card_palette_tracks_artwork_and_resets():
    image = Pixels(60, 60, bytes.fromhex("168449") * 3600)
    ui = SimpleNamespace(
        popup_image=image,
        cover_palette=extract(image),
        current={"title": "Test"},
        selected={},
        items=[],
        player=SimpleNamespace(paused=True, position=0, duration=60),
        meter=SimpleNamespace(card_users=0, sync_power=Mock()),
        output=SimpleNamespace(percent=50, muted=False),
        local=False,
        signed=False,
        card_liking=False,
        track_serial=1,
        index=0,
        queue_version=4,
        queue=[],
        repeat=0,
        original_order=None,
    )
    ui.popup_image = None
    assert metadata(ui)["accent"] == ui.cover_palette.variables()["cover-accent"]
    ui.popup_image = image
    reader = Mock(at_eof=Mock(return_value=False))
    writer = Mock(drain=AsyncMock())

    async def read(_size):
        if writer.write.call_count == 1:
            ui.current = None
            ui.popup_image = None
            # Simulate the watch interval without sleeping.
            raise TimeoutError
        return b""

    reader.read = read
    asyncio.run(watch(ui, reader, writer))
    assert ui.meter.card_users == 0
    assert ui.meter.sync_power.call_count == 2
    playing, idle = [json.loads(call.args[0]) for call in writer.write.call_args_list]
    assert playing["art"] and not idle["art"]
    assert playing["accent"] != idle["accent"]
    for row, palette in ((playing, ui.cover_palette), (idle, DEFAULT)):
        colors = palette.variables()
        assert row["accent"] == colors["cover-accent"]
        assert row["detail"] == colors["cover-detail"]
        assert row["base"] == colors["cover-bar"]


def test_card_commands_guard_stale_tracks_and_queue():
    from companion import command, upcoming

    songs = [{"title": str(i), "duration": "3:12"} for i in range(9)]
    ui = SimpleNamespace(
        current=songs[0],
        queue=songs,
        index=0,
        queue_version=4,
        repeat=0,
        player=SimpleNamespace(state="Playing", duration=180),
        control=Mock(),
        start=Mock(),
        seek=Mock(),
        track_serial=12,
        signed=False,
    )
    assert [r["title"] for r in upcoming(ui)] == list("12345")
    command(ui, "jump:11:1:4")
    command(ui, "jump:12:6:4")
    command(ui, "jump:12:1:3")
    command(ui, "seek:12:10001")
    command(ui, "like:12:0")
    ui.start.assert_not_called()
    ui.seek.assert_not_called()
    command(ui, "seek:12:5000")
    ui.seek.assert_called_once_with(90, "absolute+exact")
    command(ui, "jump:12:3:4")
    ui.start.assert_called_once_with(3)
    ui.repeat = 1
    ui.index = 8
    assert upcoming(ui)[0]["index"] == 0
    ui.repeat = 2
    assert upcoming(ui)[0]["index"] == 8


def test_closed_card_is_private_and_source_bound(tmp_path):
    from companion import identity, remember

    ui = SimpleNamespace(
        current={"title": "Test", "videoId": "01234567890", "cookie": "private"},
        local=True,
        popup_image=None,
        cover_palette=None,
        bookmark=tmp_path / "library",
        api=None,
        playback_api=None,
        player=SimpleNamespace(position=4, duration=80),
    )
    path = tmp_path / "card.json"
    remember(ui, path)
    data = json.loads(path.read_text())
    assert data["resume_id"] == identity(ui)
    assert data["closed"] and "private" not in path.read_text()
    assert path.stat().st_mode & 0o077 == 0
    ui.bookmark = tmp_path / "other"
    assert data["resume_id"] != identity(ui)
    ui.current = {}
    remember(ui, path)
    assert not path.exists()


def test_card_resume_checks_restored_identity(tmp_path, monkeypatch):
    import app
    import resume
    from companion import identity

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    api = Mock()
    api.get_account_info.return_value = {"channelHandle": "@test"}
    monkeypatch.setattr(app, "connect", lambda: (api, []))
    monkeypatch.setattr(app, "fetch", lambda *args: [])
    play = Mock()
    monkeypatch.setattr(app.Player, "play", play)
    song = {"videoId": "abcdefghijk", "title": "Test"}
    path = resume.bookmark_path(api)
    resume.save(path, song, 22, 100)
    resume_id = identity(SimpleNamespace(local=False, bookmark=path, current=song))

    async def exercise():
        for candidate in ("youtube-" + "0" * 24, resume_id):
            monkeypatch.setenv("STATIK_CARD_RESUME", candidate)
            async with app.Music().run_test() as pilot:
                await pilot.pause(0.25)
                if candidate != resume_id:
                    play.assert_not_called()
                else:
                    play.assert_called_once_with(song["videoId"], 22)

    asyncio.run(exercise())


def test_card_play_is_idempotent_and_skips_unavailable():
    from companion import command

    song = {"videoId": "abcdefghijk", "title": "Playable"}
    ui = SimpleNamespace(
        queue=[],
        selected={"videoId": "blocked", "isAvailable": False},
        items=[{}, song],
        play_selection=Mock(),
        request_mix=Mock(),
        control=Mock(),
        player=SimpleNamespace(state="Playing", paused=False),
    )
    command(ui, "play")
    ui.play_selection.assert_called_once_with(song)
    ui.request_mix.assert_called_once_with(song)
    ui.queue = [song]
    command(ui, "play")
    ui.control.assert_not_called()
    ui.player.paused = True
    command(ui, "play")
    ui.control.assert_called_once_with("toggle")


def test_card_cold_play_uses_verified_home(tmp_path, monkeypatch):
    import app

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("STATIK_CARD_RESUME", "play")
    monkeypatch.setattr("mixes.recommendations", lambda *args: [])
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    api = Mock()
    api.get_account_info.return_value = {"channelHandle": "@test"}
    monkeypatch.setattr(app, "connect", lambda: (api, []))
    song = {"videoId": "abcdefghijk", "title": "Test"}
    monkeypatch.setattr(app, "fetch", lambda *args: [song])
    play = Mock()
    monkeypatch.setattr(app.Player, "play", play)

    async def exercise():
        async with app.Music().run_test() as pilot:
            await pilot.pause(0.3)
            play.assert_called_once()
            assert play.call_args.args[0] == song["videoId"]

    asyncio.run(exercise())


def test_quick_mix_without_playable_home_rows(tmp_path, monkeypatch):
    import app

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("STATIK_CARD_RESUME", "play")
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    api = Mock()
    api.get_account_info.return_value = {"channelHandle": "@test"}
    monkeypatch.setattr(app, "connect", lambda: (api, []))
    song = {"videoId": "abcdefghijk", "title": "Seed"}
    other = {"videoId": "12345678901", "title": "Next"}

    def fetch(owner, route, key):
        assert owner is api
        return [song] if route == "Liked Music" else []

    def play(player, video):
        player.video = video
        player.state = "Connecting"

    monkeypatch.setattr(app, "fetch", fetch)
    monkeypatch.setattr(app.Player, "play", play)
    monkeypatch.setattr("mixes.recommendations", lambda *args: [other])

    async def exercise():
        ui = app.Music()
        async with ui.run_test() as pilot:
            await pilot.pause(0.35)
            assert ui.page[0] == "Home"
            assert ui.mixing and ui.queue == [song, other]
            assert ui.player.video == song["videoId"]

    asyncio.run(exercise())


async def connect_remote(ui):
    import socket

    from app import Music

    server, client = socket.socketpair()
    reader, writer = await asyncio.open_connection(sock=server)
    task = asyncio.create_task(Music.remote(ui, reader, writer))
    client_reader, client_writer = await asyncio.open_connection(sock=client)
    return client_reader, client_writer, task


def test_watch_accepts_bounded_commands_and_closes_on_eof():
    async def exercise():
        played = asyncio.Event()
        volumes = []
        workers = []

        async def set_percent(value):
            volumes.append(value)

        def run_worker(coroutine, *, group):
            assert group == "card-volume"
            workers.append(asyncio.create_task(coroutine))

        ui = SimpleNamespace(
            popup_image=None,
            current={},
            selected={},
            items=[],
            player=SimpleNamespace(state="Ready", paused=True, duration=0, position=0),
            meter=SimpleNamespace(card_users=0, card_levels=(), sync_power=Mock()),
            output=SimpleNamespace(percent=50, muted=False, set_percent=set_percent),
            local=False,
            track_serial=1,
            card_liking=False,
            repeat=0,
            original_order=None,
            queue=[],
            index=-1,
            run_worker=run_worker,
            control=Mock(side_effect=lambda _: played.set()),
        )
        reader, writer, server = await connect_remote(ui)
        try:
            # Old clients send no newline and wait for the first state update.
            writer.write(b"wa")
            await writer.drain()
            writer.write(b"tch")
            await writer.drain()
            assert (
                json.loads(await asyncio.wait_for(reader.readline(), 2))["volume"] == 50
            )
            assert ui.meter.card_users == 1
            writer.write(b"volume:")
            await writer.drain()
            writer.write(
                b"55\nvolume:101\nvolume:00\xff\n" + b"x" * 300 + b"up\ntoggle\n"
            )
            await writer.drain()
            await asyncio.wait_for(played.wait(), 2)
            await asyncio.gather(*workers)
            assert volumes == [55]
            ui.control.assert_called_once_with("toggle")
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(server, 2)
            assert ui.meter.card_users == 0
        finally:
            writer.close()
            if not server.done():
                server.cancel()
                await asyncio.gather(server, return_exceptions=True)

    asyncio.run(exercise())


def test_remote_accepts_unterminated_legacy_oneshot_commands():
    async def exercise():
        for parts in ((b"up",), (b"tog", b"gle")):
            ui = SimpleNamespace(control=Mock())
            _, writer, server = await connect_remote(ui)
            for part in parts:
                writer.write(part)
                await writer.drain()
                await asyncio.sleep(0)
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(server, 2)
            ui.control.assert_called_once_with(b"".join(parts).decode())

    asyncio.run(exercise())
