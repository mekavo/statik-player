import asyncio
import os
import random
import subprocess
import sys
from bisect import bisect_right
from collections import Counter
from pathlib import Path
from time import monotonic
from urllib.parse import quote

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option
from yt_dlp.cookies import CookieLoadError
from ytmusicapi import LikeStatus, YTMusic

import commands
import companion
import library
import local_music
import resume
from art import artwork
from browser_session import sign_in_command
from cover_widget import CoverImage, get_cell_size, tmux_supports_sixel
from desktop import mini_window, window_owner
from dialogs import Actions, Equalizer, FolderPicker, LibraryFilter, PlaylistDialog
from listening import Listening
from meter import AudioMeter
from mixes import MixControls
from music import (
    API_ERRORS,
    allow_browser,
    approved_browser,
    browser,
    connect,
    cover,
    details,
    episode,
    fetch,
    kind,
    label,
    lyric_rows,
    playlist_id,
    title,
)
from palette import DEFAULT
from player import RUNTIME, Player
from sound import RATES, Sound
from startup import LOGO, Startup
from volume import OutputVolume

DIM = "#b4b8c7"
WHITE = "#f6f6fc"
LINK = "https://music.youtube.com/"
NAV = [
    "Home",
    "Explore",
    "Queue",
    "Liked Music",
    "Songs",
    "Albums",
    "Artists",
    "History",
    "My Mix",
    "Podcasts",
]
ICONS = ["⌂", "◈", "≡", "♥", "♫", "◉", "♙", "↺", "✦", "◉"]
HELP = """  STATIK   /   GETTING STARTED
  Ctrl+K   Find commands   F5   Equalizer
  F6   Podcast speed   [ / ]   Move upcoming track
  Drag upcoming tracks in Queue to reorder them.
  F2   Switch between Local and YouTube Music
  F3   Choose a local folder · f rescans it
  Local reads audio and M3U, M3U8 and PLS playlists.
  c Create   A Add   C Copy playlist   R Rename
  [ / ] Move a track   d Remove from playlist
  Edits only affect STATIK playlists, never audio files.
  Press i to reconnect in your browser. Leave the tab open
  until Signed in appears. Home refreshes saved results.
  Select Resume to continue your queue after a restart.

  LIBRARY
  /   Search all music       Tab   Switch pane
  ↑↓  Move    Enter   Open or play    Esc   Back
  Ctrl+F   Filter this view and your playlists
  g   Mix options · E   Endless Play · S   Statistics
  Right-click a track or press F4 for song actions
  Podcasts   Search with podcast: or episode:
  Episodes   ← 15s back · → 30s forward
  My Mix   Radio picks from recent listening history
  h   Home    u   Queue    f   Refresh
  a   View album    t   Artist    r   Song radio
  c   New private playlist    A   Add to playlist
  b   Open selection on web    i   Browser sign-in

  PLAYBACK
  Space   Play / pause     n / p   Next / previous
  ← →     Seek 10 seconds     + / −   Volume
  v   Wave / stereo / history / spectrum / off
  m   Mini-player · m again to return
  H   Close window · Reopen from the bar
  y   Follow timed lyrics when available
  + / − changes system volume for all apps
  Click or drag the timeline to seek · M to mute
  x   Play next    j   Jump to playing track
  z   Sleep timer · 15 / 30 / 45 / 60 / 90 min / off
  e   Add to queue    d   Remove upcoming track
  s   Shuffle / undo    l   Repeat off / all / one
  L   Like / unlike selected song    y   Lyrics

  ?   Close help        q   Quit and stop playback"""


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}:{seconds:02d}"


def clean(value):
    return " ".join(str(value or "").split())


def clipped(value, width):
    text = Text(clean(value))
    text.truncate(max(1, width), overflow="ellipsis")
    return text.plain


def row(item, index, section, width=68, queue_index=None):
    width = max(12, width - 2)
    text = Text(no_wrap=True, overflow="ellipsis")
    if section:
        text.append("  " + clipped(section, width - 2) + "\n", "bold")
    current = index == queue_index
    prefix = f"▶{index + 1:02}  " if current else f" {index + 1:02}  "
    room = width - len(prefix)
    text.append(prefix, f"bold {WHITE}" if current else DIM)
    text.append(clipped(title(item), room), f"bold {WHITE}")
    duration = item.get("duration") or item.get("length")
    badge = clean(
        duration
        or (kind(item) if kind(item) != "Song" and details(item) != kind(item) else "")
    )
    if len(badge) + 4 > room:
        badge = ""
    description = details(item)
    if episode(item) and item.get("date"):
        description = f"{item['date']} · {description}"
    meta = Text(clipped(description, room - len(badge) - 2))
    text.append("\n" + " " * len(prefix) + meta.plain, DIM)
    if badge:
        text.append(
            " " * (room - meta.cell_len - len(badge)) + badge,
            "bold" if not duration else "",
        )
    if queue_index is not None and index < queue_index:
        text.stylize("dim")
    return Option(text, disabled=not kind(item) or item.get("isAvailable") is False)


class MusicList(OptionList):
    """Move immediately, then coast briefly after a burst of wheel input."""

    wheel_lines = 4
    acceleration = 1
    last_wheel = 0.0
    direction = burst = 0
    glide_timer = None

    def stop_glide(self):
        self.direction = self.burst = 0
        if self.glide_timer is not None:
            self.glide_timer.stop()
            self.glide_timer = None

    def wheel(self, event, direction):
        if event.ctrl or event.shift or not self.allow_vertical_scroll:
            return
        event.prevent_default()
        event.stop()
        now = monotonic()
        if direction != self.direction or now - self.last_wheel > 0.12:
            self.stop_glide()
        self.burst = min(self.burst + 1, 4)
        self.last_wheel = now
        self.direction = direction
        boost = (self.burst - 1) * self.acceleration
        target = self.scroll_y + direction * (self.wheel_lines + boost)
        self.scroll_to(y=target, animate=False, immediate=True)
        if not 0 < self.scroll_y < self.max_scroll_y:
            self.stop_glide()
        elif boost:
            self.origin = self.scroll_y
            # Longer flicks carry farther and slow down more gradually.
            self.travel = direction * round(boost * (2.5 + self.burst / 2))
            self.glide_duration = 0.12 + 0.05 * self.burst
            if self.glide_timer is None:
                self.glide_timer = self.set_interval(1 / 60, self.coast)

    def coast(self):
        if self.glide_timer is None:
            return
        # Time-based easing keeps the distance stable even if a frame is late.
        elapsed = monotonic() - self.last_wheel
        # Avoid a second redraw between closely spaced wheel events.
        if elapsed < 0.020:
            return
        progress = min(1, (elapsed - 0.020) / self.glide_duration)
        target = self.origin + round(self.travel * progress * (2 - progress))
        if target != self.scroll_y:
            self.scroll_to(y=target, animate=False, immediate=True)
        if progress >= 1 or not 0 < self.scroll_y < self.max_scroll_y:
            self.stop_glide()

    def on_mouse_down(self, event):
        self.stop_glide()

    def on_key(self, event):
        self.stop_glide()

    def clear_options(self):
        self.stop_glide()
        return super().clear_options()

    def on_mouse_scroll_up(self, event):
        self.wheel(event, -1)

    def on_mouse_scroll_down(self, event):
        self.wheel(event, 1)


class TrackList(MusicList):
    dragging_index = None
    moved = False

    def on_mouse_down(self, event):
        self.moved = False
        self.dragging_index = None
        self.stop_glide()
        if event is None:
            return
        i = event.style.meta.get("option")
        if (
            event.button == 1
            and self.app.page[0] == "Queue"
            and i is not None
            and i > self.app.index
        ):
            self.dragging_index = i
            self.drag_item = self.app.items[i]
            self.capture_mouse()

    def on_mouse_move(self, event):
        if self.dragging_index is None:
            return
        target = event.style.meta.get("option")
        if target is not None and target != self.dragging_index:
            self.moved = True
            if target > self.app.index and target < len(self.app.queue):
                self.highlighted = target

    def on_mouse_up(self, event):
        if self.dragging_index is None:
            return
        self.release_mouse()
        i, self.dragging_index = self.dragging_index, None
        target = event.style.meta.get("option")
        if target is not None and target != i:
            self.moved = True
            if i < len(self.app.queue) and self.app.queue[i] is self.drag_item:
                self.app.move_queue(i, target)

    def on_click(self, event):
        if self.moved:
            event.prevent_default()
            event.stop()
            self.moved = False
            return
        if event.button == 3:
            event.stop()
            event.prevent_default()
            self.stop_glide()
            index = event.style.meta.get("option")
            if (
                index is not None
                and index < len(self.app.items)
                and not self.options[index].disabled
            ):
                self.highlighted = index
                self.app.song_menu(self.app.items[index])
            return

    # Three standard tracks per notch, accelerating to five.
    wheel_lines = 9
    acceleration = 2

    def on_resize(self):
        if (
            self.app.items
            and self.app.page[0] != "Lyrics"
            and self.size.width != self.app.row_width
        ):
            self.app.show_rows(self.app.items, self.highlighted)


class PlaybackButton(Static):
    def on_click(self, event):
        if event.button == 1:
            event.stop()
            self.app.control(self.id.removeprefix("volume-"))


