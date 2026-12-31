"""Maintain STATIK widget identity and migrate launchers from source installs."""

import json
import re
import shutil
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

DEFAULT_ID = "statik.player"
WIDGET_NAMES = {"STATIK", "STATIK Mini Player"}


def manifests(folder):
    if folder.is_symlink():
        return {}
    try:
        data = json.loads((folder / "manifest.json").read_text())
        if (
            isinstance(data, dict)
            and data.get("id") == folder.name
            and data.get("name") in WIDGET_NAMES
        ):
            return data
    except (OSError, TypeError, ValueError):
        pass
    return {}


def installed_id():
    root = Path.home() / ".config/omarchy/plugins"
    if not (root / DEFAULT_ID).exists():
        for folder in sorted(root.glob("*.ytm")):
            if re.fullmatch(r"[a-zA-Z0-9_-]+\.ytm", folder.name) and manifests(folder):
                return folder.name
    return DEFAULT_ID


def stage_widget(source: Path):
    plugin_id = installed_id()
    root = Path.home() / ".config/omarchy/plugins"
    root.mkdir(parents=True, exist_ok=True)
    destination = root / plugin_id
    if destination.is_symlink():
        raise OSError("The STATIK widget directory is a symlink.")
    if destination.exists():
        old = manifests(destination)
        if not (
            old.get("name") == "STATIK"
            and old.get("author") == "STATIK contributors"
            and "/.local/bin/statik" in (destination / "BarWidget.qml").read_text()
        ):
            return plugin_id
        if (destination / "i18n").is_symlink():
            raise OSError("The STATIK translation directory is a symlink.")

    with TemporaryDirectory(dir=root, prefix=".statik-") as temporary:
        staged = Path(temporary) / plugin_id
        shutil.copytree(source, staged)
        for name in ("manifest.json", "BarWidget.qml"):
            path = staged / name
            path.write_text(path.read_text().replace(DEFAULT_ID, plugin_id))
        if destination.exists():
            # Keep the directory identity and layout entry. Publish the manifest last.
            (destination / "i18n").mkdir(exist_ok=True)
            for name in (
                "BarWidget.qml",
                "ExpandButton.qml",
                "turntable.png",
                "LICENSE",
                "NOTICE.md",
                "install.html",
                "i18n/en.json",
                "manifest.json",
            ):
                (staged / name).replace(destination / name)
        else:
            staged.rename(destination)
    return plugin_id


def is_source_launcher(link: Path):
    if not link.is_symlink():
        return False
    try:
        target = link.resolve(strict=True)
        with target.with_name("pyproject.toml").open("rb") as f:
            project = tomllib.load(f)["project"]
        return (
            target.name == "ytm"
            and project["name"] == "ytm-tui"
            and target.with_name("app.py").is_file()
        )
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        return False


def migrate_launchers(*, native=False):
    """Remove aliases only when they point to a recognized STATIK installation."""
    home = Path.home()
    bin_dir = home / ".local/bin"
    names = ("statik", "ytm", "statik-player") if native else ("statik", "ytm")
    removed = set()
    for name in names:
        link = bin_dir / name
        if is_source_launcher(link):
            link.unlink()
            removed.add(name)
    desktop = home / ".local/share/applications/YTM.desktop"
    if native and desktop.is_file() and not desktop.is_symlink():
        lines = desktop.read_text().splitlines()
        if any(f'Exec="{bin_dir / name}" --window' in lines for name in removed):
            desktop.unlink()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--native-launcher"]:
        migrate_launchers(native=True)
    elif sys.argv[1:2] == ["--source-launcher"]:
        migrate_launchers()
    elif sys.argv[1:2] == ["--stage-widget"]:
        print(stage_widget(Path(sys.argv[2])))
    else:
        print(installed_id())
