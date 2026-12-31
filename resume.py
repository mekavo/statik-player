"""One private playback bookmark per signed-in YouTube Music channel."""

import json
import math
import re

import library
from music import cover, details, label, title


def bookmark_path(api):
    return library.account_path(api.get_account_info())


def save(path, item, position, duration, index=0, repeat=0):
    # Exclude session data, expiring stream URLs and unrelated API fields.
    data = {
        "index": index,
        "repeat": repeat,
        "videoId": item["videoId"],
        "title": title(item),
        "author": details(item),
        "album": label(item.get("album")),
        "cover": cover(item),
        "position": position,
        "duration": duration,
    }
    library.write(path, data)


def load(path, *, session=False):
    try:
        data = json.loads(path.read_text())
        video = data["videoId"]
        if not isinstance(video, str) or not re.fullmatch(
            r"[\w-]{11}", video, re.ASCII
        ):
            return None
        if not all(
            isinstance(data[k], str) for k in ("title", "author", "album", "cover")
        ):
            return None
        position, duration = float(data["position"]), float(data["duration"])
        if not all(math.isfinite(v) and v >= 0 for v in (position, duration)):
            return None
        if duration and position >= duration - 2:
            position = 0
        item = {k: data[k] for k in ("videoId", "title", "author")}
        if data["album"]:
            item["album"] = {"name": data["album"]}
        if data["cover"]:
            item["thumbnails"] = [{"url": data["cover"]}]
        if session:
            queue, index = library.restore_queue(path, item, data.get("index", 0))
            repeat = data.get("repeat", 0)
            return (
                queue,
                index,
                position,
                duration,
                repeat if repeat in (0, 1, 2) else 0,
            )
        return item, position, duration
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return None


def episode_position(path, video):
    if not path:
        return 0
    try:
        position = float(
            json.loads(library.snapshot(path, "Episode", video).read_text())
        )
        return position if math.isfinite(position) and position > 0 else 0
    except (ValueError, OSError, TypeError, OverflowError):
        return 0