class Timeline(Static):
    """Render and seek using the same cells, excluding the two time labels."""

    def on_resize(self):
        if hasattr(self.app, "player"):
            # Widget resize events can arrive after the app's size changes.
            if self.app.has_class("small") != (self.app.size.width < 68):
                self.app.layout_size()
            else:
                self.app.draw_player()

    def target(self, x):
        p = self.app.player
        if (
            self.size.width < 2
            or p.duration <= 0
            or p.state not in ("Playing", "Buffering")
        ):
            return None
        fraction = max(0, min(1, x / (self.size.width - 1)))
        return min(p.duration * fraction, max(0, p.duration - 0.1))

    dragging = False
    preview_position = None

    def on_mouse_down(self, event):
        if event.button == 1 and self.target(event.x) is not None:
            event.stop()
            self.dragging = True
            self.drag_track = self.app.current
            self.capture_mouse()
            self.on_mouse_move(event)

    def on_mouse_move(self, event):
        target = self.target(event.x)
        self.tooltip = f"Seek to {clock(target)}" if target is not None else None
        if self.dragging:
            self.preview_position = target
            self.app.draw_timeline()

    def on_mouse_up(self, event):
        if self.dragging and event.button == 1:
            event.stop()
            self.release_mouse()
            self.dragging = False
            self.preview_position = None
            target = self.target(event.x)
            if target is not None and self.drag_track is self.app.current:
                self.app.seek(target, "absolute+exact")
            self.drag_track = None
            self.app.draw_timeline()


class SourceButton(Static):
    def on_click(self, event):
        if event.button == 1:
            self.app.switch_source()


class HideButton(Static):
    def on_click(self, event):
        if event.button == 1:
            event.stop()
            self.app.hide_window()


class SettingsLink(Static):
    def on_click(self, event):
        if event.button == 1:
            self.app.open_web("settings")


