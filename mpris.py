"""Session-bus transport. Never send file paths, account IDs or stream links."""
# D-Bus signatures are string annotations, not Python names.
# ruff: noqa: F821

import math
import os
import subprocess

from dbus_fast import Variant
from dbus_fast.aio import MessageBus
from dbus_fast.constants import NameFlag, PropertyAccess, RequestNameReply
from dbus_fast.errors import DBusFastError
from dbus_fast.service import ServiceInterface, dbus_property, method, signal

from music import details, episode, label, title
from sound import RATES

NAME = "org.mpris.MediaPlayer2.statik"
PATH = "/org/mpris/MediaPlayer2"
ROOT = "org.mpris.MediaPlayer2"
READ = PropertyAccess.READ


class Desktop(ServiceInterface):
    def __init__(self, ui):
        super().__init__(ROOT)
        self.ui = ui

    @dbus_property(access=READ)
    def Identity(self) -> "s":
        return "STATIK Player"

    @dbus_property(access=READ)
    def DesktopEntry(self) -> "s":
        return "statik-player" if os.getenv("STATIK_NATIVE") == "1" else "YTM"

    @dbus_property(access=READ)
    def CanQuit(self) -> "b":
        return True

    @dbus_property(access=READ)
    def CanRaise(self) -> "b":
        return bool(
            os.getenv("STATIK_DEDICATED") and os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
        )

    @dbus_property(access=READ)
    def HasTrackList(self) -> "b":
        return False

    @dbus_property(access=READ)
    def SupportedUriSchemes(self) -> "as":
        return []

    @dbus_property(access=READ)
    def SupportedMimeTypes(self) -> "as":
        return []

    @method()
    def Quit(self):
        self.ui.exit()

    @method()
    def Raise(self):
        if self.CanRaise:
            from window import LAUNCHER

            subprocess.Popen([str(LAUNCHER), "--window"])


