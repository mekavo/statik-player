import hashlib
import json
import os
import sys
from pathlib import Path

from yt_dlp.cookies import extract_cookies_from_browser
from ytmusicapi import YTMusic
from ytmusicapi.exceptions import YTMusicError
from ytmusicapi.helpers import initialize_headers

import library
from browser_session import browser_for_sign_in, native_profile

# Network failures and incomplete response shapes from the unofficial API.
API_ERRORS = (
    YTMusicError,
    OSError,
    LookupError,
    ValueError,
    TypeError,
    AttributeError,
    RuntimeError,
)


def browser():
    """Use one yt-dlp browser specification for both catalog and playback."""
    override = os.getenv("YTM_BROWSER") if os.getenv("STATIK_NATIVE") != "1" else None
    if override:
        name = override
    else:
        name, launcher = browser_for_sign_in()
        if profile := native_profile(name, launcher):
            return f"firefox:{profile}"
    if not name:
        return None
    engine, sep, profile = name.partition(":")
    # Hyprland's automatic keyring detection can skip Brave's newer session cookies.
    if engine == "brave" and sys.platform == "linux":
        engine = "brave+gnomekeyring"
    return engine + sep + profile


def consent_path():
    state = os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state"
    return Path(state) / "ytm-tui" / "browser-access.json"


def allow_browser(profile):
    library.write(
        consent_path(), {"profile": hashlib.sha256(profile.encode()).hexdigest()}
    )


def approved_browser():
    try:
        saved = json.loads(consent_path().read_text())
    except (OSError, ValueError):
        return None
    profile = browser()
    if profile and saved == {"profile": hashlib.sha256(profile.encode()).hexdigest()}:
        return profile
    return None


def connect():
    name = approved_browser()
    if not name:
        return None
    source, _, profile = name.partition(":")
    engine, _, keyring = source.partition("+")
    jar = extract_cookies_from_browser(
        engine, profile=profile or None, keyring=keyring.upper() or None
    )
    cookies = {
        c.name: c.value
        for c in jar
        if c.domain in (".youtube.com", "music.youtube.com", ".music.youtube.com")
        and not c.is_expired()
        and c.path == "/"
    }
    if not cookies.get("__Secure-3PAPISID"):
        return None
    headers = initialize_headers()
    headers.update(
        {
            "cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()),
            "authorization": "SAPISIDHASH",
            "x-goog-authuser": os.getenv("YTM_ACCOUNT", "0"),
        }
    )
    api = YTMusic(dict(headers))
    # Only reuse private data after verifying the active browser channel.
    try:
        info = api.get_account_info()
    except API_ERRORS:
        info = {}
    path = library.account_path(info)
    cached = library.read(path, "Playlists") if path else []
    playlists = cached or api.get_library_playlists(limit=None)
    if not playlists and not info.get("accountName"):
        return None
    if path:
        api.ytm_path = path
        api.ytm_cached = bool(cached)
        if not cached:
            library.cache(path, "Playlists", playlists)
    return api, playlists


def label(value):
    if isinstance(value, list):
        return ", ".join(label(x) for x in value)
    if isinstance(value, dict):
        return value.get("name") or value.get("title") or ""
    return str(value or "")


def title(item):
    return label(item) or label(item.get("artist")) or "Untitled"


def episode(item):
    return (
        item.get("resultType") == "episode"
        or item.get("videoType") == "MUSIC_VIDEO_TYPE_PODCAST_EPISODE"
        or (item.get("browseId") or "").startswith("MPED")
    )


def podcast_rows(api, key):
    if key in ("RDPN", "VLRDPN"):
        data = api.get_episodes_playlist()
        rows = data["episodes"]
    elif key in ("SE", "VLSE"):
        data = api.get_saved_episodes()
        rows = data["tracks"]
    else:
        data = api.get_podcast(key, limit=500)
        rows = data["episodes"]
    return [
        dict(
            row,
            resultType="episode",
            author=label(row.get("podcast"))
            or label(row.get("author"))
            or data.get("title")
            or "Podcast",
            thumbnails=row.get("thumbnails") or data.get("thumbnails") or [],
        )
        for row in rows
        if row.get("videoId")
    ]


def kind(item):
    if item.get("videoId"):
        return "Song"
    if item.get("resultType") == "podcast" or (item.get("browseId") or "").startswith(
        "MPSP"
    ):
        return "Podcast"
    if (item.get("browseId") or "").startswith("VL") or item.get(
        "resultType"
    ) == "playlist":
        return "Playlist"
    if (
        (item.get("browseId") or "").startswith("MPRE")
        or item.get("audioPlaylistId")
        or item.get("resultType") == "album"
    ):
        return "Album"
    if item.get("playlistId"):
        return "Playlist"
    if item.get("browseId"):
        return "Artist"
    return ""


