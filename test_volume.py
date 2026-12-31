import asyncio
from unittest.mock import AsyncMock, Mock

import volume
from player import Player


def test_default_output_and_mute(monkeypatch):
    async def exercise():
        player = Player(Mock(), Mock())
        player.command = Mock()
        output = volume.OutputVolume(player, Mock())
        run = AsyncMock(
            side_effect=["Volume: 0.38", "", "Volume: 0.43", "Volume: 0.71 [MUTED]"]
        )
        monkeypatch.setattr(volume, "run_audio", run)
        await output.refresh()
        assert output.label == "Vol 38%"
        player.command.assert_called_once_with("set_property", "volume", 100)
        await output.adjust(1)
        assert run.await_args_list[1].args == (
            "wpctl",
            "set-volume",
            "@DEFAULT_AUDIO_SINK@",
            "5%+",
            "--limit",
            "1.0",
        )
        assert output.label == "Vol 43%"
        await output.refresh()
        assert output.label == "Mute 71%"
        assert player.volume == 100

    asyncio.run(exercise())


def test_volume_buttons(tmp_path, monkeypatch):
    import app

    async def simulated_output(self):
        self.percent = 65
        self.changed()

    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: (Mock(), []))
    monkeypatch.setattr(app, "fetch", lambda *args: [])
    monkeypatch.setattr(volume.OutputVolume, "watch", simulated_output)
    run = AsyncMock(side_effect=["", "Volume: 0.60", "", "Volume: 0.65"] * 3)
    monkeypatch.setattr(volume, "run_audio", run)

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(100, 30)) as pilot:
            for width in (100, 68, 54):
                await pilot.resize_terminal(width, 30)
                await pilot.pause()
                main = m.screen
                rows = main._compositor.render_strips()
                y = m.volume_label.region.y + 1
                assert "−" in rows[y].text and "+" in rows[y].text
                assert "Read only" in m.volume_label.tooltip
                before = run.await_count
                await pilot.click("#volume")
                assert run.await_count == before and m.screen is main
                assert m.volume_label.content == "65%"
                for button, step, percent in (("down", "5%-", 60), ("up", "5%+", 65)):
                    await pilot.click("#volume-" + button, offset=(1, 1))
                    await pilot.pause()
                    assert run.await_args_list[-2].args[3] == step
                    assert m.volume_label.content == f"{percent}%"
                    assert m.listing.has_focus and m.screen is main

    asyncio.run(exercise())


def test_mute_and_unmute(tmp_path, monkeypatch):
    import app

    async def watch(self):
        self.percent = 50
        self.changed()

    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: None)
    monkeypatch.setattr(volume.OutputVolume, "watch", watch)
    run = AsyncMock(side_effect=["", "Volume: 0.50 [MUTED]", "", "Volume: 0.50"])
    monkeypatch.setattr(volume, "run_audio", run)

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(100, 30)) as pilot:
            await pilot.click("#mute")
            assert run.await_args_list[0].args == (
                "wpctl",
                "set-mute",
                "@DEFAULT_AUDIO_SINK@",
                "toggle",
            )
            assert m.output.muted and m.buttons["mute"].content == "󰖁"
            await pilot.press("M")
            assert not m.output.muted and m.buttons["mute"].content == "󰖀"
            assert m.volume_label.content == "50%"

    asyncio.run(exercise())


def test_absolute_volume_and_adjustment_share_lock(monkeypatch):
    async def exercise():
        output = volume.OutputVolume(Player(Mock(), Mock()), Mock())
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def set_volume(value, fallback):
            assert output.lock.locked()
            calls.append(value)
            if value == "24%":
                entered.set()
                await release.wait()

        monkeypatch.setattr(output, "set_volume", set_volume)
        first = asyncio.create_task(output.set_percent(24))
        await entered.wait()
        second = asyncio.create_task(output.set_percent(38))
        third = asyncio.create_task(output.adjust(1))
        await asyncio.sleep(0)
        assert calls == ["24%"]
        release.set()
        await asyncio.gather(first, second, third)
        assert calls == ["24%", "38%", "5%+"]

    asyncio.run(exercise())
