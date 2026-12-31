# Install STATIK Player on Omarchy

Use the [official STATIK release](https://github.com/mekavo/statik-player/releases/latest). Download the `statik-player-*.pkg.tar.zst` package, its same-named `.sig`, and the release public key. Compare the **full signing fingerprint** against a trusted independent source before trusting the key. The release must list that fingerprint and the SHA-256 digest of the package.

Use the actual downloaded package and signature filenames below. The key file name is an example.

```bash
gpg --import statik-release-key.asc
gpg --fingerprint
gpg --verify statik-player-1.0.0-15-x86_64.pkg.tar.zst.sig statik-player-1.0.0-15-x86_64.pkg.tar.zst
```

Confirm that the verification succeeds with the expected signer. To let Pacman validate the adjacent signature too, add the verified key to its keyring and locally sign the verified fingerprint. Pacman uses its own keyring. Keep signature checking enabled.

```bash
sudo pacman-key --add statik-release-key.asc
sudo pacman-key --lsign-key YOUR_VERIFIED_FULL_FINGERPRINT
sudo pacman -U ./statik-player-1.0.0-15-x86_64.pkg.tar.zst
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

Build with `packaging/build-arch.sh OUTPUT_DIRECTORY` on Arch with Python 3.14, Bubblewrap, makepkg and fakeroot. Build from reviewed source. Test the exact output before signing. The release owner signs the finished package with the designated OpenPGP key and uploads the package, signature, checksum, public key, and these instructions to the GitHub release. Keep the signing private key outside the development and packaging environments.
