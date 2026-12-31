"""A local music catalog confined to the user's chosen library folder."""

import hashlib
import json
import os
from collections import OrderedDict, defaultdict
from io import BytesIO
from pathlib import Path
from stat import S_ISREG
from tempfile import NamedTemporaryFile
from threading import Lock

import mutagen

import library
from art import MAX_BYTES, decode_cover
from palette import DEFAULT

AUDIO = {
    ".mp3",
    ".flac",
    ".m4a",
    ".ogg",
    ".opus",
    ".wav",
    ".aac",
    ".aif",
    ".aiff",
    ".wma",
    ".alac",
    ".ape",
    ".wv",
    ".mka",
    ".webm",
}
NAV = ["Songs", "Albums", "Artists", "Queue", "Choose folder"]
CATALOG_VERSION = 1
_pictures = OrderedDict()
_pictures_lock = Lock()


def settings():
    return (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        / "ytm-tui"
        / "local.json"
    )


def chosen():
    try:
        folder = json.loads(settings().read_text())["folder"]
        if isinstance(folder, str) and Path(folder).is_absolute():
            return Path(folder)
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return None


def identifier(path):
    return hashlib.sha256(os.fsencode(path)).hexdigest()[:11]


def info(path):
    try:
        audio = mutagen.File(path, easy=True)
        tags = audio.tags or {}
        length = round(audio.info.length)
    except (mutagen.MutagenError, AttributeError, OSError, ValueError):
        tags = {}
        length = 0

    def tag(key, default):
        values = tags.get(key)
        return str(values[0]) if values else default

    artist = tag("artist", "Unknown artist")
    album = tag("album", path.parent.name)
    return {
        "videoId": identifier(path),
        "title": tag("title", path.stem),
        "genre": tag("genre", ""),
        "artists": [{"name": artist, "id": artist}],
        "album": {"name": album, "id": album},
        "duration": f"{length // 60}:{length % 60:02}" if length else "",
        "track": tag("tracknumber", "0").split("/")[0].zfill(4),
    }


def picture(path):
    try:
        audio = mutagen.File(path)
        pictures = getattr(audio, "pictures", [])
        tags = getattr(audio, "tags", {}) or {}
        if pictures:
            source = BytesIO(pictures[0].data)
        elif tags.get("covr"):
            source = BytesIO(tags["covr"][0])
        elif hasattr(tags, "getall") and tags.getall("APIC"):
            source = BytesIO(tags.getall("APIC")[0].data)
        else:
            source = next(
                (
                    path.parent / name
                    for name in (
                        "cover.jpg",
                        "folder.jpg",
                        "Cover.jpg",
                        "cover.png",
                        "Folder.jpg",
                    )
                    if (path.parent / name).is_file()
                    and not (path.parent / name).is_symlink()
                ),
                None,
            )
            if source is None:
                return None, DEFAULT
        if isinstance(source, BytesIO):
            data = source.getbuffer()
            if data.nbytes > MAX_BYTES:
                return None, DEFAULT
            key = ("bytes", hashlib.sha256(data).digest())
        else:
            stat = source.stat()
            if stat.st_size > MAX_BYTES:
                return None, DEFAULT
            key = ("file", str(source), stat.st_mtime_ns, stat.st_size)
        with _pictures_lock:
            if key in _pictures:
                _pictures.move_to_end(key)
                return _pictures[key]
        result = decode_cover(source)
        if result[0] is not None:
            with _pictures_lock:
                _pictures[key] = result
                _pictures.move_to_end(key)
                if len(_pictures) > 12:
                    _pictures.popitem(last=False)
        return result
    except (OSError, ValueError, mutagen.MutagenError):
        return None, DEFAULT


def _clear_picture_cache():
    with _pictures_lock:
        _pictures.clear()


picture.cache_clear = _clear_picture_cache


