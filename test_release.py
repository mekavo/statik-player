import json
import tomllib
from pathlib import Path
from unittest.mock import MagicMock

import art
import plugin_id


def test_release_metadata():
    root = Path(__file__).resolve().parent
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    plugin = root / plugin_id.DEFAULT_ID
    manifest = json.loads((plugin / "manifest.json").read_text())
    assert manifest["version"] == version.replace("rc", "-rc.")
    assert manifest["id"] == plugin.name
    assert f'moduleName: "{plugin.name}"' in (plugin / "BarWidget.qml").read_text()


def test_widget_upgrade(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    old = tmp_path / ".config/omarchy/plugins/example.ytm"
    old.mkdir(parents=True)
    assert plugin_id.installed_id() == plugin_id.DEFAULT_ID
    manifest = old / "manifest.json"
    manifest.write_text(json.dumps({"id": old.name, "name": "Different"}))
    assert plugin_id.installed_id() == plugin_id.DEFAULT_ID
    manifest.write_text(json.dumps({"id": old.name, "name": "STATIK"}))
    assert plugin_id.installed_id() == old.name
    (old.parent / plugin_id.DEFAULT_ID).mkdir()
    assert plugin_id.installed_id() == plugin_id.DEFAULT_ID


def test_untrusted_artwork(tmp_path, monkeypatch):
    response = MagicMock(status_code=200)
    response.__enter__.return_value = response
    monkeypatch.setattr(art.requests, "get", MagicMock(return_value=response))
    monkeypatch.setattr(art, "MAX_BYTES", 8)
    response.iter_content.return_value = [b"12345", b"6789"]
    assert art.artwork("https://example.invalid/test.png")[0] is None
    art.requests.get.assert_not_called()
    decode = MagicMock()
    monkeypatch.setattr(art, "decode_cover", decode)
    assert art.artwork("https://example.ytimg.com/oversize")[0] is None
    response.__exit__.assert_called_once()
    decode.assert_not_called()


def test_decoded_artwork_limit(monkeypatch):
    monkeypatch.setattr(art, "MAX_PIXELS", 1)
    assert art.decode_cover(Path(__file__).parent / "assets/turntable.png")[0] is None


def test_volume_subscription_shutdown(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    import app

    async def exercise():
        closed = asyncio.Event()

        async def subscriber(self):
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0.02)
                closed.set()

        monkeypatch.setattr(app, "RUNTIME", tmp_path)
        monkeypatch.setattr(app.Music, "login", AsyncMock())
        monkeypatch.setattr(app.OutputVolume, "watch", subscriber)
        ui = app.Music()
        async with ui.run_test() as pilot:
            await pilot.pause()
        assert closed.is_set() and ui.volume_task.done()

    asyncio.run(exercise())


def test_glycin_formats_and_card():
    import base64
    from io import BytesIO

    from companion import thumbnail
    from pixels import Pixels, decode

    # Odd pitch, non-square center crop, up to the 640px output cap.
    source = Pixels(805, 701, b"\x10\x88\x40" * (805 * 701))
    for fmt in ("jpeg:-", "png:-", "webp:-"):
        image, palette = art.decode_cover(BytesIO(source.encode(fmt)))
        assert image.size == (640, 640)
        assert palette.primary[1] > palette.primary[0]
    for encoded, edge in zip(thumbnail(image), (160, 24), strict=True):
        data = base64.b64decode(encoded, validate=True)
        assert data.startswith(b"\xff\xd8")
        assert decode(data).size == (edge, edge)


def test_decoder_failure_is_closed(monkeypatch):
    import subprocess
    from io import BytesIO

    import pixels
    from palette import DEFAULT

    assert art.decode_cover(BytesIO(b"corrupt")) == (None, DEFAULT)
    for error in [
        FileNotFoundError(),
        subprocess.TimeoutExpired("decode", 5),
        subprocess.CalledProcessError(1, "decode"),
    ]:
        run = MagicMock(side_effect=error)
        monkeypatch.setattr(pixels.subprocess, "run", run)
        assert art.decode_cover(BytesIO(b"bad")) == (None, DEFAULT)
        assert run.call_count == 1


def test_sixel_crop_and_missing_encoder(monkeypatch):
    from textual.geometry import Region, Size

    from cover_widget import sixel
    from pixels import Pixels

    frame = Pixels(4, 4, b"\x10\x88\x40" * 16)
    args = (frame, Size(12, 3), Size(10, 20), Region(2, 1, 7, 2))
    result = sixel(*args)
    assert (
        result.startswith("\x1bP")
        and '"1;1;70;40' in result
        and result.endswith("\x1b\\")
    )
    monkeypatch.setattr(Pixels, "encode", MagicMock(side_effect=FileNotFoundError()))
    assert sixel(*args) == ""


def test_cover_hover_style_lookup_does_not_replace_full_sixel(monkeypatch):
    import asyncio

    from textual.app import App
    from textual.geometry import Size

    import cover_widget
    from cover_widget import CoverImage
    from pixels import Pixels

    class CoverApp(App):
        CSS = "#art { width: 12; height: 8; padding: 1; border: solid white; }"

        def compose(self):
            yield CoverImage(Pixels(4, 4, b"\x10\x88\x40" * 16), id="art")

    async def check():
        app = CoverApp()
        async with app.run_test():
            cover = app.query_one("#art", CoverImage)
            crop = cover.content_size.region
            queue = MagicMock()
            cell = Size(10, 20)
            with monkeypatch.context() as patch:
                patch.setattr(CoverApp, "is_headless", property(lambda self: False))
                patch.setattr(cover_widget, "supports_sixel", lambda app: True)
                patch.setattr(cover_widget, "get_cell_size", lambda: cell)
                patch.setattr(cover, "queue_frame", queue)
                cover._key = (cover.image, cover.content_size, cell, crop)
                cover._data = "\x1bPq?\x1b\\"
                strips = cover.render_lines(cover.region.size.region)
                assert len(strips) == 8 and all(
                    strip.cell_length == 12 for strip in strips
                )
                queue.assert_called_once_with(cover._key)
                queue.reset_mock()
                x, y = cover.content_region.offset
                for row in (0, 1, 2):
                    app.screen.get_style_at(x + 2, y + row)
                queue.assert_not_called()
                assert cover.take_graphics() == cover_widget.place_sixel(
                    cover._data, x, y
                )

    asyncio.run(check())


def test_sixel_transport_and_cursor_restore(monkeypatch):
    from cover_widget import place_sixel, supports_sixel

    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.delenv("STATIK_SESSION", raising=False)
    monkeypatch.setenv("TERM", "foot")

    class TerminalApp:
        tmux_sixel = False

    terminal = TerminalApp()
    assert supports_sixel(terminal)
    monkeypatch.setenv("TMUX", "/run/user/1000/tmux,123,0")
    assert not supports_sixel(terminal)
    monkeypatch.setenv("STATIK_SESSION", "1")
    assert not supports_sixel(terminal)
    terminal.tmux_sixel = True
    assert supports_sixel(terminal)
    monkeypatch.delenv("STATIK_SESSION")
    monkeypatch.setenv("TERM", "tmux-256color")
    assert not supports_sixel(terminal)
    assert place_sixel("\x1bPq?\x1b\\", 5, 3) == "\x1b7\x1b[4;6H\x1bPq?\x1b\\\x1b8"


def test_native_upgrade_removes_only_managed_launchers(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    previous = tmp_path / "previous"
    previous.mkdir()
    (previous / "ytm").touch()
    (previous / "app.py").touch()
    (previous / "pyproject.toml").write_text('[project]\nname = "ytm-tui"\n')
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "statik").symlink_to(previous / "ytm")
    (bin_dir / "ytm").write_text("unrelated command")
    plugin_id.migrate_launchers(native=True)
    assert not (bin_dir / "statik").is_symlink()
    assert (bin_dir / "ytm").read_text() == "unrelated command"


def test_native_upgrade_preserves_unrelated_statik_command(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    bin_dir = tmp_path / ".local/bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "statik").symlink_to("/usr/bin/statik")
    plugin_id.migrate_launchers(native=True)
    assert (bin_dir / "statik").readlink() == Path("/usr/bin/statik")


def test_tmux_sixel_changes_after_attach_and_detach(monkeypatch):
    import asyncio

    import app
    import cover_widget

    check_output = MagicMock(side_effect=["", "1 RGB,sixel,focus\n", "1 RGB\n"])
    monkeypatch.setattr(cover_widget.subprocess, "check_output", check_output)
    cover = MagicMock()
    screen = MagicMock()
    screen.query.return_value = [cover]

    class Player:
        tmux_sixel = False
        screen_stack = (screen,)

    async def check():
        player = Player()
        await app.Music.refresh_sixel(player)
        assert not player.tmux_sixel
        cover.refresh.assert_not_called()
        await app.Music.refresh_sixel(player)
        assert player.tmux_sixel
        await app.Music.refresh_sixel(player)
        assert not player.tmux_sixel
        assert cover.refresh.call_count == 2
        assert not player._sixel_probe_running

    asyncio.run(check())
