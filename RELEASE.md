# STATIK Player 1.0.0

This release includes the native Arch package, the Omarchy mini player, and sandboxed artwork processing.

The updated 1.0.0 candidate keeps Now Playing on the right in wide windows and moves it above the transport in narrow or short windows. The close icon hides the player while audio continues. The bar uses a taller white turntable icon.

## Release candidate 16

- Arch revision 1.0.0-16 documents SHA-256 checks for the unsigned package in the installer guide and widget help. The player code is unchanged from RC15.

## Release candidate 15

- Arch revision 1.0.0-15 includes the full-resolution cover and tmux repaint fixes, improved browser handoff, playback controls, library caching and launcher setup.
- Browser cookie access now requires explicit consent before first use, including after upgrade. Cancel is the default. See README for revocation and retained data.
- The widget includes its own MIT notice and artwork credits. Build native packages from a clean Git checkout in an isolated Arch build environment, not a personal desktop.

## Changes since RC6

- The public app is **STATIK Player** and the native package and executable are both `statik-player`. **STATIK Mini Player** retains the existing widget ID.

- The native Arch package uses Pacman-managed Python libraries and registers a desktop launcher.
- The Marketplace card opens the official GitHub Releases page when the player is missing. The native launcher reuses the installed widget and its existing bar slot.
- The native package opens the supported default browser for sign-in. When it falls back to Firefox, it uses a dedicated profile for sign-in and playback.

- The Omarchy installer installs missing system packages through Pacman and creates the locked Python environment.
- Sign-in uses a supported installed default browser, with Firefox available as a fallback. The same fallback is used for the sign-in handoff and browser session reads.
- Upgrades installed from a new directory can replace existing launchers that point to a previous STATIK installation.

## RC6 changes since RC5

- Remote, embedded and local artwork use Glycin 2 with Bubblewrap. The player accepts only bounded RGB frames and skips invalid artwork. The terminal renderer and mini player no longer require Pillow or textual-image.
- The installer checks decoding and encoding with the bundled turntable. See the [installation guide](README.md#installation-and-checks).

## Changes since the RC4 archive

The dedicated Hyprland player runs in a private tmux session. The mini player can start playback with the full window closed. Keep the bundled `statik.tmux.conf` beside the launcher.

The mini player adds Play mix, a playback indicator and an artist and title tooltip. The card retains its layout and previous cover during track changes. Background launches skip the splash, and resizing dismisses it. On battery, STATIK now prepares the next link earlier to shorten manual skips.

The offline launcher test uses a stand-in player and closes two pseudo-terminals in succession. On Omarchy, also check that audio continues when Foot closes, **Expand** restores the same track and position, the collapse icon targets the reopened window, and **q** ends the session.

## RC4 changes since RC3

- Default browser detection now calls the desktop helper directly and times out after five seconds.
- The mini player identifies saved playback with a library-specific resume ID and reads existing RC3 session snapshots.

## Changes since RC2

- The bar card adds artwork colors, a live meter, seeking, volume, queue navigation and playback controls. Resume checks the restored track and account or local library before playing.
- Higher-resolution cover requests fall back to the original thumbnail.
- The installer includes the four-corner expand button for fresh installations and upgrades.

## Earlier changes since RC1

- Start Mix and Endless Play extend the queue using YouTube Music radio or local tags. Track actions, drag reordering, the command palette and listening statistics are available in both modes.
- Podcasts include show search, saved episodes, per-episode resume and independent speed controls.
- STATIK provides desktop media controls over MPRIS, a five-band equalizer and power-aware visualization and stream preparation.
- The Omarchy turntable opens the mini player. The four-corner expand icon opens or restores the full player. New installs use the `statik.player` ID. Upgrades keep an existing STATIK widget slot.
- Oversized cover images are skipped. The new limits are 12 MiB and 16,777,216 pixels.

## Candidate checks

Run `./check-release.sh` in an extracted copy. It checks the dependency lock, scripts, code style, plugin manifest, version consistency and offline tests. It requires the installation tools plus playerctl and dbus-run-session. The tests use synthetic accounts, a private session bus and a null audio output. Repeat the checks with Python 3.12 and the desktop Python version. Check for skipped tests before promotion.

For an upgrade, quit the player and back up the state directory and local playlists first. Run `./install.sh --no-bar` to preserve the bar layout. For a fresh install with the widget use `./install.sh`. See [installation and rollback](README.md#release-checks-and-rollback).

## Before publishing 1.0

- Confirm personalized Home, playlists, browser reconnect and channel isolation with live accounts. Check that an expired session gives clear recovery instructions.
- Play a song, seek, reorder the queue, skip, start a mix, play a podcast at a different speed and verify resume after restarting. Repeat playback in local mode and verify that a saved playlist survives a rescan.
- On an Omarchy desktop, check hardware media keys, hide/restore, the popup, and audio continuity through AC and battery transitions. Record any measured power results separately.
- Run a fresh dependency audit for the final lockfile and check the system image packages separately.
- Include the [MIT license](LICENSE) with the code. Preserve the [artwork attribution](README.md#artwork) and review the [service limits](README.md#service-limits).
- Use the reviewed source archive to seed a new public repository. Existing local Git history includes personal author metadata. Do not publish private state, cookies, logs or signed media URLs.
- Bind release review and signing to the final tagged commit and its exact artifacts. Keep the RC tags available for rollback.