class Music(MixControls, App):
    CSS_PATH = "theme.tcss"
    TITLE = "STATIK"
    COMMAND_PALETTE_BINDING = "ctrl+k"
    COMMAND_PALETTE_DISPLAY = "Ctrl+K"

    def action_command_palette(self):
        if not isinstance(self.screen, ModalScreen):
            super().action_command_palette()

    def get_system_commands(self, screen):
        return commands.commands(self, screen)

    def open_route(self, route):
        if self.mini:
            self.toggle_mini()
        if self.query_one("#help").display:
            self.run_shortcut("question_mark")
        self.go(route, reset=True)

    def run_shortcut(self, key):
        if self.mini and key in ("slash", "ctrl+f", "u", "h", "y", "a", "t", "r", "f"):
            self.toggle_mini()
        if self.search.has_focus:
            self.listing.focus()
        if self.query_one("#help").display and key != "question_mark":
            self.on_key(events.Key("question_mark", None))
        self.on_key(
            events.Key(key.lower() if key in ("F2", "F4", "F5", "F6") else key, None)
        )

    def move_queue(self, old, new):
        if (
            self.page[0] != "Queue"
            or not self.index < old < len(self.queue)
            or not self.index < new < len(self.queue)
        ):
            self.notify("Only upcoming tracks can move")
            return
        self.queue.insert(new, self.queue.pop(old))
        self.queue_changed("Queue reordered")
        self.listing.highlighted = new

    def save_sound(self):
        try:
            self.sound.save()
        except OSError:
            self.notify("Sound changed for this session only.", severity="warning")

    def equalizer(self):
        def save(gains):
            if gains is not None:
                self.sound.gains = gains
                self.save_sound()
                self.notify("Equalizer · " + self.sound.preset)
                self.draw_player()

        self.push_screen(Equalizer(self.sound), save)

    def speed_menu(self):
        options = [
            (r, ("●  " if self.sound.rate == r else "   ") + f"{r:g}×") for r in RATES
        ]
        menu = Actions(
            "Podcast speed   ·   Music stays at 1×",
            options,
            initial=RATES.index(self.sound.rate),
        )
        self.push_screen(menu, self.set_podcast_rate)

    def set_podcast_rate(self, rate):
        if rate in RATES:
            self.sound.rate = rate
            self.save_sound()
            if episode(self.current):
                self.player.set_rate(rate)
            self.notify(f"Podcast speed · {rate:g}×")
            self.draw_player()

    def seek(self, value, mode):
        self.stats.last = None
        self.player.command("seek", value, mode)
        if self.mpris:
            pos = value if mode == "absolute+exact" else self.player.position + value
            self.mpris.Seeked(round(max(0, min(pos, self.player.duration)) * 1_000_000))

    def on_app_focus(self):
        if hasattr(self, "meter"):
            self.call_after_refresh(self.meter.sync_power)
        self.check_sixel()

    def on_app_blur(self):
        if hasattr(self, "meter"):
            self.call_after_refresh(self.meter.sync_power)
        self.check_sixel()

    tmux_sixel = False
    _sixel_probe_running = False

    def check_sixel(self):
        if (
            not self.is_headless
            and os.environ.get("STATIK_SESSION") == "1"
            and not self._sixel_probe_running
        ):
            self._sixel_probe_running = True
            self.run_worker(self.refresh_sixel(), group="sixel")

    async def refresh_sixel(self):
        try:
            supported = await asyncio.to_thread(tmux_supports_sixel)
            if supported != self.tmux_sixel:
                self.tmux_sixel = supported
                for screen in self.screen_stack:
                    for widget in screen.query(CoverImage):
                        widget.refresh()
        finally:
            self._sixel_probe_running = False

    colors = DEFAULT.variables()

    def get_theme_variable_defaults(self):
        return {**super().get_theme_variable_defaults(), **self.colors}

    def apply_palette(self, palette):
        colors = palette.variables()
        if self.colors == colors:
            return
        self.colors = colors
        self.refresh_css(animate=False)
        self.preview()
        self.draw_player()

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            with Horizontal(id="brand"):
                yield CoverImage(LOGO.with_name("turntable.png"), id="brand-deck")
                yield Static("STATIK", id="wordmark")
            yield Input(
                placeholder="/   Search songs, albums, artists and podcasts",
                id="search",
            )
            yield SourceButton("F2 · YouTube", id="source", markup=False)
            yield Static("Connecting…", id="account", markup=False)
            if os.getenv("STATIK_DEDICATED") and os.getenv(
                "HYPRLAND_INSTANCE_SIGNATURE"
            ):
                button = HideButton("×", id="hide")
                button.tooltip = "Close window (Shift+H) · playback continues"
                yield button
        with Horizontal(id="body"):
            yield MusicList(id="nav")
            with Vertical(id="center"):
                yield Static("Home", id="heading", markup=False)
                yield TrackList(id="songs")
                with VerticalScroll(id="help"):
                    yield SettingsLink(
                        "  ↗ YouTube Music settings  [B]",
                        id="settings",
                        markup=False,
                    )
                    yield CoverImage(LOGO, id="guide-logo")
                    yield Static(HELP, id="guide", markup=False)
            with Horizontal(id="deck"):
                yield CoverImage(id="art")
                with Vertical(id="deck-details"):
                    yield Static("SELECTION", id="caption")
                    yield Static("", id="info", markup=False)
                yield Static("", id="up", markup=False)
        with Vertical(id="transport"):
            with Horizontal(id="now"):
                with Vertical(id="track"):
                    yield Static(id="status", markup=False)
                    yield Static(id="song-title", markup=False)
                    yield Static(id="song-artist", markup=False)
                yield AudioMeter()
            with Horizontal(id="scrub"):
                yield Static("0:00", id="elapsed")
                yield Timeline(id="timeline")
                yield Static("0:00", id="duration")
            with Horizontal(id="controls"):
                yield PlaybackButton("✦ Mix", id="mix")
                yield PlaybackButton("󰒝", id="shuffle")
                yield PlaybackButton("󰒮", id="previous")
                yield PlaybackButton("󰐊", id="toggle")
                yield PlaybackButton("󰒭", id="next")
                yield PlaybackButton("󰑗", id="repeat")
                yield PlaybackButton("󰕾", id="mute")
                yield PlaybackButton("−", id="volume-down")
                yield Static(id="volume", markup=False)
                yield PlaybackButton("+", id="volume-up")
        yield Static(id="keys")
        self.splash = None
        if os.environ.get("STATIK_SPLASH", "0" if self.is_headless else "1") == "1":
            self.splash = Startup()
            yield self.splash

    async def on_event(self, event):
        if (
            isinstance(event, (events.Key, events.MouseDown))
            and getattr(self, "splash", None)
            and self.splash.display
        ):
            self.splash.finish()
            event.stop()
            return
        await super().on_event(event)

    _graphics_timer = None

    def _flush_tmux_graphics(self):
        self._graphics_timer = None
        if self.tmux_sixel:
            self.run_worker(self._redraw_tmux_client(), group="graphics-redraw")

    async def _redraw_tmux_client(self):
        # tmux can retain a SIXEL in its grid but send only the blank backing
        # cells to Foot on partial updates. Replay the grid after the PTY drains.
        try:
            await asyncio.to_thread(
                subprocess.run,
                ["tmux", "refresh-client"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    def _end_update(self):
        # Paint graphics after the cells, but before Textual ends the synchronized
        # update. Foot then presents the text and image as one frame.
        try:
            if self._driver is not None:
                graphics = []
                for widget in self.screen.query(CoverImage):
                    frame = widget.take_graphics()
                    if not frame:
                        continue
                    graphics.append(frame)
                    if (
                        self.tmux_sixel
                        and widget.id != "turntable"
                        and self._graphics_timer is None
                    ):
                        # Coalesce the logo and cover; never replay on a periodic timer.
                        self._graphics_timer = self.set_timer(
                            0.03, self._flush_tmux_graphics
                        )
                if graphics:
                    self._driver.write("".join(graphics))
        finally:
            super()._end_update()

    def on_mount(self):
        if not self.is_headless and os.environ.get("STATIK_SESSION") == "1":
            self.check_sixel()
            # Same-size attaches and detaches need not produce a terminal event.
            self.set_interval(2, self.check_sixel)
        self.loading_timer = None
        self.card_liking = False
        self.card_status = "starting"
        self.card_resume = os.environ.pop("STATIK_CARD_RESUME", "")
        self.popup_image = self.previous_cover = None
        self.buttons = {b.id: b for b in self.query(PlaybackButton)}
        self.track_title = self.query_one("#song-title", Static)
        self.track_artist = self.query_one("#song-artist", Static)
        self.status_line = self.query_one("#status", Static)
        self.timeline = self.query_one(Timeline)
        # The deck has no links. Textual's link highlighting otherwise repaints
        # metadata on mouse enter/leave and resends the adjacent SIXEL image.
        for widget in self.query("#art, #caption, #info, #up"):
            widget.auto_links = False
        self.elapsed = self.query_one("#elapsed", Static)
        self.duration_label = self.query_one("#duration", Static)
        self.volume_label = self.query_one("#volume", Static)
        self.query_one("#volume-down").tooltip = "Lower volume by 5% (−)"
        self.query_one("#volume-up").tooltip = "Raise volume by 5% (+)"
        self.toggle_button = self.query_one("#toggle", PlaybackButton)
        self.query_one(
            "#previous"
        ).tooltip = "Restart before 0:30, otherwise previous track (p)"
        self.query_one("#next").tooltip = "Next track (n)"
        self.nav = self.query_one("#nav", OptionList)
        self.listing = self.query_one("#songs", OptionList)
        self.search = self.query_one(Input)
        self.api = YTMusic()
        self.mpris = None
        self.track_serial = 0
        self.sound = Sound()
        self.player = Player(self.advance, self.notify)
        self.player.configure_filters(gains=self.sound.gains)
        self.output = OutputVolume(self.player, self.draw_volume)
        self.local = False
        self.catalog = None
        self.sleep_minutes = 0
        self.sleep_timer = None
        self.mini = False
        self.window_before = None
        self.queue_dirty = True
        self.lyric_times = []
        self.queue_version = 0
        self.reset_features()
        self.player.progress = self.progress
        self.player.transition = self.transition
        self.items = []
        self.row_width = 0
        self.original_order = None
        self.queue = []
        self.index = -1
        self.repeat = 0
        self.stack = []
        self.page = ("Home", "", "Home")
        self.signed = False
        self.bookmark = self.saved_point = self.playback_api = None
        self.playlists = []
        self.preview_timer = None
        self.last_art = None
        self.cover_palette = None
        self.build_nav()
        self.listing.focus()
        self.meter = self.query_one(AudioMeter)
        self.player.on_battery = self.meter.power.on_battery
        self.meter.sync_power()
        self.player.meter = self.meter.sample
        self.player.meter_interval = self.meter.interval
        self.player.changed = self.playback_changed
        self.draw_player()
        self.layout_size()
        if self.card_resume.startswith("local-"):
            self.run_worker(self.change_source(True), group="source", exclusive=True)
        else:
            self.run_worker(self.login(False), group="auth", exclusive=True)
        self.run_worker(self.listen())
        # Await the volume subscriber on exit so its subprocess pipes close
        # before the terminal event loop shuts down.
        self.volume_task = asyncio.create_task(self.output.watch())
        if (
            not self.is_headless
            and os.environ.get("DBUS_SESSION_BUS_ADDRESS")
            and os.environ.get("STATIK_MPRIS") != "0"
        ):
            from mpris import serve

            self.run_worker(serve(self), group="mpris", exit_on_error=False)

    async def listen(self):
        self.server = await asyncio.start_unix_server(self.remote, RUNTIME / "control")
        async with self.server:
            await self.server.serve_forever()

    async def remote(self, reader, writer):
        try:
            cmd = await asyncio.wait_for(companion.handshake(reader), 2)
            if cmd == b"watch":
                await companion.watch(self, reader, writer)
            elif cmd and cmd.isascii():
                companion.command(self, cmd.decode())
        except (OSError, TimeoutError):
            pass
        finally:
            writer.close()

    async def on_unmount(self):
        self.volume_task.cancel()
        await asyncio.gather(self.volume_task, return_exceptions=True)
        self.checkpoint(force=True)
        if not self.is_headless:
            try:
                companion.remember(self, RUNTIME / "card.json")
            except OSError:
                pass
        await self.player.close()
        (RUNTIME / "control").unlink(missing_ok=True)

    def on_resize(self, event):
        self.check_sixel()
        if hasattr(self, "player"):
            self.layout_size(event.size.width, event.size.height)

    def layout_size(self, width=None, height=None):
        width = width or self.size.width
        height = height or self.size.height
        self.update_search_prompt(width)
        self.set_class(width >= 76, "mix-wide")
        self.set_class(width < 104, "narrow")
        self.set_class(width < 46, "tiny")
        self.set_class(height < 24, "short")
        self.set_class(height < 16, "very-short")
        self.set_class(width < 98, "compact")
        self.set_class(width >= 98 and height >= 24 and not self.mini, "side-deck")
        self.set_class(width < 68, "small")
        self.set_class(width < 78, "compact-header")
        self.query_one("#nav").display = width >= 68 or self.focused is self.nav
        # During resize self.size may still describe the previous viewport.
        self.preview(viewport=(width, height))
        self.draw_player()

    def update_search_prompt(self, width):
        if width < 96:
            self.search.placeholder = "/ Search" if width >= 46 else "/"
        elif self.page[0] == "Podcasts":
            self.search.placeholder = "/ Search podcasts"
        else:
            self.search.placeholder = (
                "/   Search local music" if self.local else "/   Search YouTube Music"
            )

    @property
    def routes(self):
        return local_music.NAV if self.local else NAV

    def switch_source(self):
        if self.mini:
            self.toggle_mini()
        self.run_worker(
            self.change_source(not self.local), group="source", exclusive=True
        )

    def choose_folder(self):
        def picked(path):
            if path:
                self.run_worker(
                    self.change_source(True, path), group="source", exclusive=True
                )

        self.push_screen(FolderPicker(local_music.chosen()), picked)

    async def reset_playback(self):
        for group in ("page", "library", "art", "account-edit"):
            self.workers.cancel_group(self, group)
        self.reset_features()
        if isinstance(self.screen, (Actions, PlaylistDialog, LibraryFilter)):
            self.screen.dismiss(None)
        await self.player.close()
        self.original_order = None
        self.queue = []
        self.index = -1
        self.repeat = 0
        self.queue_dirty = True
        self.saved_point = self.bookmark = self.playback_api = None
        self.track_serial += 1
        self.player.set_rate(1.0)
        self.player.state = "Ready"
        self.player.position = self.player.duration = 0
        self.player.paused = False
        self.player.video = self.player.next_video = None
        self.player.appended = None
        self.last_art = None
        self.popup_image = self.previous_cover = None
        self.cover_palette = None
        self.items = []
        self.lyric_times = []
        self.stack.clear()
        self.listing.clear_options()
        self.preview()
        self.draw_player()

    async def change_source(self, local, folder=None):
        self.checkpoint(force=True)
        self.workers.cancel_group(self, "auth")
        await self.reset_playback()
        self.player.local_files = {} if local else None
        self.workers.cancel_group(self, "card-mix")
        self.card_status = ""
        self.local = local
        self.signed = False
        self.catalog = None
        self.playlists = []
        self.items = []
        self.page = ("Songs", "", "Songs") if local else ("Home", "", "Home")
        self.stack.clear()
        self.listing.clear_options()
        self.query_one("#help").display = False
        self.listing.display = True
        self.listing.focus()
        self.search.value = ""
        self.update_search_prompt(self.size.width)
        self.query_one("#source", Static).update(
            "F2 · Local" if local else "F2 · YouTube"
        )
        self.query_one("#account", Static).update(
            "F3 · Folder" if local else "Connecting…"
        )
        self.build_nav()
        self.preview()
        self.draw_player()
        heading = self.query_one("#heading", Static)
        if not local:
            self.api = YTMusic()
            heading.update("Connecting to YouTube Music…")
            self.run_worker(self.login(False), group="auth", exclusive=True)
            return
        self.api = None
        root = folder or local_music.chosen()
        if not root:
            heading.update("Set up your library · F3 to choose a folder")
            self.choose_folder()
            return
        heading.update("Reading local music…")
        try:
            catalog = await asyncio.to_thread(local_music.Catalog, root)
        except (OSError, RuntimeError):
            heading.update("Folder unavailable · F3 to choose another")
            return
        if folder:
            try:
                library.write(local_music.settings(), {"folder": str(catalog.root)})
            except OSError:
                self.notify("Could not remember your folder.", severity="warning")
        self.catalog = self.api = catalog
        self.player.local_files = catalog.files
        self.bookmark = catalog.path
        self.stats = Listening(self.bookmark)
        self.playlists = catalog.playlists
        self.build_nav()
        self.go("Songs", reset=True)
        await self.restore_song(catalog)
        if not catalog.songs:
            self.notify("No supported audio files found. Press F3 to choose a folder.")

    async def rescan_local(self):
        old = self.catalog
        if old is None:
            return
        try:
            catalog = await asyncio.to_thread(local_music.Catalog, old.root)
        except (OSError, RuntimeError):
            self.notify("Could not rescan your music folder.", severity="warning")
            return
        if not self.is_running or not self.local or self.catalog is not old:
            return

        highlight = self.nav.highlighted
        first_playlist = len(self.routes) + 1
        if highlight is not None and highlight >= first_playlist:
            old_index = highlight - first_playlist
            key = (
                playlist_id(self.playlists[old_index])
                if old_index < len(self.playlists)
                else None
            )
            highlight = next(
                (
                    i
                    for i, p in enumerate(catalog.playlists, first_playlist)
                    if playlist_id(p) == key
                ),
                0,
            )
        self.catalog = self.api = catalog
        self.player.local_files = catalog.files
        if self.playback_api is old:
            self.playback_api = catalog
        self.playlists = catalog.playlists
        self.build_nav()
        if highlight is not None and 0 <= highlight < self.nav.option_count:
            self.nav.highlighted = 0 if highlight == first_playlist - 1 else highlight

        by_id = {song["videoId"]: song for song in catalog.songs}
        current = self.current.get("videoId")
        self.index = (
            sum(track["videoId"] in by_id for track in self.queue[: self.index])
            if current in by_id
            else -1
        )
        self.queue = [
            by_id[track["videoId"]] for track in self.queue if track["videoId"] in by_id
        ]
        self.queue_version += 1
        self.queue_dirty = True
        self.original_order = None
        if current and current not in by_id:
            self.player.video = None
            self.player.duration = 0
            self.player.stop()
        self.update_next()
        self.checkpoint(force=True)

        route, key, name = self.page
        if (
            route == "Playlist"
            and not any(playlist_id(p) == key for p in self.playlists)
            or route in ("Album", "Artist")
            and (route, key) not in catalog.groups
        ):
            self.go("Songs", back=True)
        else:
            self.go(route, key, name, back=True)
        self.preview()
        self.draw_player()

    def build_nav(self):
        opts = [
            Option(
                Text(
                    f" {icon}  {name}", style="bold" if name == "Liked Music" else WHITE
                )
            )
            for icon, name in zip(
                ["♫", "◉", "♙", "≡", "+"] if self.local else ICONS, self.routes
            )
        ]
        opts.append(Option(Text("\n PLAYLISTS", style="bold " + DIM), disabled=True))
        opts.extend(
            Option(
                Text(
                    " " + clean(title(p)),
                    style=WHITE,
                    no_wrap=True,
                    overflow="ellipsis",
                )
            )
            for p in self.playlists
        )
        self.nav.set_options(opts)
        self.nav.highlighted = 0

    async def request_sign_in(self):
        profile = await asyncio.to_thread(browser)
        if not profile:
            self.notify(
                "No supported browser found for YouTube Music sign-in.",
                severity="warning",
            )
            return

        def choose(action):
            if action != "allow":
                return
            try:
                allow_browser(profile)
            except OSError:
                self.notify(
                    "Could not save permission. Browser access remains unchanged.",
                    severity="error",
                )
                return
            self.open_web("")
            self.run_worker(self.login(True), group="auth", exclusive=True)

        engine = profile.partition(":")[0].partition("+")[0]
        self.push_screen(
            Actions(
                f"Allow access to {engine} cookies?\n\n"
                "yt-dlp can read this browser’s cookie store and keyring for YouTube Music. "
                "Permission persists across restarts. Cancel to keep browsing without granting access.",
                [("cancel", "Cancel"), ("allow", "Allow and sign in")],
            ),
            choose,
        )

    async def login(self, wait):
        status = self.query_one("#account", Static)
        status.update("Signing in…" if wait else "Connecting…")
        warning = None
        attempts = 24 if wait else 1
        if wait and not await asyncio.to_thread(browser):
            warning = "No supported browser found for YouTube Music sign-in."
            self.notify(warning, severity="warning")
            attempts = 0
        for attempt in range(attempts):
            try:
                session = await asyncio.to_thread(connect)
            except CookieLoadError:
                session = None
                if wait and warning is None:
                    warning = "Could not read browser cookies. Unlock your keyring or check your browser profile."
                    self.notify(warning, severity="warning", timeout=7)
            except API_ERRORS:
                session = None
            if session:
                api, playlists = session
                profile = await asyncio.to_thread(approved_browser)
                path = getattr(api, "ytm_path", None)
                if not isinstance(path, Path):
                    try:
                        path = await asyncio.to_thread(resume.bookmark_path, api)
                    except API_ERRORS:
                        path = None
                self.checkpoint(force=True)
                # Never carry a queue across an unverified channel boundary.
                same_channel = path is not None and path == self.bookmark
                if not same_channel and (self.signed or self.queue):
                    await self.reset_playback()
                self.api, self.bookmark = api, path
                self.player.streams.set_profile(profile)
                if same_channel:
                    self.playback_api = api
                else:
                    self.stats = Listening(path)
                self.playlists = [x for x in playlists if x.get("playlistId") != "LM"]
                self.card_status = ""
                self.signed = True
                status.update("●  Signed in")
                self.build_nav()
                self.go("Home", reset=True)
                if getattr(self.api, "ytm_cached", False) is True:
                    self.run_worker(
                        self.refresh_library(self.api, self.bookmark),
                        group="library",
                        exclusive=True,
                    )
                await self.restore_song(self.api)
                return
            if wait and attempt + 1 < attempts:
                await asyncio.sleep(5)
        if (
            not wait
            and not self.signed
            and self.card_resume == "play"
            and (folder := local_music.chosen())
        ):
            self.run_worker(
                self.change_source(True, folder), group="source", exclusive=True
            )
            return
        self.card_resume = ""
        self.card_status = "connect"
        status.update("i  Sign in")
        if not self.signed:
            self.go("Home", reset=True)
            if warning is None:
                self.notify(
                    "Your library is disconnected. Press i to reconnect in your browser.",
                    timeout=7,
                )
        elif warning is None:
            self.notify("Could not refresh your browser session.")

    async def refresh_library(self, api, path):
        try:
            playlists = await asyncio.to_thread(api.get_library_playlists, limit=None)
        except API_ERRORS:
            if self.api is api:
                self.notify("Using saved playlists · i to reconnect")
            return
        if self.api is api and isinstance(playlists, list):
            self.playlists = [x for x in playlists if x.get("playlistId") != "LM"]
            selected = self.nav.highlighted
            self.build_nav()
            last = self.nav.option_count - 1 if self.playlists else len(self.routes) - 1
            self.nav.highlighted = min(selected or 0, last)
            if path:
                await asyncio.to_thread(library.cache, path, "Playlists", playlists)

    def go(self, route, key="", name=None, reset=False, back=False):
        if self.local:
            if route == "Choose folder" or not self.catalog:
                self.choose_folder()
                return
            if route == "Home":
                route = "Songs"
        elif route in NAV[3:] and not self.signed:
            self.notify("Press i to connect your YouTube Music library.")
            return
        if reset:
            self.stack.clear()
        elif not back:
            self.stack.append((self.page, self.items, self.listing.highlighted))
        self.lyric_times = []
        self.page = (route, key, name or route)
        self.update_search_prompt(self.size.width)
        if route != "Search":
            self.search.value = ""
        self.items = []
        self.listing.clear_options()
        self.listing.focus()
        self.nav.display = self.size.width >= 68
        if route == "Home" and not self.signed:
            self.workers.cancel_group(self, "page")
            self.query_one("#heading", Static).update("Press i to reconnect your music")
            return
        self.query_one("#heading", Static).update(self.page[2] + "   ·   Loading…")
        self.run_worker(self.load_page(), group="page", exclusive=True)

    async def load_page(self):
        route, key, name = self.page
        path = (
            self.bookmark
            if not self.local
            and route
            in {
                "Home",
                "Liked Music",
                "Songs",
                "Albums",
                "Artists",
                "Playlist",
                "Podcasts",
                "Podcast",
            }
            else None
        )
        cached = await asyncio.to_thread(library.read, path, route, key) if path else []
        if not self.is_running or self.page != (route, key, name):
            return
        if cached:
            self.show_rows(cached)
            self.query_one("#heading", Static).update(name + " · Saved · Refreshing…")
        try:
            if route == "Queue":
                rows = self.queue.copy()
            elif self.local:
                rows = await asyncio.to_thread(self.catalog.fetch, route, key)
            elif route == "Lyrics":
                rows = await asyncio.to_thread(lyric_rows, self.api, key)
            else:
                rows = await asyncio.to_thread(fetch, self.api, route, key)
            if not self.is_running or self.page != (route, key, name):
                return
            if cached and not rows:
                self.query_one("#heading", Static).update(
                    name + " · Saved · f to retry"
                )
                return
            selected = self.listing.highlighted or 0
            self.show_rows(
                rows, self.index if route == "Queue" else (selected if cached else 0)
            )
            if path:
                await asyncio.to_thread(library.cache, path, route, rows, key)
        except API_ERRORS as exc:
            if not self.is_running or self.page != (route, key, name):
                return
            self.query_one("#heading", Static).update(
                name + (" · Saved · f to retry" if cached else " · Could not load")
            )
            if isinstance(exc, OSError | TimeoutError):
                message = (
                    "Could not read this page. Check folder access and press f to retry."
                    if self.local
                    else "Could not reach YouTube Music. Check your connection and press f to retry."
                )
            else:
                message = (
                    "Could not load this page. Press f to retry."
                    if self.local
                    else "Could not load this page. Press f to retry or i to check sign-in."
                )
            self.notify(message, severity="warning")

    def sync_lyrics(self, position):
        if self.lyric_times and self.page[:2] == (
            "Lyrics",
            self.current.get("videoId"),
        ):
            index = bisect_right(self.lyric_times, position) - 1
            if index >= 0 and self.listing.highlighted != index:
                self.listing.highlighted = index

    def show_rows(self, rows, highlight=0):
        self.items = rows
        self.row_width = self.listing.size.width
        name = self.page[2]
        self.query_one("#heading", Static).update(
            f"{name}   ·   {len(rows)}" if rows else name + "   ·   Nothing here yet"
        )
        self.lyric_times = (
            [x["at"] for x in rows]
            if self.page[0] == "Lyrics" and rows and "at" in rows[0]
            else []
        )
        if self.page[0] == "Lyrics":
            opts = [Option(Text(x["title"] or " ")) for x in rows]
        else:
            opts = [
                row(
                    r,
                    i,
                    r.get("section")
                    if not i or rows[i - 1].get("section") != r.get("section")
                    else None,
                    self.listing.size.width or 60,
                    queue_index=self.index if self.page[0] == "Queue" else None,
                )
                for i, r in enumerate(rows)
            ]
        self.listing.set_options(opts)
        if rows and highlight is not None and highlight >= 0:
            self.listing.highlighted = min(highlight, len(rows) - 1)
        self.preview()

    def on_input_submitted(self, event):
        if query := event.value.strip():
            if self.page[0] == "Podcasts" and ":" not in query:
                query = "podcast: " + query
            self.go("Search", query, "Search  /  " + query)

    def on_option_list_option_selected(self, event):
        i = event.option_index
        if event.option_list is self.nav:
            if i < len(self.routes):
                self.go(self.routes[i], reset=True)
            elif i > len(self.routes):
                p = self.playlists[i - len(self.routes) - 1]
                self.go("Playlist", p["playlistId"], title(p), reset=True)
            return
        if i >= len(self.items):
            return
        self.open_item(self.items[i])

    def open_item(self, item):
        if not item:
            return
        category = kind(item)
        if category == "Song":
            self.play_selection(item)
        elif category:
            self.go(
                category,
                playlist_id(item)
                if category == "Playlist"
                else item.get("browseId") or item.get("playlistId"),
                title(item),
            )

    def start_card_mix(self):
        if self.card_status == "starting":
            return
        self.card_status = "starting"
        self.run_worker(self.load_card_mix(self.api), group="card-mix", exclusive=True)

    async def load_card_mix(self, owner):
        # A playlist or album page may have no playable rows. Keep the user's
        # current view in place while looking for a seed in their library.
        for route in ("Songs", "Liked Music", "My Mix"):
            if owner is not self.api or self.queue:
                return
            if self.local:
                rows = self.catalog.songs if self.catalog else []
            else:
                try:
                    rows = await asyncio.to_thread(fetch, owner, route, "")
                except API_ERRORS:
                    continue
            if owner is not self.api or self.queue:
                return
            if seed := companion.first_song(rows):
                self.card_status = ""
                self.play_selection(seed, rows)
                self.request_mix(seed)
                return
            if self.local:
                break
        self.card_status = "empty"

    def play_selection(self, item, rows=None):
        if item.get("isAvailable") is False:
            return self.notify("Track unavailable")
        queue = [
            x
            for x in (self.items if rows is None else rows)
            if x.get("videoId")
            and x.get("isAvailable") is not False
            and episode(x) == episode(item)
        ]
        # A saved page can refresh while the filter dialog is open.
        index = next((i for i, row in enumerate(queue) if row is item), None)
        if index is None:
            index = next(
                (
                    i
                    for i, row in enumerate(queue)
                    if row["videoId"] == item.get("videoId")
                ),
                None,
            )
        if index is None:
            return self.notify("The list changed. Select a track again.")
        self.checkpoint(force=True)
        self.stop_mix()
        self.index = -1
        self.queue_dirty = True
        self.original_order = None
        self.queue = queue
        self.start(index)

    def on_option_list_option_highlighted(self, event):
        if event.option_list is not self.listing or self.current:
            return
        if self.preview_timer:
            self.preview_timer.stop()
        self.preview_timer = self.listing.set_timer(0.055, self.preview)

    @property
    def selected(self):
        i = self.listing.highlighted
        return self.items[i] if i is not None and i < len(self.items) else {}

    @property
    def current(self):
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else {}

    def preview(self, *, viewport=None):
        if self.preview_timer:
            self.preview_timer.stop()
            self.preview_timer = None
        item = self.current or self.selected
        self.query_one("#caption", Static).update(
            "LAST PLAYED"
            if self.player.state == "Resume"
            else ("NOW PLAYING" if self.current else "SELECTION")
        )
        meta = Text(clean(title(item)) if item else "STATIK", style="bold " + WHITE)
        meta.append("\n" + clean(details(item)), DIM)
        if album := label(item.get("album")):
            meta.append("\n" + clean(album), self.colors["cover-detail"])
        if item.get("likeStatus") == "LIKE":
            meta.append("  ♥", self.colors["cover-accent"])
        if not self.current and item:
            facts = [
                kind(item),
                item.get("duration"),
                item.get("year"),
                item.get("count"),
            ]
            meta.append(
                "\n\n"
                + "  ·  ".join(clean(x) for x in facts if x and x != details(item)),
                DIM,
            )
        self.query_one("#info", Static).update(meta)
        widget = self.query_one("#art", CoverImage)
        cell = get_cell_size()
        width, height = viewport or self.size
        if self.mini:
            rows = max(2, height - (9 if self.has_class("short") else 11))
        elif self.has_class("side-deck"):
            rows = height - 20
        else:
            rows = (
                3
                if self.has_class("very-short")
                else 4
                if self.has_class("short")
                else 7
            )
        widget.styles.width = min(
            34, max(1, width - 2), int(rows * cell.height / cell.width)
        )
        url = cover(item)
        if self.local and self.catalog and item.get("videoId") in self.catalog.files:
            url = Path(self.catalog.files[item["videoId"]])
        if url != self.last_art:
            self.last_art = url
            # Keep the last cover on the live card while decoding its replacement.
            # Never save that temporary image in the new song's resume snapshot.
            if not self.current:
                self.cover_palette = self.previous_cover = None
            elif self.popup_image is not None:
                self.previous_cover = self.popup_image
            self.popup_image = None
            widget.image = None
            self.run_worker(self.paint(url), group="art", exclusive=True)
        elif self.current and self.cover_palette is not None:
            self.apply_palette(self.cover_palette)
        up = Text("UP NEXT\n", style="bold " + self.colors["cover-accent"])
        for x in self.queue[self.index + 1 : self.index + 5]:
            up.append("\n" + clean(title(x))[:30], WHITE)
        self.query_one("#up", Static).update(up if self.queue[self.index + 1 :] else "")

    async def paint(self, url):
        if not url:
            self.previous_cover = None
            if not self.current:
                self.apply_palette(DEFAULT)
            return
        if not self.current:
            await asyncio.sleep(0.18)
        try:
            image, palette = await asyncio.to_thread(
                local_music.picture if isinstance(url, Path) else artwork, url
            )
        except (OSError, ValueError):
            image, palette = None, DEFAULT
        if url != self.last_art:
            return
        self.previous_cover = None
        if image is not None:
            self.popup_image = image
            self.query_one("#art", CoverImage).image = image
            self.cover_palette = palette
            if self.current:
                self.apply_palette(self.cover_palette)

    async def restore_song(self, api):
        path = self.bookmark
        if self.api is not api or self.queue or self.player.state != "Ready":
            return
        requested, self.card_resume = self.card_resume, ""
        saved = resume.load(path, session=True) if path else None
        if not saved and requested == "play":
            companion.command(self, "play")
        if saved:
            self.queue, self.index, position, duration, self.repeat = saved
            self.queue_dirty = False
            if self.local:
                current = self.queue[self.index]["videoId"]
                if current not in api.files:
                    self.queue, self.index = [], -1
                    self.repeat = 0
                    if requested == "play":
                        companion.command(self, "play")
                    return
                ids = [x["videoId"] for x in self.queue]
                self.index = sum(k in api.files for k in ids[: self.index])
                by_id = {x["videoId"]: x for x in api.songs}
                self.queue = [by_id[k] for k in ids if k in by_id]
            self.playback_api = api
            self.update_next()
            self.player.position, self.player.duration = position, duration
            self.track_serial += 1
            self.player.set_rate(self.sound.rate if episode(self.current) else 1.0)
            self.player.state = "Resume"
            self.player.video = self.current["videoId"]
            if not self.local and not self.is_headless and not self.player.on_battery():
                self.player.streams.prepare(self.player.video)
            self.preview()
            self.draw_player()
            if requested == "play" or (
                requested and requested == companion.identity(self)
            ):
                self.control("toggle")
                if requested == "play" and not episode(self.current):
                    self.request_mix(self.current)

    def progress(self, position):
        if (
            self.player.state == "Playing"
            and not self.player.paused
            and self.player.video == self.current.get("videoId")
        ):
            self.stats.sample(
                self.current, position, self.player.duration, self.player.rate
            )
        else:
            self.stats.last = None
        self.sync_lyrics(position)

    def playback_changed(self):
        self.meter.sync_power()
        self.checkpoint()
        self.draw_player()

    def checkpoint(self, force=False):
        p = self.player
        if force or (
            self.stats.dirty and monotonic() - getattr(self, "stats_saved", 0) > 60
        ):
            self.stats_saved = monotonic()
            try:
                self.stats.flush()
            except OSError:
                self.notify("Could not save listening statistics.", severity="warning")
        if (
            not self.bookmark
            or self.playback_api is not self.api
            or not p.video
            or p.video != self.current.get("videoId")
        ):
            return
        if p.state not in ("Playing", "Buffering", "Finished", "Resume"):
            return
        position = 0 if p.state == "Finished" else p.position
        if not position and p.state not in ("Finished", "Resume"):
            return
        point = (p.video, int(position // 15), p.paused, p.state == "Finished")
        if not force and point == self.saved_point:
            return
        try:
            if self.queue_dirty:
                self.queue_dirty = not library.cache(self.bookmark, "Queue", self.queue)
            resume.save(
                self.bookmark,
                self.current,
                position,
                p.duration,
                self.index,
                self.repeat,
            )
            if episode(self.current):
                library.write(
                    library.snapshot(self.bookmark, "Episode", p.video),
                    0 if p.duration and position >= p.duration - 2 else position,
                )
            self.saved_point = point
        except (OSError, ValueError, TypeError):
            self.bookmark = None
            self.notify("Could not save playback position.", severity="warning")

    def start(self, i, offset=0):
        if 0 <= i < len(self.queue):
            if episode(self.current) and self.index != i:
                self.checkpoint(force=True)
            self.card_status = ""
            self.stats.reset_track()
            self.index = i
            self.track_serial += 1
            self.player.set_rate(self.sound.rate if episode(self.current) else 1.0)
            self.saved_point = None
            self.playback_api = self.api
            if episode(self.current) and not offset:
                offset = resume.episode_position(self.bookmark, self.current["videoId"])
            if offset:
                self.player.play(self.current["videoId"], offset)
            else:
                self.player.play(self.current["videoId"])
            self.update_next()
            self.request_mix()
            if self.page[0] == "Queue":
                self.show_rows(self.queue.copy(), i)
            elif self.page[0] == "Lyrics":
                self.go("Lyrics", self.current["videoId"], "Lyrics", back=True)
            self.preview()
            self.draw_player()

    def transition(self, video):
        index = self.index if self.repeat == 2 else (self.index + 1) % len(self.queue)
        if self.queue[index]["videoId"] != video:
            return False
        self.stats.reset_track()
        self.index = index
        self.track_serial += 1
        self.saved_point = None
        self.update_next()
        self.request_mix()
        if self.page[0] == "Queue":
            self.show_rows(self.queue.copy(), index)
        elif self.page[0] == "Lyrics":
            self.go("Lyrics", video, "Lyrics", back=True)
        self.preview()
        return True

    def update_next(self):
        upcoming = None
        if self.current and self.repeat != 2 and not episode(self.current):
            if self.index + 1 < len(self.queue):
                upcoming = self.queue[self.index + 1]
            elif self.repeat == 1:
                upcoming = self.queue[0]
        self.player.set_next(
            upcoming.get("videoId") if upcoming and not episode(upcoming) else None
        )

    def advance(self):
        if self.repeat == 2:
            self.start(self.index)
        else:
            self.control("next")

    def set_repeat(self, mode):
        self.repeat = mode
        if self.repeat:
            self.endless = False
            self.stop_mix()
        self.update_next()
        self.checkpoint(force=True)
        self.notify(["Repeat off", "Repeat all", "Repeat one"][self.repeat])
        self.draw_player()

    def control(self, cmd):
        p = self.player
        if cmd == "mix":
            return self.mix_menu()
        if cmd == "endless":
            self.endless = not self.endless
            if self.endless:
                self.repeat = 0
                self.update_next()
                self.request_mix()
            elif not self.mixing:
                self.stop_mix()
            self.notify("Endless Play on" if self.endless else "Endless Play off")
            self.draw_player()
            return
        if cmd == "toggle":
            if not self.queue:
                if (
                    self.selected.get("videoId")
                    and self.selected.get("isAvailable") is not False
                ):
                    self.play_selection(self.selected)
                else:
                    self.notify("Select a song to start playback")
                return
            if p.state == "Resume":
                self.start(self.index, p.position)
            elif p.state in ("Failed", "Finished", "Ready", "Unavailable"):
                self.start(max(0, self.index))
            else:
                p.paused = not p.paused
                p.command("set_property", "pause", p.paused)
        elif cmd == "next":
            if self.index + 1 < len(self.queue):
                self.start(self.index + 1)
            elif self.repeat == 1:
                self.start(0)
            else:
                if self.fetching:
                    self.waiting_next = True
                else:
                    self.notify("End of queue")
        elif cmd == "previous":
            if p.state in ("Playing", "Buffering") and 0 <= p.position < 30:
                self.seek(0, "absolute+exact")
            else:
                self.start(max(0, self.index - 1))
        elif cmd == "mute":
            self.run_worker(self.output.toggle_mute())
            return
        elif cmd == "repeat":
            return self.set_repeat((self.repeat + 1) % 3)
        elif cmd == "shuffle":
            start = self.index + 1
            if self.original_order is not None:
                # Only restore songs still ahead, keeping playback history intact.
                remaining = Counter(map(id, self.queue[start:]))
                restored = []
                for song in self.original_order:
                    if remaining[id(song)]:
                        restored.append(song)
                        remaining[id(song)] -= 1
                self.queue[start:] = restored
                self.original_order = None
                self.queue_changed("Upcoming order restored")
            elif len(self.queue) - start >= 2:
                self.original_order = self.queue.copy()
                tail = self.queue[start:]
                random.shuffle(tail)
                if tail == self.queue[start:]:
                    tail.append(tail.pop(0))
                self.queue[start:] = tail
                self.queue_changed("Upcoming songs shuffled", keep_order=True)
            else:
                self.notify("Queue at least two upcoming songs to shuffle")
            return
        elif cmd in ("up", "down"):
            self.run_worker(self.output.adjust(1 if cmd == "up" else -1))
            return
        self.draw_player()

    def draw_volume(self):
        if self.mpris:
            self.mpris.refresh()
        output = self.output
        local = output.percent is None
        percent = self.player.volume if local else output.percent
        label = f"{percent}%"
        if self.volume_label.content != label:
            self.volume_label.update(label)
        scope = "App" if local else "System"
        icon = (
            "󰖁"
            if output.muted
            else ("󰕿" if percent < 34 else "󰖀" if percent < 67 else "󰕾")
        )
        if (scope, icon) == getattr(self, "_volume_key", None):
            return
        self._volume_key = (scope, icon)
        self.draw_state()
        self.volume_label.tooltip = f"{scope} volume · Read only · Adjust with − / +"
        button = self.buttons["mute"]
        button.update(icon)
        button.tooltip = (
            f"{'Unmute' if output.muted else 'Mute'} {scope.lower()} audio (M)"
        )
        button.set_class(output.muted, "active")

    def draw_hints(self):
        key = (self.size.width, self.mini, self.local, self.colors["cover-accent"])
        if key == getattr(self, "_hint_key", None):
            return
        self._hint_key = key
        hints = (
            [("m", "Full player")]
            if self.mini
            else [("/", "Search"), ("u", "Queue"), ("m", "Mini")]
        )
        if self.size.width >= 85:
            hints.extend([("Space", "Play / pause"), ("← →", "Seek")])
        if self.size.width >= 98:
            hints.append(("Ctrl+K", "Commands"))
        if self.size.width >= 126:
            hints.extend(
                [("v", "Meter"), ("F3", "Folder") if self.local else ("y", "Lyrics")]
            )
        if self.size.width < 46:
            hints = hints[:1]
        hints.extend([("?", "Help"), ("q", "Quit")])
        line = Text(" ", no_wrap=True)
        for key, action in hints:
            line.append(key, "bold " + self.colors["cover-accent"])
            line.append(" " + action + "   ", DIM)
        keys = self.query_one("#keys", Static)
        if keys.content != line:
            keys.update(line)

    def draw_state(self):
        p = self.player
        state = "Paused" if p.paused else p.state
        if state in ("Connecting", "Reconnecting", "Buffering"):
            spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
            state = (
                spinner[int(monotonic() * 6) % len(spinner)]
                + " "
                + ("Loading" if state == "Connecting" else state)
            )
        if self.fetching:
            state += "  ·  Finding tracks…"
        elif self.mixing:
            state += (
                "  " + ("✦" if p.paused or int(p.position) % 2 == 0 else "✧") + " MIX"
            )
        if self.endless:
            state += "  ∞"
        if episode(self.current):
            state += f"  ·  {p.rate:g}×"
        if self.sound.preset != "Flat":
            state += "  ·  EQ"
        if self.sleep_minutes:
            state += f"  ☾ {self.sleep_minutes}m"
        if self.current:
            state += f"  ·  {self.index + 1}/{len(self.queue)}"
        if self.output.percent is None:
            state += "  ·  App volume"
        if self.status_line.content != state:
            self.status_line.update(state)

    def draw_player(self):
        p = self.player
        if p.paused or p.state != "Playing":
            self.meter.reset()
        self.meter.paint_meter()
        waiting = not p.paused and p.state in (
            "Connecting",
            "Reconnecting",
            "Buffering",
        )
        if waiting and not self.loading_timer:
            self.loading_timer = self.set_interval(1 / 6, self.draw_state)
        elif not waiting and self.loading_timer:
            self.loading_timer.stop()
            self.loading_timer = None
        self.draw_state()
        self.draw_hints()
        self.draw_volume()
        song = self.current
        for widget, value in (
            (self.track_title, clean(title(song)) if song else "Choose a song"),
            (
                self.track_artist,
                clean(details(song)) if song else "Enter to play  ·  / to search",
            ),
        ):
            if widget.content != value:
                widget.update(value)
        pause = (p.state == "Playing" or waiting) and not p.paused
        icon, action = ("󰏤", "Pause") if pause else ("󰐊", "Play")
        if p.state == "Resume":
            action = "Resume"
        elif p.state in ("Failed", "Unavailable"):
            icon, action = "󰑓", "Retry"
        shuffled = self.original_order is not None
        controls = {
            "mix": (
                "✦" if self.size.width < 76 else "✦ Mix",
                "Start Mix · Endless Play · Statistics (g)",
            ),
            "toggle": (icon, f"{action} (Space)"),
            "shuffle": (
                "󰒟" if shuffled else "󰒝",
                "Undo shuffle (s)" if shuffled else "Shuffle upcoming songs (s)",
            ),
            "repeat": (
                ("󰑗", "󰑖", "󰑘")[self.repeat],
                (
                    "Repeat off · Repeat all (l)",
                    "Repeat all · Repeat one (l)",
                    "Repeat one · Turn off (l)",
                )[self.repeat],
            ),
        }
        for key, (glyph, hint) in controls.items():
            button = self.buttons[key]
            if button.content != glyph:
                button.update(glyph)
            if button.tooltip != hint:
                button.tooltip = hint
        self.buttons["mix"].set_class(self.mixing or self.endless, "active")
        self.buttons["shuffle"].set_class(shuffled, "active")
        self.buttons["repeat"].set_class(bool(self.repeat), "active")
        self.draw_timeline()

    def draw_timeline(self):
        p = self.player
        position = self.timeline.preview_position
        if position is None:
            position = p.position
        for widget, value in (
            (self.elapsed, position),
            (self.duration_label, p.duration),
        ):
            stamp = clock(value)
            if widget.content != stamp:
                widget.update(stamp)
        width = self.timeline.size.width
        if width < 1:
            return
        filled = round((width - 1) * max(0, min(1, position / (p.duration or 1))))
        bar = Text("━" * filled + "●", style=self.colors["cover-accent"])
        bar.append("─" * (width - 1 - filled), DIM)
        if self.timeline.content != bar:
            self.timeline.update(bar)

    async def like(self, item):
        if not self.signed:
            return self.notify("Press i to sign in.")
        rating = (
            LikeStatus.INDIFFERENT
            if item.get("likeStatus") == "LIKE"
            else LikeStatus.LIKE
        )
        try:
            await asyncio.to_thread(self.api.rate_song, item["videoId"], rating)
        except API_ERRORS:
            return self.notify("Could not update Liked Music")
        item["likeStatus"] = rating.value
        for song in self.queue:
            if song.get("videoId") == item["videoId"]:
                song["likeStatus"] = rating.value
                self.queue_dirty = True
        self.preview()
        self.notify("Liked" if rating == LikeStatus.LIKE else "Like removed")

    async def save_playlist(self, choice, item, rows=None):
        owner, path = self.api, self.bookmark
        try:
            if item:
                result = await asyncio.to_thread(
                    self.api.add_playlist_items, playlist_id(choice), [item["videoId"]]
                )
                if (
                    not isinstance(result, dict)
                    or result.get("status") != "STATUS_SUCCEEDED"
                ):
                    return self.notify(
                        "Could not add song. It may already be in this playlist."
                    )
                self.notify("Song added")
            else:
                key = await asyncio.to_thread(
                    owner.create_playlist,
                    choice,
                    "",
                    privacy_status="PRIVATE",
                    **({"video_ids": [r["videoId"] for r in rows]} if rows else {}),
                )
                if not isinstance(key, str):
                    return self.notify("Playlist creation failed")
                if self.api is not owner or self.bookmark != path:
                    return
                selected = self.nav.highlighted or 0
                self.playlists.insert(
                    0, {"title": choice, "playlistId": key, "owned": True}
                )
                self.build_nav()
                self.nav.highlighted = selected + (selected > len(self.routes))
                if path:
                    await asyncio.to_thread(
                        library.cache, path, "Playlists", self.playlists.copy()
                    )
                self.notify("Created private playlist")
        except API_ERRORS:
            self.notify(
                "Could not confirm the change. Check your library before retrying."
            )

    def local_edit(self, k, item):
        if not self.catalog:
            return self.choose_folder()
        catalog = self.catalog
        key = self.page[1] if self.page[0] == "Playlist" else None

        def commit(rows, old=None, name=None, highlight=0):
            if catalog is not self.catalog:
                return
            try:
                new, title_text = catalog.edit_playlist(rows, old, name)
            except FileExistsError:
                return self.notify("A playlist already has that name.")
            except ValueError as exc:
                return self.notify(str(exc))
            except OSError:
                return self.notify(
                    "Could not write this playlist. Check folder access."
                )
            self.build_nav()
            if name or old == key:
                self.workers.cancel_group(self, "page")
                self.stack.clear()
                self.page = ("Playlist", new, title_text)
                self.search.value = ""
                self.listing.focus()
                self.show_rows(rows, highlight)
            self.notify("Saved " + title_text)

        if k == "A" and item.get("videoId"):
            choices = [x for x in self.playlists if x["playlistId"] in catalog.managed]
            if not choices:
                self.push_screen(
                    PlaylistDialog(heading="New local playlist"),
                    lambda name: commit([item], name=name) if name else None,
                )
            else:

                def add(choice):
                    if choice:
                        dest = choice["playlistId"]
                        commit([*catalog.fetch("Playlist", dest), item], dest)

                self.push_screen(PlaylistDialog(choices), add)
        elif k == "c" or (key and k in ("C", "R")):
            heading = {
                "c": "Create local playlist",
                "C": "Save an editable copy",
                "R": "Rename playlist",
            }[k]
            rows = self.items.copy() if k != "c" else []
            self.push_screen(
                PlaylistDialog(heading=heading),
                lambda name: (
                    commit(rows, key if k == "R" else None, name) if name else None
                ),
            )
        elif key and item:
            rows = self.items.copy()
            i = self.listing.highlighted
            if k == "d":
                rows.pop(i)
            else:
                j = i + (-1 if k == "left_square_bracket" else 1)
                if not 0 <= j < len(rows):
                    return
                rows[i], rows[j] = rows[j], rows[i]
                i = j
            commit(rows, key, highlight=i)

    def song_menu(self, item):
        if not item.get("videoId"):
            return
        choices = [
            ("play", "▶  Play"),
            ("mix", "✦  Start mix from this song"),
            ("x", "Play next"),
            ("e", "Add to queue"),
            ("A", "Add to playlist"),
        ]
        if not self.local:
            choices.extend(
                [
                    ("L", "Unlike" if item.get("likeStatus") == "LIKE" else "Like"),
                    ("r", "Browse song radio"),
                    ("b", "Open in YouTube Music"),
                ]
            )
        if episode(item):
            choices = [
                (key, name) for key, name in choices if key not in ("mix", "r", "L")
            ]
        if isinstance(item.get("album"), dict) and item["album"].get("id"):
            choices.append(("a", "Go to album"))
        if (
            item.get("artists")
            and isinstance(item["artists"][0], dict)
            and item["artists"][0].get("id")
        ):
            choices.append(("t", "Go to artist"))
        if (
            self.page[0] == "Queue"
            and self.listing.highlighted is not None
            and self.listing.highlighted > self.index
        ):
            choices.extend(
                [
                    ("left_square_bracket", "Move up"),
                    ("right_square_bracket", "Move down"),
                    ("d", "Remove from queue"),
                ]
            )
        choices.append((None, "Cancel"))

        def choose(key):
            if key == "play":
                self.play_selection(item)
            elif key == "mix":
                self.request_mix(item)
            elif key and item is self.selected:
                self.on_key(events.Key(key, None))
            elif key:
                self.notify("List changed. Select the song again.")

        self.push_screen(Actions(clipped(title(item), 44), choices), choose)

    def on_key(self, event):
        if isinstance(self.screen, ModalScreen):
            return
        k = event.key
        if k == "f5":
            return self.equalizer()
        if k == "f6":
            return self.speed_menu()
        if k == "f2":
            self.switch_source()
            return
        if self.local and k == "f3":
            self.choose_folder()
            return
        if self.search.has_focus:
            if k == "escape":
                self.listing.focus()
            return
        help_box = self.query_one("#help")
        if k == "B":
            self.open_web("settings")
            return
        if k == "question_mark" or (k == "escape" and help_box.display):
            if self.mini:
                self.toggle_mini()
            help_box.display = not help_box.display
            self.listing.display = not help_box.display
            if help_box.display:
                help_box.scroll_home(animate=False)
                help_box.focus()
            else:
                self.listing.focus()
            return
        if help_box.display:
            return
        if k == "H":
            self.hide_window()
            return
        if k == "m" or (self.mini and k == "escape"):
            self.toggle_mini()
            return
        if k == "ctrl+f":
            self.push_screen(LibraryFilter(self.items, self.playlists), self.open_item)
            return
        item = self.selected
        if (
            self.page[0] == "Queue"
            and k in ("left_square_bracket", "right_square_bracket")
            and self.listing.highlighted is not None
        ):
            i = self.listing.highlighted
            return self.move_queue(i, i + (-1 if k == "left_square_bracket" else 1))
        if k == "f4":
            return self.song_menu(item)
        if k == "g":
            return self.mix_menu()
        if k == "S":
            return self.stats_dialog()
        if k == "E":
            return self.control("endless")
        if self.local and (
            k in ("c", "A")
            or (
                self.page[0] == "Playlist"
                and k in ("C", "R", "d", "left_square_bracket", "right_square_bracket")
            )
        ):
            return self.local_edit(k, item)
        if self.local and k in {"i", "b", "r", "L", "y"}:
            self.notify("YouTube Music feature · F2 to switch sources")
            return
        if k == "z":
            choices = [0, 15, 30, 45, 60, 90]
            self.set_sleep(
                choices[(choices.index(self.sleep_minutes) + 1) % len(choices)]
            )
            return
        if k == "j":
            if self.mini:
                self.toggle_mini()
            self.go("Queue", reset=True)
            return
        if k in ("e", "x") and item.get("videoId"):
            if item.get("isAvailable") is False:
                return self.notify("Track unavailable")
            if self.queue and episode(self.current or self.queue[0]) != episode(item):
                return self.notify("Songs and podcast episodes need separate queues.")
            if k == "x":
                self.queue.insert(self.index + 1, item)
            else:
                self.queue.append(item)
            self.queue_changed("Playing next" if k == "x" else "Added to queue")
            return
        if k == "f" and self.local:
            self.run_worker(self.rescan_local(), group="source", exclusive=True)
            return
        if k == "q":
            self.exit()
        elif k == "c" or (k == "A" and item.get("videoId")):
            if not self.signed:
                return self.notify("Press i to sign in.")
            choices = (
                [p for p in self.playlists if p.get("owned")] if k == "A" else None
            )
            if choices == []:
                return self.notify("Press c to create a private playlist first.")
            owner = self.api
            self.push_screen(
                PlaylistDialog(choices),
                lambda choice: (
                    self.run_worker(
                        self.save_playlist(choice, item if k == "A" else None),
                        group="account-edit",
                    )
                    if choice and self.api is owner
                    else None
                ),
            )
        elif k == "v":
            self.meter.cycle()
        elif k == "slash":
            self.search.focus()
            self.search.selection = self.search.selection.__class__(
                0, len(self.search.value)
            )
        elif k == "tab":
            event.prevent_default()
            self.nav.display = True
            to_list = self.nav.has_focus
            (self.listing if to_list else self.nav).focus()
            if to_list and self.size.width < 68:
                self.nav.display = False
        elif k == "escape":
            if self.nav.has_focus:
                self.listing.focus()
                self.nav.display = self.size.width >= 68
            elif self.stack:
                self.workers.cancel_group(self, "page")
                self.page, rows, index = self.stack.pop()
                self.show_rows(
                    self.queue.copy() if self.page[0] == "Queue" else rows, index
                )
            else:
                self.nav.display = True
                self.nav.focus()
        elif k in ("space", "n", "p", "plus", "equal", "minus"):
            self.control(
                {
                    "space": "toggle",
                    "n": "next",
                    "p": "previous",
                    "plus": "up",
                    "equal": "up",
                    "minus": "down",
                }[k]
            )
        elif k in ("left", "right"):
            step = (
                (30 if k == "right" else -15)
                if episode(self.current)
                else (10 if k == "right" else -10)
            )
            self.seek(step, "relative")
        elif k == "h":
            self.go("Home", reset=True)
        elif k == "u":
            self.go("Queue")
        elif k == "f":
            self.go(*self.page, back=True)
        elif k == "i":
            self.run_worker(
                self.request_sign_in(), group="sign-in-prompt", exclusive=True
            )
        elif k == "b":
            path = (
                "watch?v=" + item["videoId"]
                if item.get("videoId")
                else "browse/" + item["browseId"]
                if item.get("browseId")
                else "playlist?list=" + item["playlistId"]
                if item.get("playlistId")
                else ""
            )
            self.open_web(path)
        elif k in ("s", "l", "M"):
            self.control({"s": "shuffle", "l": "repeat", "M": "mute"}[k])
        elif (
            k == "d"
            and self.page[0] == "Queue"
            and item
            and self.listing.highlighted > self.index
        ):
            self.queue.pop(self.listing.highlighted)
            self.queue_changed("Removed from queue")
        elif k == "a" and (album := item.get("album")) and album.get("id"):
            self.go("Album", album["id"], label(album))
        elif k == "t" and (artists := item.get("artists")) and artists[0].get("id"):
            self.go("Artist", artists[0]["id"], label(artists[0]))
        elif k == "y" and self.current:
            self.go("Lyrics", self.current["videoId"], "Lyrics")
        elif item.get("videoId"):
            if k == "r":
                self.go("Radio", item["videoId"], "Radio  /  " + title(item))
            elif k == "L":
                self.run_worker(self.like(item), group="account-edit")

    def set_sleep(self, minutes):
        if self.sleep_timer:
            self.sleep_timer.stop()
        self.sleep_minutes = minutes
        self.sleep_timer = (
            self.set_timer(minutes * 60, self.sleep_now) if minutes else None
        )
        self.notify(f"Sleep timer · {minutes} min" if minutes else "Sleep timer off")
        self.draw_player()

    def sleep_now(self):
        self.sleep_timer = None
        self.sleep_minutes = 0
        if not self.player.paused and self.player.state in (
            "Playing",
            "Connecting",
            "Buffering",
            "Reconnecting",
        ):
            self.control("toggle")
        self.notify("Sleep timer finished")
        self.draw_player()

    def hide_window(self):
        if not self.query("#hide"):
            self.notify("Open STATIK from the Omarchy bar to hide its window.")
            return
        self.run_worker(self.park_window(), group="window", exclusive=True)

    async def park_window(self):
        owner = window_owner()
        if not owner:
            return self.notify("Could not identify the STATIK window.")
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(Path(__file__).with_name("window.py")),
            "--hide",
            str(owner),
        )
        if await proc.wait():
            self.notify(
                "Could not hide STATIK. Check the bar icon and exit fullscreen.",
                severity="warning",
            )

    def toggle_mini(self):
        self.mini = not self.mini
        self.set_class(self.mini, "mini")
        self.layout_size()
        if not self.is_headless:
            if self.mini:
                self.window_before = mini_window()
            elif self.window_before:
                mini_window(self.window_before)
                self.window_before = None
        if not self.mini:
            self.listing.focus()

    def queue_changed(self, message, keep_order=False):
        self.queue_version += 1
        if not keep_order:
            self.original_order = None
        self.queue_dirty = True
        self.checkpoint(force=True)
        self.update_next()
        if self.page[0] == "Queue":
            self.show_rows(self.queue.copy(), self.listing.highlighted)
        self.preview()
        self.draw_player()
        self.notify(message)

    def open_web(self, path):
        self.run_worker(self.launch_web(path), group="browser", exclusive=True)

    async def launch_web(self, path):
        try:
            command = await asyncio.to_thread(
                sign_in_command, LINK + quote(path, safe="/?=")
            )
            await asyncio.create_subprocess_exec(
                *command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self.notify("Could not open your sign-in browser.", severity="warning")


if __name__ == "__main__":
    import fcntl

    RUNTIME.mkdir(mode=0o700, exist_ok=True)
    lock = (RUNTIME / "lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("STATIK is already running.")
    (RUNTIME / "control").unlink(missing_ok=True)
    Music().run()
