import asyncio
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest
from textual.command import CommandPalette

import mpris
from dialogs import Equalizer
from player import Player
from sound import PRESETS, Sound
from test_features import setup, song
from test_statik import tone


def test_equalizer_speed_and_palette(tmp_path, monkeypatch):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test(size=(98, 34)) as pilot:
            p = ui.player
            p.command = Mock()
            p.play = Mock()
            ui.queue = [dict(song(0), resultType="episode"), song(1)]
            ui.index = 0
            await pilot.press("ctrl+k")
            await pilot.pause(0.3)
            assert isinstance(ui.screen, CommandPalette)
            await pilot.press(*"equalizer")
            await pilot.pause(0.25)
            await pilot.press("enter")
            await pilot.pause(0.15)
            assert isinstance(ui.screen, Equalizer)
            await pilot.press("right")
            assert p.gains == PRESETS["Bass boost"]
            await pilot.press("down", "right")
            assert p.gains[0] == 6
            await pilot.press("escape")
            assert p.gains == PRESETS["Flat"]
            await pilot.press("f5", "right")
            await pilot.click("#eq-save")
            assert p.gains == Sound().gains == PRESETS["Bass boost"]
            await pilot.press("f6")
            await pilot.pause()
            await pilot.press("down", "down", "enter")
            await pilot.pause()
            assert p.rate == 1.25 and Sound().rate == 1.25
            ui.start(1)
            assert p.rate == 1
            ui.start(0)
            assert p.rate == 1.25
            await pilot.press("v", "v", "v")
            assert "equalizer=" in p.filters() and "acrossover" in p.filters()
            await pilot.press("v")
            assert "equalizer=" in p.filters() and "astats" not in p.filters()
            await pilot.press("v")
            assert "astats" in p.filters()

    asyncio.run(exercise())


def test_reorder(tmp_path, monkeypatch):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test(size=(100, 36)) as pilot:
            ui.queue = [song(n) for n in range(5)]
            ui.index = 0
            ui.player.play = Mock()
            await pilot.press("u", "down", "right_square_bracket")
            await pilot.pause()
            assert ui.queue[1:3] == [song(2), song(1)]
            assert (
                ui.listing.highlighted == 2
                and ui.player.next_video == song(2)["videoId"]
            )
            await pilot.press("left_square_bracket", "left_square_bracket")
            assert ui.queue[0] == song(0) and ui.queue[1] == song(1)
            region = ui.listing.region

            def row(index):
                return next(
                    (5, y)
                    for y in range(region.height)
                    if ui.screen.get_style_at(region.x + 5, region.y + y).meta.get(
                        "option"
                    )
                    == index
                )

            start, target = row(1), row(3)
            await pilot.mouse_down("#songs", offset=start)
            await pilot.hover("#songs", offset=target)
            await pilot.mouse_up("#songs", offset=target)
            await pilot.pause()
            assert ui.queue[3] == song(1)
            ui.player.play.assert_not_called()

    asyncio.run(exercise())


def test_power_changes(tmp_path, monkeypatch):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test() as pilot:
            meter = ui.meter
            ui.player.configure_filters(gains=PRESETS["Warm"])
            monkeypatch.setattr(meter.power, "on_battery", lambda: True)
            ui.app_focus = False
            meter.sync_power()
            assert not ui.player.analysis and meter.interval() is None
            assert "equalizer=" in ui.player.filters()
            ui.app_focus = True
            meter.sync_power()
            assert ui.player.analysis and meter.interval() == 1 / 20
            monkeypatch.setattr(meter.power, "on_battery", lambda: False)
            assert meter.interval() == 1 / 30
            await pilot.pause()

    asyncio.run(exercise())


def test_battery():
    p = Player(Mock(), Mock())
    p.duration = 300
    assert p.should_prepare(0, 300)
    p.on_battery = lambda: True
    assert not p.should_prepare(0.3, 299.7)
    assert p.should_prepare(1, 299)
    assert p.should_prepare(120, 180)
    assert p.should_prepare(272, 28)
    p.local_files = {}
    assert p.should_prepare(3, 297)


@pytest.mark.skipif(not shutil.which("mpv"), reason="mpv needed")
def test_mpv_filters(tmp_path):
    path = tmp_path / "music.wav"
    tone(path, 1234)
    p = Player(Mock(), Mock())
    for enabled, spectrum, gains in [
        (True, False, "Rock"),
        (True, True, "Warm"),
        (False, False, "Flat"),
    ]:
        p.configure_filters(enabled=enabled, spectrum=spectrum, gains=PRESETS[gains])
        proc = subprocess.run(
            [
                "mpv",
                "--no-config",
                "--no-video",
                "--ao=null",
                "--speed=1.5",
                "--audio-pitch-correction=yes",
                "--af=" + p.filters(),
                str(path),
            ],
            check=False,
            capture_output=True,
            timeout=6,
        )
        assert proc.returncode == 0, proc.stderr
        assert (b"RMS_level" in proc.stdout) == enabled


