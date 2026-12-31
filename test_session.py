"""Exercise the dedicated launcher with a stand-in player and a private tmux socket."""

import os
import pty
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("tmux"), reason="requires tmux")
def test_card_player_survives_terminal_close(tmp_path):
    root = Path(__file__).resolve().parent
    for name in ("ytm", "statik.tmux.conf"):
        shutil.copy(root / name, tmp_path)
    binary = tmp_path / ".venv/bin"
    binary.mkdir(parents=True)
    (binary / "python").symlink_to(sys.executable)
    marker = tmp_path / "started"
    (tmp_path / "app.py").write_text(
        "import os, pathlib, time\n"
        "assert os.environ.get('STATIK_SPLASH') == '0'\n"
        "with pathlib.Path(__file__).with_name('started').open('a') as f:\n"
        "    print(os.getpid(), os.environ['STATIK_CARD_RESUME'], file=f)\n"
        "time.sleep(30)\n"
    )
    # Keep the socket below the Unix path limit even in deep pytest workspaces.
    with tempfile.TemporaryDirectory(dir="/tmp") as runtime:
        env = dict(os.environ, XDG_RUNTIME_DIR=runtime, TERM="xterm-256color")
        launcher = str(tmp_path / "ytm")
        server = ["tmux", "-S", runtime + "/ytm-tui/player.sock"]

        def status():
            return subprocess.check_output(
                [
                    *server,
                    "display-message",
                    "-p",
                    "-t",
                    "statik",
                    "#{pane_pid} #{session_attached}",
                ],
                text=True,
                timeout=2,
            ).strip()

        def wait_for(condition):
            deadline = time.monotonic() + 4
            while not condition():
                assert time.monotonic() < deadline
                time.sleep(0.02)

        try:
            subprocess.run([launcher, "--card-play"], env=env, check=True, timeout=5)
            wait_for(lambda: marker.exists() and marker.read_text().endswith(" play\n"))
            pid = marker.read_text().split()[0]
            assert status() == f"{pid} 0"
            for _ in range(2):
                master, slave = pty.openpty()
                try:
                    with subprocess.Popen(
                        [launcher, "--attach"],
                        env=env,
                        stdin=slave,
                        stdout=slave,
                        stderr=slave,
                    ) as client:
                        try:
                            wait_for(lambda: status() == f"{pid} 1")
                        finally:
                            os.close(master)
                            try:
                                client.wait(timeout=4)
                            except subprocess.TimeoutExpired:
                                client.kill()
                                raise
                finally:
                    os.close(slave)
                wait_for(lambda: status() == f"{pid} 0")
            assert marker.read_text() == f"{pid} play\n"
        finally:
            subprocess.run(
                [*server, "kill-server"],
                check=False,
                timeout=3,
                stderr=subprocess.DEVNULL,
            )


def test_native_launcher_skips_completed_setup_but_honors_manual_setup(tmp_path):
    # Exercise the packaged branch without installing anything or opening Foot.
    launcher = tmp_path / "ytm"
    source = Path(__file__).with_name("ytm").read_text()
    launcher.write_text(source.replace("/usr/lib/statik", '"$HOME"'))
    launcher.chmod(0o755)
    (tmp_path / "window.py").write_text(
        "import sys\nassert sys.argv[1:] == ['--window']\n"
    )
    (tmp_path / "foot").symlink_to("/usr/bin/false")
    setup = tmp_path / "setup-widget.sh"
    setup.write_text(
        "#!/bin/bash\nset -eu\n"
        'echo "${1:-manual}" >> "$HOME/calls"\n'
        'mkdir -p "$XDG_STATE_HOME/ytm-tui"\n'
        'touch "$XDG_STATE_HOME/ytm-tui/native-widget-setup"\n'
    )
    setup.chmod(0o755)
    env = {
        "HOME": str(tmp_path),
        "PATH": f"{tmp_path}:/usr/bin",
        "XDG_RUNTIME_DIR": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "HYPRLAND_INSTANCE_SIGNATURE": "test",
        "WAYLAND_DISPLAY": "test",
    }
    for mode in ("--window", "--window", "--setup", "--setup"):
        subprocess.run([launcher, mode], env=env, check=True, timeout=5)
    assert (tmp_path / "calls").read_text().splitlines() == [
        "--auto",
        "manual",
        "manual",
    ]


def test_native_widget_setup_runs_once_and_manual_setup_can_restore(
    tmp_path, monkeypatch
):
    root = Path(__file__).resolve().parent
    config = tmp_path / "state"
    stub = tmp_path / "omarchy"
    stub.write_text(
        "#!/bin/bash\n"
        'case "$1 $2" in\n'
        '  "plugin list") echo statik.player ;;\n'
        '  "bar put") [[ ! -f "$HOME/fail-put" ]] || exit 1; echo "$3" >> "$HOME/bar-calls" ;;\n'
        "esac\n"
    )
    stub.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(config))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    command = [root / "setup-widget.sh"]

    fail_put = tmp_path / "fail-put"
    fail_put.touch()
    assert subprocess.run([*command, "--auto"], check=False).returncode == 1
    assert not (config / "ytm-tui/native-widget-setup").exists()
    fail_put.unlink()
    subprocess.run([*command, "--auto"], check=True)
    assert (config / "ytm-tui/native-widget-setup").is_file()
    subprocess.run([*command, "--auto"], check=True)
    assert (tmp_path / "bar-calls").read_text().splitlines() == ["statik.player"]

    subprocess.run(command, check=True)
    assert (tmp_path / "bar-calls").read_text().splitlines() == ["statik.player"] * 2

    (config / "ytm-tui/native-widget-setup").unlink()
    subprocess.run([*command, "--auto"], check=True)
    assert (tmp_path / "bar-calls").read_text().splitlines() == ["statik.player"] * 2


def test_foot_launch_reports_running_inline_player(tmp_path):
    import fcntl

    runtime = tmp_path / "ytm-tui"
    runtime.mkdir()
    notify = tmp_path / "notify-send"
    notify.write_text('#!/bin/bash\nprintf "%s\n" "$@" > "$XDG_RUNTIME_DIR/notice"\n')
    notify.chmod(0o755)
    env = dict(
        os.environ,
        XDG_RUNTIME_DIR=str(tmp_path),
        PATH=f"{tmp_path}:{os.environ['PATH']}",
    )
    launcher = Path(__file__).resolve().with_name("ytm")
    with (runtime / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for mode in ("--foot", "--attach", "--window"):
            result = subprocess.run(
                [launcher, mode],
                env=env,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            assert (
                result.returncode == 1 and "already open in a terminal" in result.stderr
            )
            assert "already open in a terminal" in (tmp_path / "notice").read_text()