class Transport(ServiceInterface):
    def __init__(self, ui):
        super().__init__(ROOT + ".Player")
        self.ui = ui
        self.last = {}

    @dbus_property(access=READ)
    def PlaybackStatus(self) -> "s":
        p = self.ui.player
        if p.state == "Resume":
            return "Paused"
        if p.state not in ("Playing", "Buffering", "Connecting", "Reconnecting"):
            return "Stopped"
        return "Paused" if p.paused else "Playing"

    @dbus_property(access=READ)
    def Metadata(self) -> "a{sv}":
        song = self.ui.current
        if not song:
            return {}

        def clean(value):
            return " ".join(value.replace("\0", "").split())[:512]

        return {
            "mpris:trackid": Variant("o", self.track_id()),
            "mpris:length": Variant("x", int(self.ui.player.duration * 1_000_000)),
            "xesam:title": Variant("s", clean(title(song))),
            "xesam:artist": Variant("as", [clean(details(song))]),
            "xesam:album": Variant("s", clean(label(song.get("album")))),
        }

    def track_id(self):
        return f"/org/mpris/MediaPlayer2/track/t{self.ui.track_serial}"

    @dbus_property(access=READ)
    def Position(self) -> "x":
        return int(self.ui.player.position * 1_000_000)

    @dbus_property(access=READ)
    def CanControl(self) -> "b":
        return True

    @dbus_property(access=READ)
    def CanPlay(self) -> "b":
        return bool(self.ui.queue or self.ui.selected.get("videoId"))

    @dbus_property(access=READ)
    def CanPause(self) -> "b":
        return self.PlaybackStatus != "Stopped"

    @dbus_property(access=READ)
    def CanSeek(self) -> "b":
        return (
            self.ui.player.state in ("Playing", "Buffering")
            and self.ui.player.duration > 0
        )

    @dbus_property(access=READ)
    def CanGoNext(self) -> "b":
        return self.ui.index + 1 < len(self.ui.queue) or bool(
            self.ui.queue and self.ui.repeat == 1
        )

    @dbus_property(access=READ)
    def CanGoPrevious(self) -> "b":
        return bool(self.ui.current)

    @dbus_property(access=READ)
    def MinimumRate(self) -> "d":
        return min(RATES) if episode(self.ui.current) else 1.0

    @dbus_property(access=READ)
    def MaximumRate(self) -> "d":
        return max(RATES) if episode(self.ui.current) else 1.0

    @dbus_property()
    def LoopStatus(self) -> "s":
        return ("None", "Playlist", "Track")[self.ui.repeat]

    @LoopStatus.setter
    def LoopStatus(self, value: "s"):
        modes = ("None", "Playlist", "Track")
        if value in modes and self.LoopStatus != value:
            self.ui.set_repeat(modes.index(value))

    @dbus_property()
    def Shuffle(self) -> "b":
        return self.ui.original_order is not None

    @Shuffle.setter
    def Shuffle(self, value: "b"):
        if value != self.Shuffle:
            self.ui.control("shuffle")

    @dbus_property()
    def Rate(self) -> "d":
        return self.ui.player.rate

    @Rate.setter
    def Rate(self, value: "d"):
        if value == 0:
            self.Pause()
        elif episode(self.ui.current) and math.isfinite(value):
            self.ui.set_podcast_rate(min(RATES, key=lambda r: abs(value - r)))

    @dbus_property()
    def Volume(self) -> "d":
        value = self.ui.output.percent
        return (self.ui.player.volume if value is None else value) / 100

    @Volume.setter
    def Volume(self, value: "d"):
        if math.isfinite(value):
            percent = round(max(0, min(1, value)) * 100)
            self.ui.run_worker(
                self.ui.output.set_percent(percent), group="mpris-volume"
            )

    @method()
    def PlayPause(self):
        self.ui.control("toggle")

    @method()
    def Play(self):
        if self.PlaybackStatus != "Playing":
            self.ui.control("toggle")

    @method()
    def Pause(self):
        if self.PlaybackStatus == "Playing":
            self.ui.control("toggle")

    @method()
    def Stop(self):
        self.ui.checkpoint(force=True)
        self.ui.stop_mix()
        self.ui.player.stop()

    @method()
    def Next(self):
        self.ui.control("next")

    @method()
    def Previous(self):
        self.ui.control("previous")

    @method()
    def Seek(self, Offset: "x"):
        if self.CanSeek:
            if self.Position + Offset > self.ui.player.duration * 1_000_000:
                self.ui.control("next")
            else:
                self.ui.seek(
                    max(0, self.Position + Offset) / 1_000_000, "absolute+exact"
                )

    @method()
    def SetPosition(self, TrackId: "o", Position: "x"):
        if (
            self.CanSeek
            and TrackId == self.track_id()
            and 0 <= Position <= self.ui.player.duration * 1_000_000
        ):
            self.ui.seek(Position / 1_000_000, "absolute+exact")

    @signal()
    def Seeked(self, position) -> "x":
        return position

    def refresh(self):
        values = {
            key: getattr(self, key)
            for key in (
                "PlaybackStatus",
                "CanPlay",
                "CanPause",
                "CanSeek",
                "CanGoNext",
                "CanGoPrevious",
                "MinimumRate",
                "MaximumRate",
                "Rate",
                "Volume",
                "LoopStatus",
                "Shuffle",
            )
        }
        fingerprint = (
            self.ui.track_serial,
            self.ui.index,
            int(self.ui.player.duration * 1_000_000),
        )
        if getattr(self, "fingerprint", None) != fingerprint:
            self.fingerprint = fingerprint
            values["Metadata"] = self.Metadata
        changed = {k: v for k, v in values.items() if v != self.last.get(k)}
        if changed:
            self.last.update(changed)
            self.emit_properties_changed(changed)


async def serve(ui):
    bus = None
    try:
        bus = await MessageBus().connect()
        transport = Transport(ui)
        bus.export(PATH, Desktop(ui))
        bus.export(PATH, transport)
        if (
            await bus.request_name(NAME, NameFlag.DO_NOT_QUEUE)
            != RequestNameReply.PRIMARY_OWNER
        ):
            return
        ui.mpris = transport
        transport.refresh()
        await bus.wait_for_disconnect()
    except (OSError, DBusFastError, EOFError):
        # A missing or disconnected desktop bus must never terminate playback.
        ui.notify("Desktop media controls unavailable", severity="warning")
    finally:
        ui.mpris = None
        if bus:
            bus.disconnect()
