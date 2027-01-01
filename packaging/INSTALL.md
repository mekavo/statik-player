# Install STATIK Player on Omarchy

Download `statik-player-1.0.0-16-x86_64.pkg.tar.zst` and `SHA256SUMS` from the [official v1.0.0 release](https://github.com/mekavo/statik-player/releases/tag/v1.0.0). Save both in an empty folder and open a terminal there.

This package is unsigned. SHA-256 checks that the download matches the published file. Someone who replaces both the package and the checksum could defeat that check.

```bash
grep -E '^[0-9a-f]{64}  statik-player-1[.]0[.]0-16-x86_64[.]pkg[.]tar[.]zst$' SHA256SUMS | sha256sum --check -
```

Proceed only if the named package reports `OK` with no errors. If the check fails, stop and download both files again. If your system requires signed local packages, keep that policy enabled and skip this installation.

```bash
sudo pacman -U ./statik-player-1.0.0-16-x86_64.pkg.tar.zst
```

Run the install on an up-to-date Omarchy system. Pacman resolves system dependencies and asks before installing. Pacman manages Python dependencies, including Omarchy’s yt-dlp. Keep the Omarchy repository enabled and perform full system upgrades. The source installer still uses the Python lockfile. It currently targets Arch x86_64 with Python 3.14. Upgrade STATIK along with a future Python minor-version upgrade.

## Browser access

After installation or upgrade, press **i** and explicitly choose **Allow and sign in** before browser cookies are used. Cancel to continue without granting access. For revocation, see the Browser session section of the packaged README.

## Choose either order

- **App first.** Open STATIK from the app launcher after installing. The first launch adds the bundled mini-player once if no STATIK widget exists. If bar setup needs attention, run `/usr/bin/statik-player --setup` from an Omarchy terminal.
- **Marketplace first.** Install **STATIK Mini Player** (`statik.player`), open the card, and choose **Install STATIK Player**. Once Pacman finishes, the open card checks for the launcher and offers **Open STATIK Player**. First launch reuses the Marketplace copy and keeps its bar position.

Press **F2** and choose a folder to play local files. For YouTube Music, press **i** and sign in to the supported default browser that opens. If the default browser is unsupported or unavailable, STATIK opens its dedicated Firefox profile and reads that profile for playback. If sign-in fails, check that YouTube Music is signed into the expected account in that window and press **i** to retry. The integration is unofficial and depends on upstream service availability.

## Upgrade, remove, or roll back

Quit STATIK before upgrading. Install the newer verified package with `pacman -U` and open STATIK once. Use `/usr/bin/statik-player --version` to confirm that you are running the packaged build. The setup keeps your existing STATIK settings and bar slot. It removes old STATIK-owned launcher symlinks when it recognizes them. The native package leaves the unrelated `statik` command available to its owning package.

Quit STATIK and run `sudo pacman -R statik-player` to remove the native app. Keep the Marketplace widget if you want to reinstall later, or remove its bar slot and plugin through Omarchy. User state, local playlists and the dedicated Firefox profile are retained. Remove them separately only if desired.

To restore the frozen source RC6 release, remove the native package first, back up your state, and follow the RC6 archive's installation instructions. Use the verified archive and checksum from that release.

## Release preparation

Build with `packaging/build-arch.sh OUTPUT_DIRECTORY` in an isolated Arch environment with Python 3.14, Bubblewrap, makepkg and fakeroot. Generate `SHA256SUMS` from the final package and source archive. Test the exact files, then verify the downloaded release assets against those hashes.
