import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import app
import music
from dialogs import PlaylistDialog


def test_search_playlist():
    item = {
        "browseId": "VLPLtest",
        "resultType": "playlist",
        "author": [{"name": "Artist", "id": "123"}],
    }
    assert music.kind(item) == "Playlist"
    assert music.playlist_id(item) == "PLtest"
    assert music.details(item) == "Artist"
    assert music.kind({"browseId": "VLRD123", "resultType": "album"}) == "Playlist"


def test_browser_consent_is_required_for_catalog_and_streams(monkeypatch, tmp_path):
    from streams import Streams

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(music, "browser", lambda: "firefox:one")
    reader = Mock(return_value=[])
    monkeypatch.setattr(music, "extract_cookies_from_browser", reader)
    assert music.connect() is None and Streams().profile is None
    reader.assert_not_called()
    music.allow_browser("firefox:one")
    assert Streams().profile == "firefox:one"
    music.connect()
    reader.assert_called_once()
    monkeypatch.setattr(music, "browser", lambda: "firefox:two")
    assert music.connect() is None and Streams().profile is None
    music.consent_path().write_text("invalid")
    assert music.connect() is None
    reader.assert_called_once()


def test_sign_in_defaults_to_cancel(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "browser", lambda: "firefox:one")
    monkeypatch.setattr(app, "connect", lambda: None)

    async def exercise():
        ui = app.Music()
        ui.open_web = Mock()
        async with ui.run_test() as pilot:
            await pilot.press("i", "enter")
            assert not music.consent_path().exists()
            ui.open_web.assert_not_called()
            ui.login = AsyncMock()
            await pilot.press("i", "down", "enter")
            assert music.consent_path().is_file()
            ui.open_web.assert_called_once_with("")
            ui.login.assert_awaited_once_with(True)

    asyncio.run(exercise())


def test_session_scope(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    def cookie(domain, value):
        return SimpleNamespace(
            name="__Secure-3PAPISID",
            domain=domain,
            path="/",
            value=value,
            is_expired=lambda: False,
        )

    monkeypatch.setenv("YTM_BROWSER", "brave")
    music.allow_browser(music.browser())
    monkeypatch.setattr(
        music,
        "extract_cookies_from_browser",
        lambda *a, **kw: [
            cookie(".youtube.com", "fake"),
            cookie(".example.com", "ignore"),
        ],
    )
    factory = Mock()
    monkeypatch.setattr(music, "YTMusic", factory)
    music.connect()
    assert factory.call_args.args[0]["cookie"] == "__Secure-3PAPISID=fake"


def test_player_ui(tmp_path, monkeypatch):
    async def offline(self):
        return

    monkeypatch.setattr(app.OutputVolume, "watch", offline)
    api = Mock()
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(
        app,
        "connect",
        lambda: (api, [{"title": "Demo", "playlistId": "PL", "owned": True}]),
    )
    monkeypatch.setattr(
        app,
        "fetch",
        lambda *args: [
            {"title": "First", "videoId": "abcdefghijk"},
            {"title": "Second", "videoId": "12345678901"},
        ],
    )

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(125, 38)) as pilot:
            await pilot.pause(0.25)
            assert m.signed and len(m.items) == 2
            m.player.play = Mock()
            await pilot.press("enter", "n")
            assert m.current["title"] == "Second"
            await pilot.press("p", "minus")
            assert m.current["title"] == "First" and m.player.volume == 60
            await pilot.press("tab", "down", "enter")
            await pilot.pause()
            assert m.page[0] == "Explore"
            await pilot.press("slash", "a", "b", "c", "enter")
            await pilot.pause()
            assert m.page[:2] == ("Search", "abc")
            await pilot.press("escape", "A")
            assert isinstance(m.screen, PlaylistDialog)
            await pilot.press("escape", "c", "x", "enter")
            await pilot.pause()
            api.create_playlist.assert_called_once_with(
                "x", "", privacy_status="PRIVATE"
            )
            await pilot.resize_terminal(60, 22)
            await pilot.press("tab")
            assert m.nav.display
            await pilot.press("tab")
            assert not m.nav.display
            await pilot.resize_terminal(85, 25)
            await pilot.press("u", "down", "d")
            assert len(m.queue) == 1

    asyncio.run(exercise())


