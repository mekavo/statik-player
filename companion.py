"""Private, on-demand now-playing stream for the Omarchy bar."""

import asyncio
import base64
import hashlib
import json
import re
import subprocess
from itertools import chain

import library
from music import details, episode, title
from palette import DEFAULT

MAX_COMMAND = 64


async def handshake(reader):
    """Read the fixed watch prefix, or a legacy command terminated by EOF."""
    try:
        prefix = await reader.readexactly(5)
    except asyncio.IncompleteReadError as error:
        return error.partial
    if prefix == b"watch":
        return prefix
    try:
        await reader.readexactly(MAX_COMMAND + 1 - len(prefix))
    except asyncio.IncompleteReadError as error:
        return prefix + error.partial
    return b""


def thumbnail(image):
    if image is None:
        return "", ""

    def encode(*options):
        data = image.encode(*options, "-quality", "90", "jpeg:-")
        return base64.b64encode(data).decode("ascii")

    try:
        return encode("-resize", "160x160>"), encode("-resize", "24x24", "-blur", "0x4")
    except (OSError, subprocess.SubprocessError):
        return "", ""


def identity(ui):
    if not ui.bookmark or not ui.current:
        return ""
    key = f"{ui.bookmark}\0{ui.current['videoId']}"
    return ("local-" if ui.local else "youtube-") + hashlib.sha256(
        key.encode()
    ).hexdigest()[:24]


def metadata(ui):
    song = ui.current
    colors = (ui.cover_palette if song and ui.cover_palette else DEFAULT).variables()
    return {
        "title": title(song)[:240] if song else "",
        "artist": details(song)[:240] if song else "",
        "source": "local"
        if ui.local
        else "podcast"
        if song and episode(song)
        else "youtube",
        "accent": colors["cover-accent"],
        "detail": colors["cover-detail"],
        "base": colors["cover-bar"],
        "position": int(ui.player.position),
        "duration": int(ui.player.duration),
    }


def remember(ui, path):
    resume_id = identity(ui)
    if not resume_id or ui.playback_api is not ui.api:
        path.unlink(missing_ok=True)
        return
    art, backdrop = thumbnail(ui.popup_image)
    library.write(
        path,
        dict(
            metadata(ui), resume_id=resume_id, art=art, backdrop=backdrop, closed=True
        ),
    )


def upcoming(ui):
    if not ui.current:
        return []
    start = ui.index + 1
    if ui.repeat == 2:
        indices = [ui.index]
    else:
        indices = list(range(start, min(start + 5, len(ui.queue))))
        if ui.repeat == 1:
            indices.extend(range(min(start, 5 - len(indices))))
    rows = []
    for i in indices:
        item = ui.queue[i]
        length = item.get("duration") or item.get("length") or ""
        if isinstance(length, int):
            length = f"{length // 60}:{length % 60:02}"
        rows.append(
            {
                "index": i,
                "title": title(item)[:120],
                "duration": str(length)[:10],
                "command": f"jump:{ui.track_serial}:{i}:{ui.queue_version}",
            }
        )
    return rows


def can_like(ui):
    return bool(
        ui.current
        and ui.signed
        and not ui.local
        and not episode(ui.current)
        and ui.api is ui.playback_api
    )


def first_song(rows):
    for item in rows:
        if (
            item.get("videoId")
            and item.get("isAvailable") is not False
            and not episode(item)
        ):
            return item
    return None


def candidate(ui):
    return first_song(chain((ui.selected,), ui.items))


