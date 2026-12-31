import asyncio
from unittest.mock import AsyncMock

import app
import window


def test_hide_restore(monkeypatch, tmp_path):
    client = {
        "address": "0xabc",
        "pid": 12,
        "workspace": {"id": 1, "name": "1"},
        "floating": True,
        "at": [100, 150],
        "size": [720, 410],
    }
    monitor = {
        "focused": True,
        "activeWorkspace": {"id": 1},
        "width": 1800,
        "height": 1125,
        "scale": 1,
        "x": 0,
        "y": 0,
    }
    calls, ipc = [], []
    monkeypatch.setattr(window, "ctl", lambda *args: ipc.append(args))
    monkeypatch.setattr(window, "RUNTIME", tmp_path)
    monkeypatch.setattr(window, "client", lambda: client)
    monkeypatch.setattr(window, "anchor", lambda m: (1454, 15))
    monkeypatch.setattr(
        window,
        "read",
        lambda key, *args: {
            "monitors": [monitor],
            "cursorpos": {"x": 1451, "y": 15},
            "getoption": {"bool": True},
            "activeworkspace": {"name": window.PARKED},
        }[key],
    )
    monkeypatch.setattr(window, "dispatch", lambda w, *actions: calls.extend(actions))
    monkeypatch.setattr(window.time, "sleep", lambda _: None)
    assert not window.transition("--hide", 13)
    assert not calls
    assert window.transition("--hide", 12)
    assert ("window.move", 'workspace="special:statik",follow=false,') in calls
    assert ipc == [("eval", 'hl.dispatch(hl.dsp.focus({workspace="1"}))')]
    assert window.geometry(1414, 0, 80, 48)[1] in calls
    client["workspace"] = {"name": window.PARKED, "type": "special"}
    calls.clear()
    assert window.transition("--bar")
    assert calls[-4:] == [
        *window.geometry(100, 150, 720, 410),
        ("focus", ""),
        ("cursor.move", "x=1451,y=15"),
    ]
    assert not (tmp_path / "placement.json").exists()


def test_hide_control(monkeypatch, tmp_path):
    monkeypatch.setenv("STATIK_DEDICATED", "1")
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "test")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(app, "RUNTIME", tmp_path)
    monkeypatch.setattr(app.Music, "login", AsyncMock())
    monkeypatch.setattr(app.OutputVolume, "watch", AsyncMock())

    async def exercise():
        ui = app.Music()
        ui.park_window = AsyncMock()
        async with ui.run_test(size=(98, 56)) as pilot:
            ui.player.state = "Playing"
            button = ui.query_one("#hide")
            assert button.region.right == 98
            assert str(button.content) == "×"
            assert button.region.width == 6
            await pilot.click("#hide")
            await pilot.press("H")
            await pilot.pause()
            assert ui.park_window.await_count == 2
            assert ui.player.state == "Playing"
            ui.search.focus()
            await pilot.press("H")
            assert ui.search.value == "H"
            assert ui.park_window.await_count == 2
            await pilot.resize_terminal(6, 2)
            await pilot.resize_terminal(90, 32)

    asyncio.run(exercise())


def test_expand_launches_once_and_never_toggles_hidden(monkeypatch, tmp_path):
    monitor = {
        "focused": True,
        "activeWorkspace": {"id": 2},
        "width": 1800,
        "height": 1125,
        "scale": 1,
        "x": 0,
        "y": 0,
    }
    win = {"workspace": {"id": 2, "name": "2"}}
    launches, actions = [], []
    monkeypatch.setattr(window, "LAUNCHER", tmp_path / "música" / "ytm")
    monkeypatch.setattr(window, "RUNTIME", tmp_path)
    monkeypatch.setattr(window, "client", lambda: win if launches else None)
    monkeypatch.setattr(window, "anchor", lambda m: (1487, 15))
    monkeypatch.setattr(
        window,
        "read",
        lambda key, *args: {"monitors": [monitor], "getoption": {"bool": True}}[key],
    )
    monkeypatch.setattr(window, "ctl", lambda *args: launches.append(args) or "ok")
    monkeypatch.setattr(window, "dispatch", lambda w, *args: actions.extend(args))
    monkeypatch.setattr(window.time, "sleep", lambda _: None)

    assert window.transition("--window")
    assert "--foot" in launches[0][1]
    assert "música" in launches[0][1] and "\\u" not in launches[0][1]
    for workspace in (2, 3):
        win["workspace"] = {"id": workspace, "name": str(workspace)}
        actions.clear()
        assert window.transition("--window")
        assert actions == [("focus", "")]

    win["workspace"] = {"name": window.PARKED}
    actions.clear()
    assert window.transition("--window")
    assert ("window.move", 'workspace="2",follow=false,') in actions
    assert actions[-1] == ("focus", "")
    assert len(launches) == 1


def test_session_window_owner_tracks_reattach(tmp_path, monkeypatch):
    from desktop import window_owner

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("STATIK_SESSION", "1")
    pid = tmp_path / "ytm-tui" / "foot.pid"
    pid.parent.mkdir()
    assert window_owner() is None
    pid.write_text("123\n")
    assert window_owner() == 123
    pid.write_text("456\n")
    assert window_owner() == 456
