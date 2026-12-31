"""Private snapshots of display metadata, never API responses or stream URLs."""

import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile


def account_path(info):
    handle = info.get("channelHandle") if isinstance(info, dict) else None
    if not isinstance(handle, str) or not handle.strip():
        return None
    key = hashlib.sha256(handle.casefold().encode()).hexdigest()
    root = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    return Path(root) / "ytm-tui" / f"resume-{key}.json"


def snapshot(path, route, key=""):
    suffix = hashlib.sha256((route + "\0" + key).encode()).hexdigest()[:24]
    return path.parent / path.stem / f"{suffix}.json"


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        try:
            json.dump(data, f, allow_nan=False, ensure_ascii=False)
            f.close()
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


FIELDS = [
    "videoId",
    "title",
    "name",
    "playlistId",
    "browseId",
    "audioPlaylistId",
    "section",
    "resultType",
    "date",
    "videoType",
    "duration",
    "length",
    "likeStatus",
    "isAvailable",
    "owned",
    "year",
    "count",
]


def compact(item):
    result = {k: item[k] for k in FIELDS if isinstance(item.get(k), (str, int, bool))}
    for k in ("artists", "album", "author", "artist"):
        value = item.get(k)

        def named(v):
            if isinstance(v, str):
                return {"name": v}
            return {
                k: v[k]
                for k in ("name", "title", "id")
                if isinstance(v, dict) and isinstance(v.get(k), str)
            }

        if isinstance(value, list):
            result[k] = [named(v) for v in value]
        elif value:
            result[k] = named(value)
    thumbs = item.get("thumbnails") or item.get("thumbnail") or []
    if isinstance(thumbs, dict):
        thumbs = thumbs.get("thumbnails", [])
    images = [
        t
        for t in thumbs
        if isinstance(t, dict)
        and isinstance(t.get("url"), str)
        and t["url"].startswith("https://")
    ]
    if images:
        result["thumbnails"] = [
            {"url": max(images, key=lambda t: t.get("width") or 0)["url"]}
        ]
    return result


def cache(path, route, rows, key=""):
    try:
        write(snapshot(path, route, key), [compact(item) for item in rows])
    except (OSError, ValueError, TypeError, AttributeError):
        return False
    return True


def read(path, route, key=""):
    try:
        rows = json.loads(snapshot(path, route, key).read_text())
        if isinstance(rows, list) and all(isinstance(r, dict) for r in rows):
            return [compact(r) for r in rows]
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return []


def restore_queue(path, item, index):
    rows = read(path, "Queue")
    if (
        isinstance(index, int)
        and 0 <= index < len(rows)
        and rows[index].get("videoId") == item["videoId"]
        and all(
            re.fullmatch(r"[a-zA-Z0-9_-]{11}", str(x.get("videoId", ""))) for x in rows
        )
    ):
        return rows, index
    return [item], 0
