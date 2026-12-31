"""Context-aware commands for STATIK's Ctrl+K palette."""

from functools import partial

from textual.app import SystemCommand
from textual.screen import ModalScreen


def commands(ui, screen):
    if isinstance(screen, ModalScreen):
        return
    actions = [
        ("Play or pause", "space"),
        ("Next track", "n"),
        ("Previous track", "p"),
        ("Seek forward", "right"),
        ("Seek back", "left"),
        ("Volume up", "plus"),
        ("Volume down", "minus"),
        ("Mute or unmute", "M"),
        ("Search", "slash"),
        ("Filter this view", "ctrl+f"),
        ("Refresh library", "f"),
        ("Equalizer and audio presets", "F5"),
        ("Podcast playback speed", "F6"),
        ("Start mix and tune recommendations", "g"),
        ("Toggle Endless Play", "E"),
        ("Shuffle upcoming tracks", "s"),
        ("Cycle repeat mode", "l"),
        ("Change visualizer", "v"),
        ("Listening statistics", "S"),
        ("Sleep timer", "z"),
        ("Toggle mini player", "m"),
        ("Switch to YouTube Music" if ui.local else "Switch to local music", "F2"),
        ("Create playlist", "c"),
        ("Help and shortcuts", "question_mark"),
        ("Quit STATIK", "q"),
    ]
    if ui.query("#hide"):
        actions.append(("Hide to bar", "H"))
    if not ui.local:
        actions.extend(
            [
                ("Reconnect YouTube Music", "i"),
                ("Open in browser", "b"),
                ("Show lyrics", "y"),
            ]
        )
    if ui.selected.get("videoId"):
        actions.extend(
            [
                ("Track actions", "F4"),
                ("Play next", "x"),
                ("Add to queue", "e"),
                ("Add to playlist", "A"),
                ("Show album", "a"),
                ("Show artist", "t"),
            ]
        )
        if not ui.local:
            actions.append(("Like or unlike track", "L"))
    if (
        ui.page[0] == "Queue"
        and ui.listing.highlighted is not None
        and ui.listing.highlighted > ui.index
    ):
        actions.extend(
            [
                ("Move queue item up", "left_square_bracket"),
                ("Move queue item down", "right_square_bracket"),
                ("Remove from queue", "d"),
            ]
        )
    if ui.local and ui.page[0] == "Playlist":
        actions.extend([("Copy playlist", "C"), ("Rename playlist", "R")])
    for name, key in actions:
        hint = {
            "space": "Space",
            "slash": "/",
            "question_mark": "?",
            "left_square_bracket": "[",
            "right_square_bracket": "]",
        }.get(key, key)
        yield SystemCommand(name, hint, partial(ui.run_shortcut, key))
    for route in ui.routes:
        yield SystemCommand("Go to " + route, "Library", partial(ui.open_route, route))
