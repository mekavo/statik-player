# STATIK Player

**Analog soul. Digital sound.**

Play YouTube Music, podcasts and local albums from the terminal on Omarchy. Pick a track, tuck the player into the bar and keep listening while you work.

![STATIK showing a sample local music library, playlists and album art](docs/library.png)

[Installation guide](packaging/INSTALL.md) · [Browser privacy](#browser-session) · [Release notes](RELEASE.md)

## Start listening

- **Bring your own music.** Press **F2** to choose a local folder. Browse albums and playlists without signing in.
- **Connect YouTube Music.** Press **i** to review browser access and sign in. STATIK is an unofficial client.
- **Stay on the keyboard.** Press **/** to search, **Space** to pause and **Ctrl+K** to find a command.

<details>
<summary>See the command palette</summary>

![Searchable commands for playlists, queue, visualizer and audio presets](docs/commands.png)

</details>

## The player and the Omarchy bar

Run `statik-player` (source installs may also have legacy aliases) or choose **STATIK** from Omarchy's launcher. One player runs per desktop session. Closing the dedicated Hyprland window leaves STATIK running in a private tmux session. The mini player can pause or resume playback, start a selected song or restore the last saved track without opening a window. Expand to reconnect an account or choose music if no track is available. Press **q** in the full player to stop playback and quit. Closing an inline terminal still ends its session. On Omarchy, click the turntable to toggle the mini player. Click the four-corner expand icon to open or restore the full player. Click the four inward-facing corners in the upper right or press **Shift+H** to hide the dedicated window while playback continues. Exit fullscreen first. The window shrinks toward the bar icon and expands back using Hyprland’s animations. Run `statik-player --window` to restore it if the bar is unavailable. Press **q** to quit.

The bar turntable shows STATIK’s current state on the record (▶ playing, Ⅱ paused, ■ stopped). The red label returns when STATIK is closed or MPRIS is unavailable.

On the bar icon, middle-click skips forward, right-click goes back, and the wheel changes system volume. The wheel and +/− keys adjust the default PipeWire output for all apps in 5% steps. STATIK follows mute and device changes using wpctl and pactl. An “App volume” label indicates the fallback player-only control.

With no track loaded, click **Play mix** on the turntable card. STATIK starts from a playable song on the current page or looks in your library, likes and My Mix. It starts the first song while recommendations load. **Resume** restores a saved session. Use **Open STATIK** if you need to reconnect.

During skips, the mini player keeps the previous cover and colors while the next cover loads. The timeline stays in place and seeking becomes available once the duration is known.

The translucent mini player uses the full player’s artwork colors, a blurred cover backdrop and a live audio meter. Click or drag the timeline to seek. Use the heart on signed-in YouTube Music songs, shuffle upcoming songs or cycle repeat. Click the speaker to mute, scroll over the meter or use −/+ for volume. **Up next** expands to five tracks. Click a row to play it. Press **Tab** to move between controls, **Enter** to activate one, or **Esc** to dismiss the card. The popup uses the local control socket only while open. It never needs a separate browser session.

On a normal exit with a bookmarked track, STATIK saves display metadata and a small thumbnail in a private session file at `$XDG_RUNTIME_DIR/ytm-tui/card.json`. **Resume** in the card launches STATIK and starts playback only if the restored account or local library and track match. The snapshot expires with your desktop session. The full player’s per-library bookmarks persist across reboots.

On a foreground launch, the Technics record spins for up to 1.8 seconds. Resizing dismisses it. Background launches skip the animation. Press a key to dismiss it or launch with `STATIK_SPLASH=0 statik`.

## Commands and desktop controls

Press **Ctrl+K** to search actions by name. Type part of a command, use the arrows to select a result and press **Enter**. **Esc** cancels. The menu includes library destinations and actions available for the current selection. Open **Queue** with **u**, then drag an upcoming song onto another upcoming song or move the highlighted song with **[** and **]**. The playing track and earlier entries stay in place. Reordering updates the prepared next track and clears the shuffle undo history.

STATIK registers as `org.mpris.MediaPlayer2.statik` on the desktop session bus. Use your desktop's media keys, or target it directly with `playerctl -p statik play-pause`. If multiple players are open, desktop controls follow the player selected by the desktop. STATIK keeps working without D-Bus. Set `STATIK_MPRIS=0` before launching to disable desktop integration. Other apps on the same session bus can see the track title, artist, album, duration and playback state, and can control playback, including volume and quitting. Volume follows STATIK's normal system output or app fallback. The interface omits browser credentials, file locations and stream links.

## Sound

**F5** opens the five-band equalizer. On the preset row, use **←** or **→** to preview Flat, Bass boost, Warm, Vocal clarity, Bright or Rock. Select a frequency and use **←** or **→** or the on-screen buttons for 1 dB adjustments up to ±6 dB. **Save** keeps the settings and **Esc** restores the previous sound. Boosts reduce the input gain to reserve headroom. Flat bypasses equalization.

**F6** selects a podcast speed from 0.75× through 2× with pitch correction. Music returns to 1×. STATIK stores these device preferences in `$XDG_STATE_HOME/ytm-tui/sound.json` (normally `~/.local/state/ytm-tui/sound.json`). They apply across sources and contain no listening history.

## Mixes and listening statistics

Click **✦ Mix** or press **g** to start from the current song. With nothing playing, the highlighted song becomes the starting point. To pick another song, right-click it or press **F4**. Starting a mix from the playing song keeps its position and replaces the upcoming queue after recommendations arrive. Reopen the menu to save the mix as a private YouTube Music playlist or a local M3U8 playlist, or stop adding recommendations.

YouTube Music supplies radio suggestions. Local mixes rank tracks by artist, genre and album without contacting YouTube. Choose Familiar or Discovery to favor tracks played in STATIK or tracks new to STATIK. More variety prioritizes distinct artists. The optional 30 or 60 minute mix timer sets the player’s sleep timer when the mix starts. Press **z** to change or cancel it.

**Shift+E** toggles Endless Play for ordinary music queues. It starts off and adds tracks near the end. Repeat disables automatic additions. Mixes refill automatically while new recommendations are available. A local library can cycle through earlier tracks with Endless Play enabled. Switching sources or restarting resets automatic additions. Existing queued tracks are kept in the normal playback bookmark.

**Shift+S** shows listening time, top artists and tracks for this source. A play counts after 30 seconds or half the track, whichever is shorter. Statistics start with this version. The player saves titles, artists, play counts and listening seconds locally beside each channel or folder’s snapshots. Without a verified bookmark, statistics are session-only.

## Podcasts

Open **Podcasts** in the YouTube Music sidebar for saved episodes, subscribed shows and New Episodes when the account provides it. Press **/** there to search shows. From any YouTube Music view use `podcast: science` or `episode: astronomy` for a focused search. Select a show, then an episode. STATIK saves individual episode positions locally for each verified channel. **←** rewinds 15 seconds and **→** advances 30 seconds. Episodes stay separate from music recommendations.

## Local music

Press **F2** to change sources. This stops playback and saves the current position. On first use, select a music folder or enter its path and confirm. No default folder is scanned. **F3** changes the folder and **f** rescans it. STATIK reads tags, artwork and local entries in M3U, M3U8 and PLS playlists. Only tracks inside the chosen library are included.

Use **c** to create a playlist, **A** to add a track, **R** to rename, **[** and **]** to reorder and **d** to remove an entry. Imported lists are read-only. **C** saves an editable copy. Edits write M3U8 files under `STATIK Playlists` in the chosen folder and leave audio files alone.

## Listening

STATIK remembers the last song and playback position for each verified channel. On restart, press **Resume** or **Space** to continue. The queue, current index and repeat mode are restored alongside your position. Completed songs restart from the beginning. STATIK saves on exit, on pause and about every 15 seconds during playback. The private bookmark under `$XDG_STATE_HOME/ytm-tui` (normally `~/.local/state/ytm-tui`) holds playback state and private library snapshots. Saved pages appear after channel verification and refresh in the background. Local folders have separate bookmarks.

If your browser session is unavailable, Home prompts you to reconnect with **i**. Explore and Search are still available.

The percentage shows the current volume. Click **−** or **+** to adjust it in 5% steps. Click **Mute** or press **M** to mute or unmute the system output. When “App volume” appears, these controls affect STATIK alone.

The bottom bar uses Nerd Font media icons. Hover over a button for its action and keyboard shortcut. The central button switches between play, pause and retry. With an empty queue, Play starts the highlighted song. Hover over the timeline to preview a time. Click to jump or drag the playhead and release to seek. Seeking works while paused and becomes available once the track duration is known.

**Shuffle** reorders upcoming tracks. Select it again to restore the order of the remaining tracks. Editing the queue, starting a new list or restarting clears the undo history. **Repeat** cycles through off, all and one. Under 46 columns use **s** and **l** for these controls.

Use Tab to switch between the library and the results. Enter opens a collection or plays a song and queues the other playable tracks in that view. Esc goes back. At 98 columns and above the right pane previews the selected cover, then follows the playing track. The Omarchy launcher uses Foot for inline SIXEL artwork. Run `ytm --window` to open it or `ytm --inline` to stay in your terminal. Terminals without image support use a lower-resolution text fallback. The default stereo wave plots recent mpv loudness measurements. New samples appear in the center, with the left channel moving left and the right channel moving right. Older samples fade toward the edges. In levels mode the two meter banks show left and right RMS levels measured by mpv before output volume. Mono sources use the same level on both sides. Bright markers hold recent peaks for 300 ms. History shows the louder channel, with the newest sample on the right. The wave follows mpv’s playback clock at up to 30 frames per second. Short peaks between redraws are retained. On battery the wave runs at up to 20 fps and other modes at up to 15 fps. Unfocused meters drop to 10 fps on AC. When the terminal reports lost focus on battery, STATIK suspends both analysis and drawing until focus returns. Spectrum measures bass, midrange and treble in a separate analysis branch. Off removes level analysis while leaving equalization intact.

The player samples two colors from the cover and uses them for highlights, progress, and tinted dark panels. The initial theme stays black and red while browsing. Starting a song activates its cover colors. During playback they stay with the song even when browsing or using a narrow window. Monochrome artwork gets neutral accents. Missing artwork restores the default palette. Colors are cached with the image and do not change the desktop theme or transparency.

| Keys | Action |
| --- | --- |
| /, Enter | Search |
| Ctrl+K | Search commands |
| F5, F6 | Equalizer, podcast playback speed |
| [ and ] or drag | Move upcoming tracks in Queue |
| Ctrl+F | Filter this view and playlists |
| m | Toggle compact player, floating in the dedicated Hyprland window |
| x, j | Play next, jump to the current queue entry |
| z | Cycle sleep timer from 15 to 90 minutes or off |
| B | Open YouTube Music settings in the browser |
| h, u, f | Home, queue, refresh current view |
| g, Shift+E, Shift+S | Mix options, toggle Endless Play, listening statistics |
| F4 or right-click | Actions for the selected song or episode |
| Shift+H | Hide the dedicated window |
| Space, n, p | Toggle, next, back (restart before 0:30; previous track from 0:30 onward) |
| ←, →, −, + | Seek ten seconds or adjust volume |
| v or click the meter | Cycle through stereo wave, stereo levels, scrolling history, spectrum and off |
| e, d | Append a song or remove an upcoming queue item |
| s, l | Shuffle or restore upcoming tracks, cycle repeat off / all / one |
| M | Mute or unmute |
| a, t, r, y | Album, artist, song radio, current lyrics |
| L | Like a selection or remove a known like on the account |
| c, A | Create a private playlist or add the song to an owned playlist |
| b, i | Open selection in browser or reconnect your account |
| ?, q | Help or quit |

My Mix combines recommendations from recent listening history. Lyrics follow playback when timestamps are available. The playlist picker saves on Enter. Esc cancels. Search results do not always include the existing like status. Use Liked Music when removing a like.

## Responsiveness

Repeated selections of a song while connecting reuse its pending lookup. If direct playback stalls before loading, STATIK switches to the YouTube Music route after nine seconds. That fallback has a 22-second startup timeout.

## Playback performance

The player resolves the selected video with yt-dlp and sends its best direct HTTPS audio URL to mpv through private IPC. If direct resolution fails or the URL is rejected before playback, mpv retries through YouTube Music. It keeps up to four links in memory for five minutes. On AC, STATIK prepares the saved song after sign-in and starts preparing one upcoming link as playback begins. On battery it skips the saved-song lookup and waits one second before preparing the next link, unless the current track is already near its end. This trades some battery use for faster manual skips. A failed lookup is remembered for up to 30 seconds so a skip can go straight to the fallback. Battery state is cached for 30 seconds and the audio format stays the same. During the last 15 seconds it queues the next source in the same mpv process for gapless playback where supported. Network latency or an unavailable stream can still cause a gap. Interrupted streams get up to two retries from the last known position. Audio is never saved to disk by STATIK.

## Browser session

**First use and upgrades:** No permission is inherited from older versions. Press **i** and choose **Allow and sign in** to let STATIK read the selected browser’s cookies for YouTube Music. Cancel is the default. Local music, Explore and Search do not require consent. Permission persists for that browser selection (including any explicit profile), not for a particular Google account. Changing accounts in that browser can change the active library. To revoke, quit STATIK with **q**, remove `${XDG_STATE_HOME:-$HOME/.local/state}/ytm-tui/browser-access.json` and reopen. This does not sign you out of the browser.

STATIK stores the selected folder, relative music paths, catalog tags, bookmarks, library snapshots and listening statistics under `${XDG_STATE_HOME:-$HOME/.local/state}/ytm-tui/`. Desktop media controls can see track titles, artists and albums over MPRIS. Quit and back up the state directory before removing saved data. Local playlists live separately in your music folder. A dedicated fallback Firefox profile, when used, lives under `${XDG_DATA_HOME:-$HOME/.local/share}/statik/firefox/` and survives uninstall.

The app uses yt-dlp to read cookies from a supported installed default browser, or from Firefox when the default browser cannot be used. For Brave on Linux it uses the desktop Secret Service keyring for both library access and playback. The reader can access the browser cookie store. If the playlist list is empty, STATIK checks the YouTube account menu before showing a signed-in state. The catalog client keeps only YouTube cookies in memory. mpv invokes yt-dlp with the same browser selection to resolve audio. The app does not write an authentication file or ask for your password. Press **i** to open YouTube Music in the default browser, finish sign-in there and return to the terminal. It checks for the session every five seconds for up to 24 attempts. If the keyring is locked or the selected browser profile is wrong, sign-in may fail. Use e.g. `YTM_BROWSER=brave:Default ytm` to choose a profile. `YTM_ACCOUNT` selects the catalog account index (default 0).

## Installation and checks

The native Arch package uses Pacman to install dependencies and ships with its locked Python libraries. Choose app-first installation or start from the Omarchy Marketplace widget. [Native package installation and SHA-256 verification](packaging/INSTALL.md)

### Source installation

On Omarchy, extract the release archive to a permanent directory you own. Open a terminal in the Omarchy desktop session, change to that directory, and run `./install.sh` as your normal user. The installer checks system packages, installs missing ones through Pacman, and creates its own locked Python environment. If system packages are missing, accept the normal sudo and Pacman prompts. The package transaction may update the system as well. The installer verifies artwork decoding, registers the application launcher, and adds the mini player to the bar.

Open **STATIK** from the application launcher or click the turntable icon. Press **i**, sign into YouTube Music in the browser that opens, then return to STATIK. STATIK uses a supported installed default browser when available. Otherwise, the installer makes Firefox available for sign-in and leaves your desktop default alone. Local playback works without an account.

Use `./install.sh --no-bar` to install the application and widget files while preserving the existing bar layout. Run `statik-player --version` to verify the installation. Keep the extracted directory in place because the installed launchers point to it. For development checks run `./check-release.sh`. See the [service limits](#service-limits) for the unofficial YouTube Music integration.

## Release checks and rollback

Run `./check-release.sh` for the complete offline release checks. The local playback test uses mpv with a null audio output. For a manual check, open Home, confirm the expected playlists, resume a track, skip, change sources and restart. A verified same-channel reconnect preserves playback. Switching channels or reconnecting without a verifiable channel clears the old queue and prepared links before restoring any new bookmark.

Before upgrading, quit STATIK, preserve any local edits and back up `$XDG_STATE_HOME/ytm-tui` (normally `~/.local/state/ytm-tui`) outside the repository. To roll back, reinstall the previous verified package using `sudo pacman -U` or rerun `./install.sh` from the previous verified source archive, matching your installation method. Verify `statik-player --version` and, for a native install, `pacman -Q statik-player`. Local playlist files live in the chosen music folder and should be backed up with that library. Avoid sharing the state directory, browser cookies or signed stream URLs.

## Service limits

This is an unofficial personal client. [YouTube Data API](https://developers.google.com/youtube/v3/docs) covers search and playlists with [desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app), but does not document YouTube Music's personalized Home feed or a standalone audio stream. [YouTube API policies](https://developers.google.com/youtube/terms/developer-policies/) restrict separating audio and background playback. This app uses ytmusicapi and mpv/yt-dlp instead. Service changes can break it and use may conflict with YouTube terms.

Home and search load a subset of results. Songs and likes request 1,000 entries, albums and artists 500. Playback history may differ from the website. Casting, downloads, uploads, video playback and full library editing are outside this version. Use **b** to continue on the website.

## License

STATIK’s source code is available under the [MIT License](LICENSE). Copyright (c) 2026 STATIK contributors. The adapted [turntable artwork](#artwork) is licensed separately under CC BY-SA 2.5.

## Artwork

The turntable graphics in `assets/` (including `STATIK.png` and `STATIK.txt`), the desktop and widget icons, and the animated frames generated by `startup.py` adapt [Technics SL-1200MK2 by Dydric, derivative by 32bitmaschine](https://commons.wikimedia.org/wiki/File:Technics_SL-1200MK2-2.jpg). The photograph was isolated, cropped, adjusted for contrast, rendered with dot-art, lettered and animated. The adapted artwork is shared under [CC BY-SA 2.5](https://creativecommons.org/licenses/by-sa/2.5/).