def test_art_and_layout():
    from rich.cells import cell_len

    assert (
        music.cover(
            {
                "thumbnails": [
                    {"width": 544, "url": "big"},
                    {"width": 64, "url": "small"},
                ]
            }
        )
        == "big"
    )
    for width in (26, 35, 80):
        track = {
            "videoId": "abcdefghijk",
            "artists": [{"name": "音楽 " * 40}],
            "title": "Title " * 20,
            "duration": "3:21",
        }
        lines = app.row(track, 0, None, width).prompt.plain.splitlines()
        assert len(lines) == 2 and lines[-1].endswith("3:21")
        assert all(cell_len(line) <= width - 2 for line in lines)


def test_palette_contrast_and_fallback():
    from meter import getrgb
    from palette import DEFAULT, extract, luminance
    from pixels import Pixels

    assert extract(None) == DEFAULT
    for color in ("black", "white", "gray", "navy", "red", "lime", "yellow"):
        palette = extract(Pixels(40, 40, bytes(getrgb(color)) * 1600))
        values = palette.variables()
        for surface in ("base", "selected", "focus", "bar", "side"):
            background = getrgb(values["cover-" + surface])
            for accent in (palette.primary, palette.secondary):
                assert (luminance(accent) + 0.05) / (
                    luminance(background) + 0.05
                ) >= 4.5
        if color == "navy":
            assert palette.primary[2] > palette.primary[0]


def test_theme_tracks_artwork(tmp_path, monkeypatch):
    import time

    from meter import getrgb
    from palette import DEFAULT, extract
    from pixels import Pixels

    rows = [
        {"title": name, "videoId": name, "thumbnails": [{"url": name}]}
        for name in ("blue", "orange", "missing", "green")
    ]

    def art(name):
        if name == "blue":
            time.sleep(0.55)
        if name == "missing":
            time.sleep(0.22)
            raise OSError
        if name == "green":
            time.sleep(0.22)
        image = Pixels(40, 40, bytes(getrgb(name)) * 1600)
        return image, extract(image)

    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: (Mock(), []))
    monkeypatch.setattr(app, "fetch", lambda *args: rows)
    monkeypatch.setattr(app, "artwork", art)

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(118, 33)) as pilot:
            await pilot.pause(0.3)
            await pilot.press("down")
            await pilot.pause(0.6)
            assert m.colors == DEFAULT.variables()
            wordmark = m.query_one("#wordmark")
            assert wordmark.styles.color.hex.lower() == "#ff3349"
            assert m.query_one("#heading").styles.color.hex.lower() == "#ff3349"
            assert m.listing.highlighted == 1
            m.player.play = Mock()
            await pilot.press("enter")
            expected = art("orange")[1].variables()
            assert m.colors == expected
            assert wordmark.styles.color.hex.lower() == expected["cover-accent"]
            assert (
                m.query_one("#heading").styles.color.hex.lower()
                == expected["cover-accent"]
            )
            assert m.listing.highlighted == 1
            await pilot.press("up")
            await pilot.pause(0.3)
            assert m.colors == expected
            await pilot.resize_terminal(80, 24)
            await pilot.pause(0.25)
            assert m.colors == expected
            previous = m.popup_image
            await pilot.press("n")
            assert m.colors == expected
            assert app.companion.card_image(m) is previous and previous is not None
            assert m.popup_image is None
            await pilot.pause(0.3)
            assert m.popup_image is None and m.colors == expected
            await pilot.press("n")
            assert m.colors == expected
            await pilot.pause(0.35)
            assert m.colors == art("green")[1].variables()
            assert wordmark.styles.color.hex.lower() == m.colors["cover-accent"]

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "size, mini",
    [
        ((45, 15), False),
        ((68, 16), False),
        ((90, 25), False),
        ((97, 24), False),
        ((98, 23), False),
        ((98, 24), False),
        ((160, 48), False),
        ((44, 18), True),
        ((105, 32), True),
    ],
)
def test_hover_preserves_full_resolution_cover(tmp_path, monkeypatch, size, mini):
    from textual.geometry import Size

    import cover_widget
    from pixels import Pixels

    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: (Mock(), []))
    monkeypatch.setattr(app, "fetch", lambda *args: [])
    monkeypatch.setattr(cover_widget, "supports_sixel", lambda app: True)

    cell = Size(15, 31)
    monkeypatch.setattr(cover_widget, "get_cell_size", lambda: cell)
    monkeypatch.setattr(app, "get_cell_size", lambda: cell)
    image = Pixels(512, 512, bytes(range(256)) * 3072)

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(100, 30)) as pilot:
            await pilot.pause(0.3)
            if mini:
                m.toggle_mini()
            await pilot.resize_terminal(*size)
            await pilot.pause()
            cover = m.query_one("#art")
            writes = []
            with monkeypatch.context() as patch:
                patch.setattr(type(m), "is_headless", property(lambda self: False))
                patch.setattr(m._driver, "write", writes.append)
                replay = AsyncMock()
                patch.setattr(m, "_redraw_tmux_client", replay)
                patch.setattr(m, "tmux_sixel", True)
                cover.image = image
                for _ in range(50):
                    await pilot.pause(0.05)
                    if cover._data and cover._data in "".join(writes):
                        break
                marker = cover._data
                w, h = cover.content_size
                assert f'"1;1;{w * cell.width};{h * cell.height}' in marker
                assert marker in "".join(writes)
                await pilot.pause(0.1)
                replay.assert_awaited()
                replay.reset_mock()
                writes.clear()
                for target in (
                    "#info",
                    "#art",
                    "#caption",
                    "#art",
                    "#up",
                    "#info",
                    "#art",
                ):
                    if not m.query_one(target).region:
                        continue
                    await pilot.hover(target, offset=(1, 0))
                    await pilot.pause()
                await pilot.hover("#art", offset=(w - 1, h - 1))
                assert m.mouse_over is cover
                await pilot.pause()
                assert not any(writes), "Hover alone must not redraw any deck cells"
                replay.assert_not_awaited()
                # Real content repaints must still restore the full-resolution cover.
                m.query_one("#info").refresh()
                await pilot.pause()
                assert marker in "".join(writes)
                writes.clear()
                cover.refresh()
                await pilot.pause(0.1)
                assert marker in "".join(writes)
                assert "▀" not in "".join(writes)
                replay.assert_awaited()
                replay.reset_mock()
                m.tmux_sixel = False
                cover.refresh()
                await pilot.pause(0.1)
                replay.assert_not_awaited()

    asyncio.run(exercise())


