"""Select an installed browser without reading profiles or launching anything."""

import os
import subprocess
from pathlib import Path
from shutil import which

BROWSERS = {
    "brave": ("brave", "brave-browser", "brave-bin", "brave-browser-beta"),
    "chromium": ("chromium", "chromium-browser"),
    "chrome": ("google-chrome-stable", "google-chrome", "google-chrome-beta"),
    "firefox": ("firefox", "firefox-developer-edition", "firefox-esr"),
    "edge": ("microsoft-edge-stable", "microsoft-edge", "microsoft-edge-beta"),
    "vivaldi": ("vivaldi", "vivaldi-stable"),
    "opera": ("opera", "opera-developer"),
}


def desktop_browser():
    command = (
        ["omarchy-cmd-default-browser"]
        if which("omarchy-cmd-default-browser")
        else ["xdg-settings", "get", "default-web-browser"]
    )
    try:
        desktop = (
            subprocess.check_output(
                command, text=True, stderr=subprocess.DEVNULL, timeout=5
            )
            .strip()
            .lower()
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    if not desktop.endswith(".desktop"):
        return None
    for browser, executables in BROWSERS.items():
        if browser in desktop and any(which(name) for name in executables):
            return browser
    return None


def browser_for_sign_in():
    """Return the cookie reader engine and the corresponding URL launcher."""
    if engine := desktop_browser():
        return engine, "xdg-open"
    if executable := which("firefox"):
        return "firefox", executable
    return None, None


def native_profile(engine, launcher):
    """Keep the packaged player's dedicated profile for the Firefox fallback."""
    if (
        os.getenv("STATIK_NATIVE") != "1"
        or engine != "firefox"
        or launcher == "xdg-open"
    ):
        return None
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return (data / "statik/firefox").resolve()


def sign_in_command(url):
    engine, launcher = browser_for_sign_in()
    if profile := native_profile(engine, launcher):
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        return [launcher, "--profile", str(profile), url]
    return [launcher or "xdg-open", url]
