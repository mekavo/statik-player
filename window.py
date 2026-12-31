"""One-shot Hyprland window transitions for the dedicated STATIK terminal."""

import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

from plugin_id import installed_id

APP_ID = "ytm-tui"
PARKED = "special:statik"
LAUNCHER = Path(__file__).resolve().with_name("ytm")
RUNTIME = Path(os.getenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "ytm-tui"


def ctl(*args):
    return subprocess.check_output(["hyprctl", *args], text=True, timeout=2).strip()


def read(*args):
    return json.loads(ctl("-j", *args))


def client():
    return next(
        (
            w
            for w in read("clients")
            if w["class"] == APP_ID and w["initialClass"] == APP_ID
        ),
        None,
    )


def bounds(monitor):
    w, h = monitor["width"], monitor["height"]
    if monitor.get("transform", 0) % 2:
        w, h = h, w
    return (
        monitor["x"],
        monitor["y"],
        round(w / monitor["scale"]),
        round(h / monitor["scale"]),
    )


def anchor(monitor):
    x, y, w, h = bounds(monitor)
    try:
        slots = json.loads(
            subprocess.check_output(
                ["omarchy-shell", "shell", "debugBarGeometry"],
                text=True,
                timeout=1,
                stderr=subprocess.DEVNULL,
            )
        )
        widget = installed_id()
        for slot in slots:
            if slot["id"] != widget or not slot["visible"]:
                continue
            cx = slot["x"] + slot["width"] // 2
            cy = slot["y"] + slot["height"] // 2
            _, _, right, bottom = monitor["reserved"]
            if right and slot["x"] == 0:
                cx = w - cx
            if bottom and slot["y"] == 0:
                cy = h - cy
            return x + int(cx), y + int(cy)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        pass
    return None


def dispatch(window, *actions):
    address = window["address"]
    if not re.fullmatch("0x[0-9a-fA-F]+", address):
        raise ValueError("Invalid window address")
    commands = []
    for action, params in actions:
        if action == "cursor.move":
            commands.append(f"hl.dispatch(hl.dsp.cursor.move({{{params}}}))")
            continue
        commands.append(
            f'hl.dispatch(hl.dsp.{action}({{{params}window="address:{address}"}}))'
        )
    if ctl("eval", "; ".join(commands)) != "ok":
        raise RuntimeError("Window transition failed")


def geometry(x, y, w, h):
    return (
        ("window.resize", f"x={int(w)},y={int(h)},relative=false,"),
        ("window.move", f"x={int(x)},y={int(y)},relative=false,"),
    )


def focus(win, icon=None):
    # Hyprland normally warps the cursor into the focused window. Keep a
    # stationary pointer over the button so a second click toggles it back.
    if icon:
        cursor = read("cursorpos")
        x, y = int(cursor["x"]), int(cursor["y"])
        if abs(x - icon[0]) <= 17 and abs(y - icon[1]) <= 17:
            dispatch(win, ("focus", ""), ("cursor.move", f"x={x},y={y}"))
            return
    dispatch(win, ("focus", ""))


def transition(mode, pid=None):
    """Return None only when the launcher should start Foot directly."""
    win = client()
    if mode == "--hide" and (not win or win["pid"] != pid):
        return False
    monitors = read("monitors")
    monitor = next(m for m in monitors if m["focused"])
    workspace = int(monitor["activeWorkspace"]["id"])
    if workspace < 1:
        return False if win else None
    hidden = win and win["workspace"]["name"] == PARKED
    here = win and win["workspace"].get("id") == workspace
    hide = mode == "--hide" or (mode == "--bar" and here)
    if hide and not here:
        return False
    point = anchor(monitor)
    x, y, w, h = bounds(monitor)
    if point is None and mode == "--hide":
        return False
    if point is None and mode == "--bar":
        cursor = read("cursorpos")
        point = (cursor["x"], cursor["y"])
    animate = point is not None and read("getoption", "animations:enabled").get(
        "bool", True
    )
    if animate:
        # Foot needs a nonzero grid. Keep its small starting rectangle on screen.
        sx = max(x, min(x + w - 80, point[0] - 40))
        sy = max(y, min(y + h - 48, point[1] - 24))
    state = RUNTIME / "placement.json"
    if not win:
        if not animate:
            return None
        args = [str(LAUNCHER), "--foot"]
        resume_id = os.getenv("STATIK_CARD_RESUME", "")
        if re.fullmatch(r"(local|youtube)-[a-f0-9]{24}", resume_id):
            args = ["env", f"STATIK_CARD_RESUME={resume_id}", *args]
        command = shlex.join(args)
        rules = f"float=true,size={{80,48}},move={{{sx - x},{sy - y}}}"
        if (
            ctl(
                "eval",
                f"hl.exec_cmd({json.dumps(command, ensure_ascii=False)}, {{{rules}}})",
            )
            != "ok"
        ):
            return None
        for _ in range(65):
            time.sleep(0.04)
            win = client()
            if win:
                time.sleep(0.06)
                dispatch(win, ("window.float", 'action="off",'))
                focus(win, point if mode == "--bar" else None)
                return True
        return False
    if hide:
        if win.get("fullscreen"):
            return False
        state.write_text(
            json.dumps(
                {k: win[k] for k in ("address", "pid", "floating", "at", "size")}
            )
        )
        try:
            if animate:
                dispatch(
                    win, ("window.float", 'action="on",'), *geometry(sx, sy, 80, 48)
                )
                time.sleep(0.31)
            dispatch(win, ("window.move", f'workspace="{PARKED}",follow=false,'))
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if animate:
                if win["floating"]:
                    dispatch(win, *geometry(*win["at"], *win["size"]))
                else:
                    dispatch(win, ("window.float", 'action="off",'))
            raise
        # Leave keyboard focus on the visible desktop, never inside the parked workspace.
        if read("activeworkspace")["name"] == PARKED:
            ctl("eval", f'hl.dispatch(hl.dsp.focus({{workspace="{workspace}"}}))')
        return True
    if hidden:
        try:
            saved = json.loads(state.read_text())
            floating = (
                saved["pid"] == win["pid"]
                and saved["address"] == win["address"]
                and saved["floating"]
            )
        except (OSError, KeyError, ValueError, TypeError):
            floating = False
        if animate:
            dispatch(win, ("window.float", 'action="on",'), *geometry(sx, sy, 80, 48))
        dispatch(win, ("window.move", f'workspace="{workspace}",follow=false,'))
        if animate:
            time.sleep(0.045)
        if floating:
            left, top = map(int, saved["at"])
            width, height = map(int, saved["size"])
            width, height = min(width, w), min(height, h)
            dispatch(
                win,
                *geometry(
                    max(x, min(left, x + w - width)),
                    max(y, min(top, y + h - height)),
                    width,
                    height,
                ),
            )
        else:
            dispatch(win, ("window.float", 'action="off",'))
        state.unlink(missing_ok=True)
    focus(win, point if mode == "--bar" else None)
    return True


def main():
    mode = sys.argv[1]
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (RUNTIME / "motion.lock").open("a") as lock:
        # Serialize rapid clicks so a restore during the shrink is honored.
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            result = transition(mode, int(sys.argv[2]) if mode == "--hide" else None)
            if result is not None:
                return 0 if result else 1
        except (
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            StopIteration,
            subprocess.SubprocessError,
        ):
            if mode == "--hide" or (RUNTIME / "control").exists():
                return 1
        if mode == "--hide":
            return 1
        os.execl(LAUNCHER, str(LAUNCHER), "--foot")


if __name__ == "__main__":
    sys.exit(main())