def playlist_id(item):
    return item.get("playlistId") or (item.get("browseId") or "").removeprefix("VL")


def details(item):
    artists = ", ".join(label(a) for a in item.get("artists") or [])
    return (
        artists
        or label(item.get("podcast"))
        or label(item.get("author"))
        or label(item.get("channel"))
        or label(item.get("description"))
        or label(item.get("subscribers"))
        or kind(item)
    )


def cover(item):
    thumbs = item.get("thumbnails") or item.get("thumbnail") or []
    if isinstance(thumbs, dict):
        thumbs = thumbs.get("thumbnails", [])
    return max(thumbs, key=lambda t: t.get("width") or 0)["url"] if thumbs else ""


def sections(groups):
    return [
        dict(row, section=name)
        for name, rows in groups
        if isinstance(rows, list)
        for row in rows
        if isinstance(row, dict) and kind(row)
    ]


def fetch(api, route, key):
    match route:
        case "My Mix":
            return personal_mix(api)
        case "Home":
            return sections((s["title"], s["contents"]) for s in api.get_home(6))
        case "Explore":
            return sections(
                (s.replace("_", " ").title(), v) for s, v in api.get_explore().items()
            )
        case "Liked Music":
            return api.get_liked_songs(limit=1000)["tracks"]
        case "Songs":
            return api.get_library_songs(limit=1000)
        case "Albums":
            return api.get_library_albums(limit=500)
        case "Artists":
            return api.get_library_artists(limit=500)
        case "History":
            return api.get_history()
        case "Podcasts":
            shows = api.get_library_podcasts(limit=500)
            rows = [
                {
                    "title": "Saved episodes",
                    "browseId": "VLSE",
                    "resultType": "podcast",
                    "author": "YouTube Music",
                }
            ]
            for show in shows:
                ref = show.get("browseId") or show.get("podcastId")
                if ref and ref not in ("SE", "VLSE"):
                    rows.append(
                        dict(
                            show,
                            browseId=ref,
                            resultType="podcast",
                            author=label(show.get("channel")) or "Podcast",
                        )
                    )
            return rows
        case "Search":
            prefix, sep, query = key.partition(":")
            if sep and query.strip() and prefix.lower() in ("podcast", "episode"):
                return [
                    dict(r, resultType=prefix.lower())
                    for r in api.search(
                        query.strip(), filter=prefix.lower() + "s", limit=50
                    )
                ]
            return sections(
                (r.get("category") or kind(r), [r]) for r in api.search(key, limit=50)
            )
        case "Playlist":
            return api.get_playlist(key, limit=None)["tracks"]
        case "Album":
            album = api.get_album(key)
            return [
                dict(
                    t,
                    thumbnails=album["thumbnails"],
                    album={"name": album["title"], "id": key},
                )
                for t in album["tracks"]
            ]
        case "Artist":
            artist = api.get_artist(key)
            return sections(
                (k.title(), v.get("results"))
                for k, v in artist.items()
                if isinstance(v, dict)
            )
        case "Podcast":
            return podcast_rows(api, key)
        case "Radio":
            return api.get_watch_playlist(videoId=key, radio=True)["tracks"]
    return []


def personal_mix(api):
    history = api.get_history()
    seeds = []
    for item in history:
        video = item.get("videoId")
        if video and video not in seeds:
            seeds.append(video)
        if len(seeds) == 3:
            break
    if not seeds:
        return []
    seen = set(seeds)
    groups = []
    for video in seeds:
        try:
            groups.append(api.get_watch_playlist(videoId=video, radio=True)["tracks"])
        except API_ERRORS:
            if video == seeds[-1] and not groups:
                raise
    rows = []
    from itertools import zip_longest

    for group in zip_longest(*groups):
        for item in group:
            if (
                item
                and (vid := item.get("videoId"))
                and vid not in seen
                and item.get("isAvailable") is not False
            ):
                seen.add(vid)
                rows.append(item)
                if len(rows) >= 50:
                    return rows
    return rows


def lyric_rows(api, video):
    ref = api.get_watch_playlist(videoId=video).get("lyrics")
    if ref:
        try:
            data = api.get_lyrics(ref, timestamps=True)
        except API_ERRORS:
            data = None
        if not data:
            data = api.get_lyrics(ref)
        if data and data.get("hasTimestamps"):
            return [
                {"title": line.text, "at": line.start_time / 1000}
                for line in data["lyrics"]
            ]
        if data and data.get("lyrics"):
            return [{"title": line} for line in data["lyrics"].splitlines()]
    return [{"title": "No lyrics available"}]