async def bus_check():
    import tempfile
    from pathlib import Path

    async def ctl(*args):
        proc = await asyncio.create_subprocess_exec(
            "playerctl", "-p", "statik", *args, stdout=-1, stderr=-1
        )
        out, err = await asyncio.wait_for(proc.communicate(), 3)
        assert not proc.returncode, err
        return out.decode().strip()

    with (
        tempfile.TemporaryDirectory() as folder,
        pytest.MonkeyPatch.context() as patches,
    ):
        ui = setup(patches, Path(folder))
        async with ui.run_test() as pilot:
            ui.player.play = Mock()
            ui.player.command = Mock()
            ui.queue = [song(0), song(1)]
            ui.index = 0
            ui.player.state = "Playing"
            ui.player.duration = 222
            ui.player.position = 24
            task = asyncio.create_task(mpris.serve(ui))
            try:
                for _ in range(50):
                    if task.done():
                        await task
                    if ui.mpris:
                        break
                    await pilot.pause(0.02)
                assert ui.mpris
                assert await ctl("status") == "Playing"
                assert await ctl("metadata", "title") == "Song 0"
                await ctl("volume", "0.42")
                await pilot.pause()
                assert ui.player.volume == 42
                await ctl("loop", "Track")
                assert ui.repeat == 2
                await ctl("loop", "None")
                assert ui.repeat == 0
                await ctl("pause")
                assert ui.player.paused
                await ctl("play")
                assert not ui.player.paused
                await ctl("position", "35")
                ui.player.command.assert_called_with("seek", 35, "absolute+exact")
                await ctl("next")
                assert await ctl("metadata", "title") == "Song 1"
                ui.player.position = 0
                await ctl("previous")
                assert ui.index == 1
                ui.player.command.assert_called_with("seek", 0, "absolute+exact")
                ui.player.position = 31
                await ctl("previous")
                assert ui.index == 0
                await ctl("stop")
                assert await ctl("status") == "Stopped"
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


@pytest.mark.skipif(
    not (shutil.which("dbus-run-session") and shutil.which("playerctl")),
    reason="requires playerctl and D-Bus",
)
def test_mpris():
    subprocess.run(
        ["dbus-run-session", "--", sys.executable, __file__], check=True, timeout=20
    )


if __name__ == "__main__":
    asyncio.run(bus_check())


def test_queue_shortcuts_reject_unavailable_and_mixed_media(tmp_path, monkeypatch):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test() as pilot:
            music = song(0)
            unavailable = {**song(1), "isAvailable": False}
            podcast = {**song(2), "resultType": "episode"}
            notice = Mock()
            monkeypatch.setattr(ui, "notify", notice)
            for current, selected, message in (
                (music, unavailable, "Track unavailable"),
                (music, podcast, "Songs and podcast episodes need separate queues."),
                (podcast, music, "Songs and podcast episodes need separate queues."),
            ):
                ui.queue = [current]
                ui.index = 0
                ui.show_rows([selected])
                ui.listing.focus()
                await pilot.press("e", "x")
                assert ui.queue == [current]
                assert [c.args[0] for c in notice.call_args_list[-2:]] == [message] * 2

    asyncio.run(exercise())


def test_equalizer_retains_button_focus(tmp_path, monkeypatch):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test() as pilot:
            await pilot.press("f5")
            modal = ui.screen
            button = modal.query_one("#eq-more")
            button.focus()
            original = modal.gains
            await pilot.press("left", "right")
            assert button.has_focus and modal.gains == original
            await pilot.press("enter")
            assert button.has_focus and modal.gains != original

    asyncio.run(exercise())


def test_queue_marks_current_row_and_tracks_advancement(tmp_path, monkeypatch):
    async def exercise():
        ui = setup(monkeypatch, tmp_path)
        async with ui.run_test():
            ui.page = ("Queue", "", "Queue")
            ui.queue = [song(0), song(1), song(2)]
            ui.index = 1
            ui.show_rows(ui.queue)
            assert "▶" in ui.listing.get_option_at_index(1).prompt.plain
            assert any(
                span.style == "dim"
                for span in ui.listing.get_option_at_index(0).prompt.spans
            )
            assert "▶" not in ui.listing.get_option_at_index(2).prompt.plain
            assert ui.transition(song(2)["videoId"])
            assert "▶" in ui.listing.get_option_at_index(2).prompt.plain

    asyncio.run(exercise())
