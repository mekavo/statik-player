import os
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, OptionList, Static
from textual.widgets.option_list import Option

from cover_widget import CoverImage
from music import details, kind, label, title
from sound import BANDS, PRESETS
from startup import LOGO


class PlaylistDialog(ModalScreen):
    BINDINGS: ClassVar = [("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    PlaylistDialog {align:center middle; background:#090b12 75%;}
    PlaylistDialog Vertical {width:60; max-width:94%; height:auto; max-height:80%; padding:1 2; background:$cover-bar; border: round $cover-accent;}
    PlaylistDialog OptionList {height:14;}
    PlaylistDialog Static {color:$cover-accent; margin-bottom:1;}
    """

    def __init__(self, playlists=None, heading="Create a private playlist"):
        super().__init__()
        self.playlists = playlists
        self.heading = heading

    def compose(self):
        with Vertical():
            if self.playlists is None:
                yield Static(self.heading + "   ·   Esc cancels")
                yield Input(placeholder="Playlist name", max_length=100)
            else:
                yield Static("Add song to playlist   ·   Esc cancels")
                yield OptionList(*(Text(title(x)) for x in self.playlists))

    def action_cancel(self):
        self.dismiss(None)

    def on_input_submitted(self, event):
        event.stop()
        if event.value.strip():
            self.dismiss(event.value.strip())

    def on_option_list_option_selected(self, event):
        event.stop()
        self.dismiss(self.playlists[event.option_index])


class LibraryFilter(ModalScreen):
    """Filter the open view and sidebar playlists without network requests."""

    DEFAULT_CSS = """
    LibraryFilter {align:center middle; background:#090b12 55%;}
    LibraryFilter Vertical {width:72; max-width:96%; height:24; max-height:90%; background:$cover-bar; border:round $cover-accent;}
    LibraryFilter OptionList {height:1fr;}
    """

    def __init__(self, items, playlists):
        super().__init__()
        self.rows = []
        for item in [*items, *playlists]:
            if kind(item):
                text = "  ".join((title(item), details(item), label(item.get("album"))))
                self.rows.append((text.casefold(), text, item))

    def compose(self):
        with Vertical():
            yield Input(placeholder="Filter this view and playlists · Esc closes")
            yield OptionList()

    def on_mount(self):
        self.filter("")
        self.query_one(Input).focus()

    def filter(self, query):
        terms = query.casefold().split()
        self.matches = [
            (text, item)
            for key, text, item in self.rows
            if all(term in key for term in terms)
        ]
        box = self.query_one(OptionList)
        box.set_options(
            [
                Option(Text(text, no_wrap=True, overflow="ellipsis"))
                for text, _ in self.matches[:100]
            ]
        )
        box.highlighted = 0 if self.matches else None

    def on_input_changed(self, event):
        event.stop()
        self.filter(event.value)

    def on_input_submitted(self, event):
        event.stop()
        self.choose()

    def choose(self):
        i = self.query_one(OptionList).highlighted
        if i is not None and i < len(self.matches):
            self.dismiss(self.matches[i][1])

    def on_option_list_option_selected(self, event):
        event.stop()
        self.choose()

    def on_key(self, event):
        event.stop()
        if event.key == "escape":
            self.dismiss(None)
        elif self.query_one(Input).has_focus and event.key in ("down", "up"):
            box = self.query_one(OptionList)
            if event.key == "down":
                box.action_cursor_down()
            else:
                box.action_cursor_up()


class Folders(DirectoryTree):
    def filter_paths(self, paths):
        return (p for p in paths if not p.name.startswith(".") and p.is_dir())


class FolderPicker(ModalScreen):
    BINDINGS: ClassVar = [("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    FolderPicker {align:center middle; background:#08080a 65%;}
    FolderPicker Vertical {width:76; height:26; max-width:95%; max-height:95%; background:$cover-bar; border:round $cover-accent; padding:0 1;}
    FolderPicker Folders {height:1fr;}
    FolderPicker Button {width:1fr; height:3; background:$cover-accent; color:$cover-base;}
    FolderPicker Static {height:auto; color:$cover-detail;}
    """

    def __init__(self, folder):
        super().__init__()
        self.folder = Path(folder) if folder else None

    def compose(self):
        try:
            home = Path.home()
        except RuntimeError:
            home = Path("/")
        root = self.folder if self.folder and self.folder.is_dir() else home
        with Vertical():
            yield CoverImage(LOGO, id="setup-logo")
            yield Static("Set up your library  ·  Choose a folder or enter its path")
            yield Input(str(self.folder or home / "Music"), id="folder-path")
            yield Folders(root if root.is_dir() else Path("/"))
            yield Button("Use this folder", id="choose")
            yield Static(
                "Includes subfolders and local playlists. Esc cancels.", id="feedback"
            )

    def action_cancel(self):
        self.dismiss(None)

    def on_directory_tree_directory_selected(self, event):
        self.query_one(Input).value = str(event.path)

    def on_input_submitted(self, event):
        event.stop()
        self.confirm()

    def on_button_pressed(self, event):
        self.confirm()

    def confirm(self):
        value = self.query_one(Input).value.strip()
        feedback = self.query_one("#feedback", Static)
        try:
            path = Path(value).expanduser()
        except (OSError, RuntimeError, ValueError):
            path = Path(".")
        if not path.is_absolute():
            feedback.update("Enter an absolute path or choose a folder.")
            return
        try:
            readable = path.is_dir() and os.access(path, os.R_OK | os.X_OK)
        except (OSError, ValueError):
            readable = False
        if not readable:
            feedback.update("Choose an existing folder you have permission to read.")
            return
        self.dismiss(path)


class Actions(ModalScreen):
    """Keyboard and mouse menu shared by tracks, mixes and listening stats."""

    BINDINGS: ClassVar = [("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    Actions {align:center middle; background:#090b12 55%;}
    Actions Vertical {width:54; max-width:96%; height:auto; max-height:90%; padding:1 2; background:$cover-bar; border:round $cover-accent;}
    Actions.stats > Vertical {width:72; height:22;}
    Actions #stats-summary {height:1fr;}
    Actions Static {height:auto; color:$cover-accent; text-style:bold; margin-bottom:1;}
    Actions #action-heading {max-height:16;}
    Actions OptionList {height:auto; max-height:12;}
    """

    def __init__(self, heading, choices, stats=False, initial=0):
        super().__init__(classes="stats" if stats else "")
        self.heading = heading
        self.choices = choices
        self.initial = initial

    def on_mount(self):
        self.query_one(OptionList).highlighted = self.initial

    def compose(self):
        with Vertical():
            if self.has_class("stats"):
                with VerticalScroll(id="stats-summary"):
                    yield Static(self.heading, markup=False)
            else:
                yield Static(self.heading, id="action-heading", markup=False)
            yield OptionList(*(Text("  " + text) for key, text in self.choices))

    def action_cancel(self):
        self.dismiss(None)

    def on_click(self, event):
        if event.widget is self:
            self.dismiss(None)

    def on_option_list_option_selected(self, event):
        event.stop()
        self.dismiss(self.choices[event.option_index][0])


class Equalizer(ModalScreen):
    """Preview changes immediately and commit only on Save."""

    BINDINGS: ClassVar = [
        ("escape", "cancel", "Cancel"),
        ("left", "lower", "Lower"),
        ("right", "raise_band", "Raise"),
    ]
    DEFAULT_CSS = """
    Equalizer {align:center middle; background:#090b12 60%;}
    Equalizer Vertical {width:56;max-width:98%;height:auto;max-height:98%;padding:0 1;background:$cover-bar;border:round $cover-accent;}
    Equalizer Static {height:1;color:$cover-accent;text-style:bold;}
    Equalizer OptionList {height:8;}
    Equalizer #eq-buttons {height:3;align:center middle;}
    Equalizer Button {min-width:6;width:1fr;border:none;margin:0 1;background:$cover-field;color:$cover-detail;}
    Equalizer #eq-save {background:$cover-accent;color:$cover-base;}
    """

    def __init__(self, sound):
        super().__init__()
        self.original = sound.gains
        self.gains = sound.gains

    def compose(self):
        with Vertical():
            yield Static("EQUALIZER   ·   ← → adjust   ·   Esc cancels")
            yield OptionList()
            with Horizontal(id="eq-buttons"):
                yield Button("−", id="eq-less")
                yield Button("+", id="eq-more")
                yield Button("Flat", id="eq-flat")
                yield Button("Save", id="eq-save")

    def on_mount(self):
        self.render_bands()
        self.query_one(OptionList).focus()

    def render_bands(self):
        preset = next(
            (name for name, v in PRESETS.items() if v == self.gains), "Custom"
        )
        rows = [
            Text(f"  Preset    ‹ {preset} ›", style="bold"),
            Option("", disabled=True),
        ]
        for freq, value in zip(BANDS, self.gains, strict=True):
            label = f"{freq // 1000} kHz" if freq >= 1000 else f"{freq} Hz"
            bar = "─" * (6 + value) + "●" + "─" * (6 - value)
            rows.append(Text(f"  {label:>6}    {bar}    {value:+d} dB"))
        box = self.query_one(OptionList)
        i = box.highlighted or 0
        box.set_options(rows)
        box.highlighted = i

    def change(self, delta):
        i = self.query_one(OptionList).highlighted or 0
        if i == 0:
            presets = list(PRESETS.values())
            index = presets.index(self.gains) if self.gains in presets else 0
            self.gains = presets[(index + delta) % len(presets)]
        elif i >= 2:
            gains = list(self.gains)
            gains[i - 2] = max(-6, min(6, gains[i - 2] + delta))
            self.gains = tuple(gains)
        self.preview()

    def preview(self):
        self.app.player.configure_filters(gains=self.gains)
        self.render_bands()

    def action_lower(self):
        if self.query_one(OptionList).has_focus:
            self.change(-1)

    def action_raise_band(self):
        if self.query_one(OptionList).has_focus:
            self.change(1)

    def on_option_list_option_selected(self, event):
        event.stop()
        if event.option_index == 0:
            self.change(1)

    def on_button_pressed(self, event):
        event.stop()
        if event.button.id == "eq-save":
            self.dismiss(self.gains)
        elif event.button.id == "eq-flat":
            self.gains = PRESETS["Flat"]
            self.preview()
        else:
            self.change(1 if event.button.id == "eq-more" else -1)

    def action_cancel(self):
        self.app.player.configure_filters(gains=self.original)
        self.dismiss(None)
