import re
import subprocess
from collections import OrderedDict
from io import BytesIO
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import requests

from palette import DEFAULT, extract
from pixels import MAX_BYTES, MAX_PIXELS, decode


def decode_cover(source):
    try:
        if isinstance(source, Path):
            with source.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        else:
            data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None, DEFAULT
        image = decode(data, MAX_PIXELS)
        return image, extract(image)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, DEFAULT


_covers = OrderedDict()
_covers_lock = Lock()


def artwork(url):
    with _covers_lock:
        if url in _covers:
            _covers.move_to_end(url)
            return _covers[url]
    result = _load_artwork(url)
    if result[0] is not None:
        with _covers_lock:
            _covers[url] = result
            _covers.move_to_end(url)
            if len(_covers) > 12:
                _covers.popitem(last=False)
    return result


def _clear_artwork_cache():
    with _covers_lock:
        _covers.clear()


artwork.cache_clear = _clear_artwork_cache


def _load_artwork(url):
    """Keep enough detail for inline graphics without caching full-size originals."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(
        (".googleusercontent.com", ".ytimg.com", ".ggpht.com")
    ):
        return None, DEFAULT
    # Library rows often supply only a 120px crop. Keep the crop flags and
    # request the same size as YouTube Music's larger album covers.
    if parsed.hostname.endswith((".googleusercontent.com", ".ggpht.com")):
        match = re.search(r"=w(\d{1,3})-h\1(?=-|$)", parsed.path)
        if match and int(match[1]) < 544:
            path = (
                parsed.path[: match.start()] + "=w544-h544" + parsed.path[match.end() :]
            )
            try:
                image, palette = _download(parsed._replace(path=path).geturl())
                if image is not None:
                    return image, palette
            except requests.RequestException:
                pass
    return _download(url)


def _download(url):
    with requests.get(url, timeout=8, allow_redirects=False, stream=True) as response:
        response.raise_for_status()
        if response.status_code != 200:
            return None, DEFAULT
        content = BytesIO()
        for chunk in response.iter_content(65536):
            if content.tell() + len(chunk) > MAX_BYTES:
                return None, DEFAULT
            content.write(chunk)
    content.seek(0)
    return decode_cover(content)
