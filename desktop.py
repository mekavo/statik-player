"""Optional desktop integration scoped to STATIK's dedicated Foot window."""

import json
import os
import re
import subprocess
from pathlib import Path
from time import monotonic


class Power:
    next_check = 0
    battery = False

    def on_battery(self):
        now = monotonic()
        if now >= self.next_check:
            self.next_check = now + 30
            try:
                self.battery = any(
                    p.read_text().strip() == "Discharging"
                    for p in Path("/sys/class/power_supply").glob("BAT*/status")
                )
            except OSError:
                self.battery = False
        return self.battery


def window_owner():
    """Foot changes on reattach while the player's parent remains tmux."""
    if not os.getenv("STATIK_SESSION"):
        return os.getppid()
    runtime = Path(os.getenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    try:
        return int((runtime / "ytm-tui" / "foot.pid").read_text())
    except (OSError, ValueError):
        return None


def mini_window(previous=None):
    if not os.getenv("HYPRLAND_INSTANCE_SIGNATURE"):
        return None

    def ctl(*args):
        return subprocess.check_output(
            ["hyprctl", *args], timeout=2, stderr=subprocess.DEVNULL, text=True
        )

    try:
        window = json.loads(ctl("-j", "activewindow"))
        address = window["address"]
        if (
            window.get("class") != "ytm-tui"
            or window.get("pid") != window_owner()
            or not re.fullmatch(r"0x[0-9a-fA-F]+", address)
        ):
            return None
        target = f'window="address:{address}"'
        commands = []
        if previous is None:
            previous = (window["floating"], window["size"], window["at"])
            commands.append('float({action="on",' + target + "})")
            commands.append("resize({x=710,y=410,relative=false," + target + "})")
            commands.append("center({" + target + "})")
        elif previous[0]:
            for action, xy in zip(("resize", "move"), previous[1:]):
                commands.append(
                    f"{action}({{x={int(xy[0])},y={int(xy[1])},relative=false,{target}}})"
                )
        else:
            commands.append('float({action="off",' + target + "})")
        ctl("eval", "; ".join(f"hl.dispatch(hl.dsp.window.{cmd})" for cmd in commands))
        return previous
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None