def _read_catalog_cache(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    if (
        isinstance(data, dict)
        and data.get("version") == CATALOG_VERSION
        and isinstance(data.get("tracks"), dict)
    ):
        return data["tracks"]
    return {}


def _cached_song(entry, modified, size, video_id):
    if (
        not isinstance(entry, list)
        or len(entry) != 3
        or type(entry[0]) is not int
        or type(entry[1]) is not int
        or entry[:2] != [modified, size]
    ):
        return None
    song = entry[2]
    fields = {"videoId", "title", "genre", "duration", "track"}
    if (
        not isinstance(song, dict)
        or song.keys() != fields | {"album", "artists"}
        or song["videoId"] != video_id
        or not all(isinstance(song[key], str) for key in fields)
    ):
        return None
    artists = song.get("artists")
    if not isinstance(artists, list) or len(artists) != 1:
        return None
    if not all(
        isinstance(group, dict)
        and group.keys() == {"id", "name"}
        and all(isinstance(group.get(key), str) for key in ("id", "name"))
        for group in (song.get("album"), artists[0])
    ):
        return None
    return song


class Catalog:
    def __init__(self, root):
        self.root = root.resolve(strict=True)
        if not self.root.is_dir() or not os.access(self.root, os.R_OK | os.X_OK):
            raise NotADirectoryError
        self.path = settings().with_name(f"local-{identifier(self.root)}.json")
        self.files = {}
        self.songs = []
        self.groups = defaultdict(list)
        self.playlists = []
        self.managed = {}
        self.playlist_dir = self.root / "STATIK Playlists"
        cache_path = library.snapshot(self.path, "Catalog")
        cached = _read_catalog_cache(cache_path)
        tracks = {}
        lists = []
        for directory, _, names in os.walk(self.root):
            for name in names:
                path = Path(directory) / name
                ext = path.suffix.lower()
                if ext not in AUDIO and ext not in {".m3u", ".m3u8", ".pls"}:
                    continue
                try:
                    stat = path.stat(follow_symlinks=False)
                except OSError:
                    continue
                if not S_ISREG(stat.st_mode):
                    continue
                if ext in {".m3u", ".m3u8", ".pls"}:
                    lists.append(path)
                elif ext in AUDIO:
                    relative = str(path.relative_to(self.root))
                    song = _cached_song(
                        cached.get(relative),
                        stat.st_mtime_ns,
                        stat.st_size,
                        identifier(path),
                    )
                    if song is None:
                        song = info(path)
                    tracks[relative] = [stat.st_mtime_ns, stat.st_size, song]
                    self.files[song["videoId"]] = str(path)
                    self.songs.append(song)
                    self.groups["Album", song["album"]["id"]].append(song)
                    self.groups["Artist", song["artists"][0]["id"]].append(song)
        if tracks != cached:
            try:
                library.write(
                    cache_path, {"version": CATALOG_VERSION, "tracks": tracks}
                )
            except (OSError, ValueError):
                pass
        self.songs.sort(key=lambda x: x["title"].casefold())
        by_path = {self.files[x["videoId"]]: x for x in self.songs}
        for path in sorted(lists):
            key = identifier(path)
            try:
                lines = path.read_text(
                    encoding="utf-8-sig", errors="replace"
                ).splitlines()
            except OSError:
                continue
            for line in lines:
                line = line.strip()
                if path.suffix.lower() == ".pls":
                    if not line.lower().startswith("file"):
                        continue
                    line = line.partition("=")[2]
                if not line or line.startswith("#") or "://" in line:
                    continue
                candidate = os.path.normpath(path.parent / line.replace("\\", "/"))
                if candidate in by_path:
                    self.groups["Playlist", key].append(by_path[candidate])
            self.playlists.append({"title": path.stem, "playlistId": key})
            if path.parent == self.playlist_dir and lines[:2] == ["#EXTM3U", "#STATIK"]:
                self.managed[key] = (path, lines)

    def edit_playlist(self, rows, key=None, name=None):
        if self.playlist_dir.is_symlink():
            raise ValueError(
                "Choose a library without a linked STATIK Playlists directory."
            )
        self.playlist_dir.mkdir(exist_ok=True)
        old = None
        if key:
            if key not in self.managed:
                raise ValueError(
                    "Imported playlist · press C to save an editable copy."
                )
            old, original = self.managed[key]
            if len(self.groups["Playlist", key]) != len(original) - 2:
                raise ValueError(
                    "Playlist has missing tracks · press C to save a copy."
                )
            if (
                old.is_symlink()
                or old.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                != original
            ):
                raise ValueError("Playlist changed on disk · press f to rescan.")
        if name is not None:
            name = name.strip()
            if (
                not name
                or name.startswith(".")
                or any(c in name for c in ("/", "\\", "\n", "\r", "\0"))
            ):
                raise ValueError("Choose a simple playlist name.")
            path = self.playlist_dir / (name + ".m3u8")
        else:
            path = old
        lines = ["#EXTM3U", "#STATIK"]
        for item in rows:
            relative = os.path.relpath(self.files[item["videoId"]], self.playlist_dir)
            if any(c in relative for c in ("\n", "\r")):
                raise ValueError("Cannot save a filename containing a line break.")
            lines.append("./" + relative)
        content = "\n".join(lines) + "\n"
        if path == old:
            with NamedTemporaryFile(
                "w", dir=self.playlist_dir, delete=False, encoding="utf-8"
            ) as tmp:
                try:
                    tmp.write(content)
                    tmp.close()
                    os.replace(tmp.name, path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
        else:
            with path.open("x", encoding="utf-8") as f:
                f.write(content)
            if old:
                old.unlink()
        new = identifier(path)
        if key and new != key:
            del self.managed[key]
            self.groups.pop(("Playlist", key), None)
            self.playlists[:] = [p for p in self.playlists if p["playlistId"] != key]
        if new not in self.managed:
            self.playlists.append({"title": path.stem, "playlistId": new})
        self.groups["Playlist", new] = rows.copy()
        self.managed[new] = (path, lines)
        return new, path.stem

    def fetch(self, route, key):
        if route in ("Home", "Songs"):
            return self.songs
        if route == "Search":
            terms = key.casefold().split()
            rows = []
            for song in self.songs:
                haystack = " ".join(
                    (
                        song["title"],
                        song["album"]["name"],
                        song["artists"][0]["name"],
                        song["genre"],
                    )
                ).casefold()
                if all(term in haystack for term in terms):
                    rows.append(song)
            return rows
        if route in ("Albums", "Artists"):
            return [
                {
                    "title": name,
                    "resultType": kind.lower(),
                    "browseId": name,
                    "count": len(self.groups[kind, name]),
                }
                for kind, name in sorted(self.groups)
                if kind == route[:-1]
            ]
        rows = self.groups.get((route, key), [])
        if route == "Album":
            return sorted(rows, key=lambda s: (s["track"], s["title"]))
        return rows
