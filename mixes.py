"""Queue extensions for the Textual player."""

import asyncio

from dialogs import Actions, PlaylistDialog
from listening import Listening, recommendations
from music import API_ERRORS, episode, title


class MixControls:
    def reset_features(self, path=None):
        self.stop_mix()
        self.endless = False
        self.preference = 0
        self.variety = False
        self.mix_minutes = 0
        self.stats = Listening(path)

    def stop_mix(self):
        self.workers.cancel_group(self, "recommend")
        self.mixing = self.fetching = False
        self.mix_start = 0
        self.waiting_next = False

    def stats_dialog(self):
        name = "Local library" if self.local else "YouTube Music"
        scope = name if self.stats.path else "This session"
        self.push_screen(
            Actions(
                scope + "  ·  Listening time\n" + self.stats.summary(),
                [(None, "Close")],
                stats=True,
            )
        )

    def mix_menu(self, seed=None, initial=0):
        seed = seed or self.current or self.selected
        choices = []
        if seed.get("videoId") and not episode(seed):
            choices.append(("start", "✦  Start mix · replace upcoming tracks"))
        if self.mixing:
            choices.extend(
                [("stop", "Stop refilling this mix"), ("save", "Save mix as playlist")]
            )
        choices.extend(
            [
                (
                    "endless",
                    "∞  Endless Play   ·   " + ("On" if self.endless else "Off"),
                ),
                (
                    "preference",
                    "Familiarity   ·   "
                    + {0: "Balanced", 1: "Discovery", -1: "Familiar"}[self.preference],
                ),
                (
                    "variety",
                    "Artists   ·   " + ("More variety" if self.variety else "Similar"),
                ),
                (
                    "timer",
                    "Mix timer   ·   "
                    + (f"{self.mix_minutes} min" if self.mix_minutes else "Continuous"),
                ),
                ("stats", "Listening statistics"),
                (None, "Cancel"),
            ]
        )

        def choose(action):
            if action == "start":
                self.request_mix(seed)
            elif action == "stop":
                self.stop_mix()
                self.endless = False
                self.draw_player()
            elif action == "save":
                self.save_mix()
            elif action == "stats":
                self.stats_dialog()
            elif action == "endless":
                self.control("endless")
            elif action in ("preference", "variety", "timer"):
                if action == "timer":
                    self.mix_minutes = {0: 30, 30: 60, 60: 0}[self.mix_minutes]
                elif action == "preference":
                    self.preference = {0: 1, 1: -1, -1: 0}[self.preference]
                else:
                    self.variety = not self.variety
                self.mix_menu(seed, [key for key, _ in choices].index(action))

        heading = (
            " ".join(title(seed).split())[:42]
            if seed.get("videoId")
            else "Choose a song to start a mix"
        )
        self.push_screen(
            Actions("✦  MIX   /   " + heading, choices, initial=initial), choose
        )

    def save_mix(self):
        rows = self.queue[self.mix_start :]
        owner = self.api
        if not self.local and not self.signed:
            return self.notify("Sign in to save a private playlist.")

        def save(name):
            if not name or self.api is not owner:
                return
            if self.local:
                try:
                    self.catalog.edit_playlist(rows, name=name)
                except (OSError, ValueError):
                    return self.notify(
                        "Could not save mix. Check the name and folder access."
                    )
                self.build_nav()
                self.notify("Saved local mix")
            else:
                self.run_worker(
                    self.save_playlist(name, None, rows), group="account-edit"
                )

        self.push_screen(
            PlaylistDialog(
                heading="Save local mix" if self.local else "Save private mix"
            ),
            save,
        )

    def request_mix(self, seed=None):
        if episode(seed or self.current) or (
            seed is None and self.queue and episode(self.queue[-1])
        ):
            return
        if seed is not None:
            if not seed.get("videoId") or seed.get("isAvailable") is False:
                return self.notify("Select a playable song first.")
        elif (
            self.fetching
            or self.repeat
            or not self.current
            or not (self.mixing or self.endless)
        ) or len(self.queue) - self.index > (4 if self.mixing else 2):
            return
        self.fetching = True
        self.draw_state()
        self.run_worker(self.extend_queue(seed), group="recommend", exclusive=True)

    async def extend_queue(self, seed):
        fresh = seed is not None
        owner = self.api
        original = self.queue
        index = self.index
        version = self.queue_version
        source = seed if fresh else original[-1]
        excluded = {
            r["videoId"] for r in (original[: index + 1] if fresh else original)
        }
        try:
            try:
                batch = await asyncio.to_thread(
                    recommendations,
                    owner,
                    self.local,
                    source,
                    excluded,
                    set(self.stats.tracks),
                    self.preference,
                    self.variety,
                )
            except API_ERRORS:
                return self.notify(
                    "Could not load recommendations. Your queue is unchanged."
                )
            if (
                owner is not self.api
                or original is not self.queue
                or (fresh and (index != self.index or version != self.queue_version))
            ):
                return
            if not fresh:
                existing = {r["videoId"] for r in original}
                batch = [r for r in batch if r["videoId"] not in existing]
            if not batch and not fresh and self.local and self.endless:
                # Start a new pass only after the catalog has been exhausted.
                # Keep current and upcoming songs out of the next pass.
                batch = await asyncio.to_thread(
                    recommendations,
                    owner,
                    True,
                    source,
                    {r["videoId"] for r in original[self.index :]},
                    set(self.stats.tracks),
                    self.preference,
                    self.variety,
                )
                if (
                    owner is not self.api
                    or original is not self.queue
                    or version != self.queue_version
                ):
                    return
            if not batch:
                return self.notify("No new tracks found. Your queue is unchanged.")
            if fresh:
                self.checkpoint(force=True)
                if self.mix_minutes:
                    self.set_sleep(self.mix_minutes)
                self.repeat = 0
                self.mixing = True
                same = self.current.get("videoId") == source["videoId"]
                self.queue = (
                    original[: self.index + 1] + batch if same else [source, *batch]
                )
                self.mix_start = self.index if same else 0
                if not same or (
                    not self.waiting_next
                    and self.player.state
                    in (
                        "Ready",
                        "Failed",
                        "Finished",
                        "Unavailable",
                    )
                ):
                    self.start(self.mix_start)
                elif self.player.state == "Resume":
                    self.start(self.index, self.player.position)
            else:
                self.queue.extend(batch)
            self.queue_changed(f"✦  Added {len(batch)} tracks")
            if self.waiting_next and self.index + 1 < len(self.queue):
                self.start(self.index + 1)
        finally:
            # A cancelled worker must not clear a replacement worker's state.
            if not asyncio.current_task().cancelling():
                self.fetching = self.waiting_next = False
                self.draw_state()
