import asyncio
from unittest.mock import Mock

import pytest

import app
from meter import Envelope, wave_column


def test_attack_hold_release_and_silence():
    channel = Envelope()
    channel.push(8, 0, 0)
    assert channel.level == channel.peak == 8
    channel.push(0, 0.2, 0.2)
    assert channel.level == pytest.approx(5.2)
    assert channel.peak == 8
    channel.push(0, 0.4, 0.2)
    assert channel.peak == pytest.approx(7.1)
    channel.push(0, 1.3, 0.9)
    assert channel.level == channel.peak == 0


def test_meter_controls(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app, "connect", lambda: (Mock(), []))
    monkeypatch.setattr(app, "fetch", lambda *args: [])

    async def exercise():
        m = app.Music()
        async with m.run_test(size=(102, 32)) as pilot:
            await pilot.pause()
            p, meter = m.player, m.meter
            assert meter.region.bottom == m.timeline.region.y
            assert m.toggle_button.region.y == m.timeline.region.bottom
            assert m.toggle_button.region.y == m.volume_label.region.y
            assert m.toggle_button.region.height == 3
            p.state = "Playing"
            assert meter.mode == "Stereo wave"
            p.meter((8, 0))
            rows = meter.content.plain.splitlines()
            assert len(rows) == 3 and all(len(row) == meter.size.width for row in rows)
            center = meter.size.width // 2
            assert "".join(row[center - 1] for row in rows) == wave_column(6)
            assert rows[1][-1] == "·"
            p.meter((0, 8))
            assert meter.wave[0] == (0, 6) and meter.wave[1] == (6, 0)
            await pilot.press("v")
            p.meter((8, 2))
            assert meter.content.plain == "████████│██······"
            previous = meter.content
            p.meter((8, 2))
            assert meter.content is previous
            await pilot.press("v")
            p.meter((1, 4))
            p.meter((8, 2))
            assert meter.content.plain.endswith("▄█")
            p.paused = True
            p.changed()
            assert meter.content.plain == "·" * 17
            await pilot.click("#meter")
            assert p.spectrum
            p.meter((8, 4, 0))
            assert meter.content.plain.splitlines()[0].startswith("LOW ━")
            await pilot.press("v")
            assert not p.spectrum
            assert p.meter_interval() is None
            p.meter((8, 8))
            assert meter.content.plain.strip() == "Off · v"
            await pilot.press("v")
            assert p.meter_interval() > 0
            assert not any(map(any, meter.wave))
            await pilot.press("v")
            assert meter.content.plain == "········│········"
            await pilot.resize_terminal(54, 26)
            await pilot.pause()
            assert 0 < len(meter.content.plain) == meter.size.width < 17
            await pilot.press("slash", "v")
            assert m.search.value == "v"
            assert meter.mode == "Stereo levels"

    asyncio.run(exercise())