def command(ui, cmd):
    if cmd == "play":
        if ui.queue:
            if ui.player.paused or ui.player.state in (
                "Ready",
                "Resume",
                "Failed",
                "Finished",
                "Unavailable",
            ):
                ui.control("toggle")
        elif item := candidate(ui):
            ui.play_selection(item)
            ui.request_mix(item)
        elif ui.signed or ui.local:
            ui.start_card_mix()
        return
    if cmd in ("toggle", "next", "previous", "up", "down", "mute", "shuffle", "repeat"):
        ui.control(cmd)
        return
    if match := re.fullmatch(r"volume:([0-9]{1,3})", cmd):
        percent = int(match[1])
        if percent <= 100:
            ui.run_worker(ui.output.set_percent(percent), group="card-volume")
        return
    if cmd.startswith("jump:"):
        for row in upcoming(ui):
            if row["command"] == cmd:
                ui.start(row["index"])
                break
        return
    match = re.fullmatch(r"(like|seek):(\d{1,10}):(\d{1,10})", cmd)
    if not match or not ui.current or int(match[2]) != ui.track_serial:
        return
    value = int(match[3])
    if match[1] == "like" and can_like(ui) and not ui.card_liking:
        ui.run_worker(like(ui, ui.current), group="account-edit")
    elif match[1] == "seek" and ui.player.duration > 0 and value <= 10000:
        target = ui.player.duration * value / 10000
        if ui.player.state == "Resume":
            ui.player.position = target
            ui.draw_player()
        else:
            ui.seek(target, "absolute+exact")


async def like(ui, song):
    ui.card_liking = True
    try:
        await ui.like(song)
    finally:
        ui.card_liking = False


async def watch(ui, reader, writer):
    ui.meter.card_users += 1
    try:
        ui.meter.sync_power()
        await stream(ui, reader, writer)
    finally:
        ui.meter.card_users -= 1
        if not ui.meter.card_users:
            ui.meter.card_levels = ()
        ui.meter.sync_power()


def card_image(ui):
    if not ui.current:
        return None
    return ui.popup_image or getattr(ui, "previous_cover", None)


async def stream(ui, reader, writer):
    last_image = None
    previous = None
    last_levels = None
    loop = asyncio.get_running_loop()
    refresh = 0
    pending = b""
    while not reader.at_eof():
        p = ui.player
        playing = not p.paused and p.state == "Playing"
        if not playing or loop.time() >= refresh:
            image = card_image(ui)
            data = {}
            if image is not last_image:
                art, backdrop = await asyncio.to_thread(thumbnail, image)
                if image is not card_image(ui):
                    continue
                data.update(art=art, backdrop=backdrop)
                last_image = image
            output = ui.output
            selection = None if ui.current else candidate(ui)
            data.update(
                metadata(ui),
                playing=playing,
                loading=not p.paused
                and p.state in ("Connecting", "Buffering", "Reconnecting"),
                quickStart=getattr(ui, "card_status", ""),
                selection=title(selection)[:120] if selection else "",
                serial=ui.track_serial,
                liked=ui.current.get("likeStatus") == "LIKE" if ui.current else False,
                canLike=can_like(ui),
                liking=ui.card_liking,
                repeat=ui.repeat,
                shuffled=ui.original_order is not None,
                canShuffle=len(ui.queue) - ui.index > 2,
                queue=upcoming(ui),
                volume=p.volume if output.percent is None else output.percent,
                muted=output.muted,
                appVolume=output.percent is None,
            )
            if data != previous:
                writer.write(json.dumps(data, ensure_ascii=False).encode() + b"\n")
                data.pop("art", None)
                data.pop("backdrop", None)
                previous = data
            refresh = loop.time() + 0.22
        levels = ui.meter.card_levels if playing else ()
        if last_levels != levels:
            if levels or last_levels:
                writer.write(json.dumps({"levels": levels}).encode() + b"\n")
            last_levels = levels
        await asyncio.wait_for(writer.drain(), 2)
        try:
            chunk = await asyncio.wait_for(
                reader.read(256), 1 / 16 if playing else 0.25
            )
        except TimeoutError:
            continue
        if not chunk:
            return
        parts = chunk.split(b"\n")
        for index, part in enumerate(parts):
            if pending is not None:
                # Discard the remainder of an overlong frame until its delimiter.
                pending = (
                    pending + part if len(pending) + len(part) <= MAX_COMMAND else None
                )
            if index < len(parts) - 1:
                if pending and pending.isascii():
                    command(ui, pending.decode("ascii"))
                pending = b""
