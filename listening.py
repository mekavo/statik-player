"""Source-private listening totals and recommendation ranking."""

import json
import random
from time import monotonic

import library
from music import details, episode, fetch, label, title


class Listening:
    def __init__(self, bookmark=None):
        self.path = library.snapshot(bookmark, "Listening") if bookmark else None
        self.tracks = {}
        self.dirty = False
        self.reset_track()
        if self.path:
            try:
                data = json.loads(self.path.read_text())
                self.tracks = {
                    key: row
                    for key, row in data.items()
                    if isinstance(row, dict)
                    and all(isinstance(row.get(k), str) for k in ("title", "artist"))
                    and isinstance(row.get("seconds"), (float, int))
                    and 0 <= row["seconds"] < 1e12
                    and isinstance(row.get("plays"), int)
                }
            except (OSError, ValueError, AttributeError):
                pass

    def reset_track(self):
        self.last = None
        self.elapsed = 0
        self.counted = False

    def sample(self, song, position, duration, rate=1.0):
        now = monotonic()
        previous = self.last
        self.last = now, position
        if not previous or not song:
            return
        delta = position - previous[1]
        wall = now - previous[0]
        delta /= rate
        if not 0 < delta <= min(5, wall + 0.4):
            return
        key = song["videoId"]
        if key not in self.tracks:
            self.tracks[key] = {
                "title": title(song),
                "artist": details(song),
                "seconds": 0.0,
                "plays": 0,
            }
        row = self.tracks[key]
        self.elapsed += delta
        row["seconds"] += delta
        if not self.counted and self.elapsed >= min(
            30, duration / 2 if duration else 30
        ):
            row["plays"] += 1
            self.counted = True
        self.dirty = True

    def flush(self):
        if self.path and self.dirty:
            library.write(self.path, self.tracks)
            self.dirty = False

    def summary(self):
        artists = {}
        rows = sorted(self.tracks.values(), key=lambda r: -r["seconds"])
        for row in rows:
            name = row["artist"]
            artists[name] = artists.get(name, 0) + row["seconds"]

        def clock(seconds):
            m, s = divmod(int(seconds), 60)
            return f"{m // 60}h {m % 60:02}m {s:02}s" if m >= 60 else f"{m}m {s:02}s"

        plays = sum(r["plays"] for r in rows)
        lines = [
            f"{clock(sum(artists.values()))}   ·   {plays} {'play' if plays == 1 else 'plays'}   ·   {len(rows)} {'track' if len(rows) == 1 else 'tracks'}"
        ]
        for heading, pairs in [
            ("TOP ARTISTS", sorted(artists.items(), key=lambda x: -x[1])),
            (
                "TOP TRACKS",
                [(r["title"] + " — " + r["artist"], r["seconds"]) for r in rows],
            ),
        ]:
            lines.append("\n" + heading)
            for i, (name, seconds) in enumerate(pairs[:5], 1):
                lines.append(
                    f"{i}   {clock(seconds):>10}   {' '.join(name.split())[:42]}"
                )
        if not rows:
            return "Play a song to start collecting listening time."
        return "\n".join(lines)


def recommendations(api, local, seed, excluded, familiar, preference=0, variety=False):
    """Rank a finite batch. No web requests in local mode."""
    rows = api.songs if local else fetch(api, "Radio", seed["videoId"])
    pool = []
    seen = set(excluded)
    seen.add(seed["videoId"])
    for row in rows:
        if (
            not row
            or episode(row)
            or not (vid := row.get("videoId"))
            or vid in seen
            or row.get("isAvailable") is False
        ):
            continue
        seen.add(vid)
        pool.append(row)
    if local:
        random.shuffle(pool)

        def score(row):
            return (
                4
                * (details(row) == details(seed) and details(seed) != "Unknown artist")
                + 3 * bool(seed.get("genre") and row.get("genre") == seed["genre"])
                + 2
                * bool(
                    seed.get("album")
                    and label(row.get("album")) == label(seed["album"])
                )
            )

        pool.sort(key=score, reverse=True)
    if preference:
        pool.sort(key=lambda row: preference * int(row["videoId"] in familiar))
    if variety:
        artists = set()
        first, rest = [], []
        for row in pool:
            artist = details(row)
            (rest if artist in artists else first).append(row)
            artists.add(artist)
        pool = first + rest
    return pool[:20]