def test_click_controls_and_seek(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: (Mock(), []))
    tracks = [
        {"videoId": "abcdefghijk", "title": "First"},
        {"videoId": "12345678901", "title": "Second"},
    ]
    monkeypatch.setattr(app, "fetch", lambda *args: tracks)

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(125, 38)) as pilot:
            await pilot.pause(0.2)
            p = m.player
            p.command = Mock()

            def playing(video):
                p.state = "Playing"
                p.paused = False
                p.duration = 180

            p.play = Mock(side_effect=playing)
            await pilot.click("#timeline")
            p.command.assert_not_called()
            await pilot.click("#toggle")
            assert m.current == tracks[0]
            assert m.toggle_button.content == "󰏤" and "Pause" in m.toggle_button.tooltip
            await pilot.click("#next")
            assert m.current == tracks[1]
            p.position = 29.9
            await pilot.click("#previous")
            assert m.current == tracks[1]
            p.command.assert_called_with("seek", 0, "absolute+exact")
            p.position = 30
            await pilot.press("p")
            assert m.current == tracks[0]
            await pilot.click("#toggle")
            assert (
                p.paused
                and m.toggle_button.content == "󰐊"
                and "Play" in m.toggle_button.tooltip
            )
            p.command.assert_called_with("set_property", "pause", True)
            for width in (125, 80, 54):
                await pilot.resize_terminal(width, 28)
                await pilot.pause()
                last = m.timeline.size.width - 1
                assert last > 10
                assert m.timeline.content.cell_len == last + 1
                for x in (0, last // 2, last):
                    await pilot.click("#timeline", offset=(x, 0))
                    p.command.assert_called_with(
                        "seek", min(180 * (x / last), 179.9), "absolute+exact"
                    )
                    assert p.paused
            await pilot.press("space")
            assert not p.paused
            await pilot.press("right")
            p.command.assert_called_with("seek", 10, "relative")

    asyncio.run(exercise())


def test_cover_preserves_resolution_and_palette(monkeypatch):
    import art
    from palette import extract
    from pixels import Pixels

    source = Pixels(
        576, 576, b"".join(bytes([row * 255 // 575]) * 576 * 3 for row in range(576))
    )
    png = source.encode("png:-")
    from unittest.mock import MagicMock

    response = MagicMock(status_code=200)
    response.__enter__.return_value = response
    response.iter_content.return_value = [png]
    monkeypatch.setattr(art.requests, "get", Mock(return_value=response))
    cover, palette = art.artwork("https://example.ytimg.com/test-grid.png")
    assert palette == extract(source)
    assert cover.size == (576, 576)
    assert cover.tobytes() == source.tobytes()


def test_revisit_playlist_and_return_from_album(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(
        app, "connect", lambda: (Mock(), [{"title": "Mix", "playlistId": "PL"}])
    )

    def fetch(api, route, key):
        if route == "Playlist":
            return [
                {"title": "First", "videoId": "abcdefghijk"},
                {"title": "Record", "browseId": "MPRE123"},
            ]
        return [{"title": "Track", "videoId": "12345678901"}]

    lookup = Mock(side_effect=fetch)
    monkeypatch.setattr(app, "fetch", lookup)

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(102, 32)) as pilot:
            await pilot.pause(0.2)
            await pilot.press("tab", "end", "enter")
            await pilot.pause()
            assert m.page[:2] == ("Playlist", "PL") and m.listing.has_focus
            await pilot.press("down", "enter")
            await pilot.pause()
            assert m.page[0] == "Album"
            await pilot.press("escape")
            assert m.page[0] == "Playlist" and m.listing.highlighted == 1
            m.nav.scroll_home(animate=False, immediate=True)
            await pilot.pause()
            await pilot.click("#nav", offset=(4, 1))
            await pilot.pause()
            assert m.page[0] == "Home"
            await pilot.press("tab", "end", "enter")
            await pilot.pause()
            assert m.page[0] == "Playlist" and m.listing.has_focus
            assert sum(c.args[1] == "Playlist" for c in lookup.call_args_list) == 2

    asyncio.run(exercise())


def test_brave_keyring_and_partial_session(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(music.sys, "platform", "linux")
    monkeypatch.setenv("YTM_BROWSER", "brave:Default")
    music.allow_browser(music.browser())
    cookie = SimpleNamespace(
        domain=".youtube.com",
        name="__Secure-3PAPISID",
        value="fake",
        path="/",
        is_expired=lambda: False,
    )
    reader = Mock(return_value=[cookie])
    monkeypatch.setattr(music, "extract_cookies_from_browser", reader)
    api = Mock()
    monkeypatch.setattr(music, "YTMusic", Mock(return_value=api))
    api.get_library_playlists.return_value = []
    api.get_account_info.side_effect = KeyError("header")
    assert music.connect() is None
    reader.assert_called_once_with("brave", profile="Default", keyring="GNOMEKEYRING")
    assert music.browser() == "brave+gnomekeyring:Default"
    api.get_account_info.side_effect = None
    api.get_account_info.return_value = {"accountName": "Test"}
    assert music.connect() == (api, [])
    monkeypatch.setenv("YTM_BROWSER", "firefox:default")
    assert music.browser() == "firefox:default"
    monkeypatch.setenv("YTM_BROWSER", "brave+basictext:Default")
    assert music.browser() == "brave+basictext:Default"


def test_small_cover_upgrade_and_fallback(monkeypatch):
    import art

    url = "https://yt3.googleusercontent.com/cover=w120-h120-p-l90-rj?v=1"
    large = url.replace("w120-h120", "w544-h544")
    result = (object(), art.DEFAULT)
    fetch = Mock(side_effect=[art.requests.Timeout(), result])
    monkeypatch.setattr(art, "_download", fetch)
    assert art.artwork(url) == result
    assert [call.args[0] for call in fetch.call_args_list] == [large, url]
    fetch.side_effect = None
    fetch.return_value = result
    for original in (large, url.replace("h120", "h90"), "https://i.ytimg.com/x"):
        fetch.reset_mock()
        assert art.artwork(original) == result
        fetch.assert_called_once_with(original)
    art.artwork.cache_clear()


def test_browser_lookup_uses_direct_argv(monkeypatch):
    import browser_session

    monkeypatch.delenv("YTM_BROWSER", raising=False)
    monkeypatch.setattr(
        browser_session, "which", lambda name: name if name == "brave" else None
    )
    lookup = Mock(return_value="brave-browser.desktop\n")
    monkeypatch.setattr(browser_session.subprocess, "check_output", lookup)
    assert music.browser() == "brave+gnomekeyring"
    assert browser_session.browser_for_sign_in() == ("brave", "xdg-open")
    assert lookup.call_args.args[0] == ["xdg-settings", "get", "default-web-browser"]
    assert not lookup.call_args.kwargs.get("shell")
    lookup.side_effect = browser_session.subprocess.TimeoutExpired("lookup", 5)
    monkeypatch.setattr(
        browser_session,
        "which",
        lambda name: name if name == "omarchy-cmd-default-browser" else None,
    )
    assert music.browser() is None
    assert lookup.call_args.args[0] == ["omarchy-cmd-default-browser"]


def test_missing_or_unsupported_default_uses_same_fallback(monkeypatch):
    import browser_session

    monkeypatch.delenv("YTM_BROWSER", raising=False)
    lookup = Mock(return_value="brave-browser.desktop\n")
    monkeypatch.setattr(browser_session.subprocess, "check_output", lookup)
    monkeypatch.setattr(
        browser_session,
        "which",
        lambda name: "/usr/bin/firefox" if name == "firefox" else None,
    )
    for desktop in ("brave-browser.desktop", "librewolf.desktop", ""):
        lookup.return_value = desktop
        assert browser_session.browser_for_sign_in() == ("firefox", "/usr/bin/firefox")
        assert music.browser() == "firefox"


def test_browser_handoff_opens_selected_browser(monkeypatch):
    from unittest.mock import AsyncMock

    start = AsyncMock()
    monkeypatch.setattr(app, "sign_in_command", lambda url: ["/usr/bin/firefox", url])
    monkeypatch.setattr(app.asyncio, "create_subprocess_exec", start)
    asyncio.run(app.Music.launch_web(Mock(), ""))
    assert start.call_args.args == ("/usr/bin/firefox", "https://music.youtube.com/")


def test_native_sign_in_prefers_supported_default(monkeypatch, tmp_path):
    import browser_session

    monkeypatch.setenv("STATIK_NATIVE", "1")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(browser_session, "desktop_browser", lambda: "brave")
    assert music.browser() == "brave+gnomekeyring"
    url = "https://music.youtube.com/"
    assert browser_session.sign_in_command(url) == ["xdg-open", url]
    assert not (tmp_path / "statik").exists()


def test_native_fallback_uses_the_cookie_reader_profile(monkeypatch, tmp_path):
    import browser_session

    monkeypatch.setenv("STATIK_NATIVE", "1")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(browser_session, "desktop_browser", lambda: None)
    monkeypatch.setattr(browser_session, "which", lambda name: f"/usr/bin/{name}")
    profile = tmp_path / "statik/firefox"
    assert music.browser() == f"firefox:{profile}"
    url = "https://music.youtube.com/"
    assert browser_session.sign_in_command(url) == [
        "/usr/bin/firefox",
        "--profile",
        str(profile),
        url,
    ]
    assert profile.is_dir()
    assert profile.stat().st_mode & 0o777 == 0o700


def test_artwork_retries_failed_download_and_caches_success(monkeypatch):
    import art

    url = "https://example.ytimg.com/transient"
    image = object()
    download = Mock(side_effect=[(None, art.DEFAULT), (image, art.DEFAULT)])
    art.artwork.cache_clear()
    try:
        monkeypatch.setattr(art, "_download", download)
        assert art.artwork(url)[0] is None
        assert art.artwork(url)[0] is image
        assert art.artwork(url)[0] is image
        assert download.call_count == 2
    finally:
        art.artwork.cache_clear()


def test_login_reports_cookie_and_missing_browser_diagnostics_once(monkeypatch):
    async def attempt(profile, error):
        ui = Mock(signed=False, card_resume="")
        connect = Mock(side_effect=error)
        monkeypatch.setattr(app, "browser", lambda: profile)
        monkeypatch.setattr(app, "connect", connect)
        await app.Music.login(ui, True)
        ui.notify.assert_called_once()
        assert ui.notify.call_args.kwargs["severity"] == "warning"
        return ui.notify.call_args.args[0], connect.call_count

    monkeypatch.setattr(app.asyncio, "sleep", AsyncMock())
    message, retries = asyncio.run(attempt("brave", app.CookieLoadError("private")))
    assert "unlock your keyring" in message.lower()
    assert retries == 24
    message, retries = asyncio.run(attempt(None, None))
    assert "No supported browser" in message
    assert retries == 0


def test_page_errors_use_plain_language(monkeypatch):
    ui = Mock(
        page=("Search", "term", "Search"), bookmark=None, local=False, is_running=True
    )
    for error, expected in (
        (TimeoutError("private detail"), "Check your connection"),
        (ValueError("private detail"), "check sign-in"),
    ):
        monkeypatch.setattr(app, "fetch", Mock(side_effect=error))
        asyncio.run(app.Music.load_page(ui))
        message = ui.notify.call_args.args[0]
        assert expected in message and "private detail" not in message
