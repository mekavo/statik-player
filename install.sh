#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
if (( $# > 1 )) || [[ -n ${1:-} && $1 != --no-bar ]]; then
  echo "Usage: ./install.sh [--no-bar]" >&2
  exit 2
fi
fail() {
  printf 'STATIK setup: %s\n' "$*" >&2
  exit 1
}

(( EUID != 0 )) || fail 'Run ./install.sh as your desktop user. It will use sudo for system packages.'
command -v omarchy >/dev/null || fail 'Run the installer on Omarchy.'
[[ -x /usr/bin/pacman ]] || fail 'The Omarchy installer requires Pacman.'
if [[ ${1:-} != --no-bar ]]; then
  omarchy shell shell ping >/dev/null 2>&1 ||
    fail 'Open a terminal in your Omarchy desktop session and run ./install.sh there.'
fi

# A bare Arch package database is authoritative even when PATH exposes tools
# from a language manager. Pacman resolves their system dependencies.
packages=(python uv nodejs mpv foot tmux playerctl libpulse wireplumber dbus
          xdg-utils glycin bubblewrap python-gobject gdk-pixbuf2 imagemagick)
if ! /usr/bin/pacman -T pulse-native-provider >/dev/null; then
  packages+=(pipewire-pulse)
fi
if ! /usr/bin/pacman -T jack >/dev/null; then
  packages+=(pipewire-jack)
fi
if [[ ! -x /usr/bin/python3 ]] ||
   ! /usr/bin/python3 -c 'from browser_session import browser_for_sign_in; raise SystemExit(browser_for_sign_in()[0] is None)'; then
  packages+=(firefox)
fi

if missing=$(/usr/bin/pacman -T "${packages[@]}"); then
  printf 'System dependencies are installed.\n'
else
  result=$?
  [[ $result == 127 && -n $missing ]] || fail 'Could not check the Pacman package database.'
  mapfile -t missing_packages <<<"$missing"
  printf 'Installing required system packages: %s\n' "${missing_packages[*]}"
  printf 'Pacman will bring system packages up to date in the same transaction.\n'
  sudo -- /usr/bin/pacman -Syu --needed -- "${missing_packages[@]}" ||
    fail 'Pacman did not complete. Review the package manager output and rerun setup.'
fi
/usr/bin/pacman -T "${packages[@]}" >/dev/null || fail 'System package installation is incomplete.'
for cmd in node mpv foot tmux playerctl pactl wpctl xdg-open dbus-run-session; do
  command -v "$cmd" >/dev/null || fail "Installed runtime command is unavailable: $cmd"
done
browser=$(/usr/bin/python3 -c 'from browser_session import browser_for_sign_in; print(browser_for_sign_in()[0] or "")')
[[ -n $browser ]] || fail 'Could not find a supported browser after installation.'
if ! /usr/bin/python3 -I glycin_decode.py 16777216 1 < assets/turntable.png > /dev/null ||
   ! /usr/bin/magick -size 1x1 xc:black -write jpeg:/dev/null sixel:- > /dev/null; then
  echo "Artwork check failed. Check glycin, bubblewrap, python-gobject, gdk-pixbuf2 and imagemagick." >&2
  exit 1
fi
/usr/bin/uv sync --locked --no-dev --python /usr/bin/python3
omarchy plugin validate "$PWD/statik.player"
expected_version=$("$PWD/ytm" --version)
mkdir -p "$HOME/.local/bin" "$HOME/.config/omarchy/plugins"
# An upgrade may be extracted to a new directory. Only replace an old link
# that resolves to a STATIK launcher with its accompanying project metadata.
check_launcher() {
  local link=$1 previous
  [[ -e $link || -L $link ]] || return 0
  [[ -L $link ]] || fail "Existing launcher is a regular file: $link"
  previous=$(readlink -f -- "$link") || fail "Existing launcher cannot be resolved: $link"
  [[ $previous == "$PWD/ytm" ]] && return 0
  /usr/bin/python3 -I - "$previous" <<'PYTHON' ||
from pathlib import Path
import sys
import tomllib

launcher = Path(sys.argv[1])
try:
    with launcher.with_name("pyproject.toml").open("rb") as metadata:
        project = tomllib.load(metadata)["project"]
    assert project["name"] == "ytm-tui"
    assert launcher.name == "ytm" and launcher.is_file()
    assert launcher.with_name("app.py").is_file()
except (OSError, TypeError, ValueError, KeyError, AssertionError):
    raise SystemExit(1) from None
PYTHON
    fail "Existing launcher belongs to another installation: $link"
}

check_launcher "$HOME/.local/bin/statik-player"
plugin_id=$(/usr/bin/python3 "$PWD/plugin_id.py" --stage-widget "$PWD/statik.player")
widget="$HOME/.config/omarchy/plugins/$plugin_id"
omarchy plugin validate "$widget"
ln -sfnT -- "$PWD/ytm" "$HOME/.local/bin/statik-player"
/usr/bin/python3 "$PWD/plugin_id.py" --source-launcher
mkdir -p "$HOME/.local/share/applications"
install -Dm644 assets/turntable.png "$HOME/.local/share/icons/statik.png"
cat > "$HOME/.local/share/applications/YTM.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=STATIK Player
Comment=Local and YouTube Music player
Keywords=YTM;YouTube;Music;TUI;
Exec="$HOME/.local/bin/statik-player" --window
Terminal=false
Icon=$HOME/.local/share/icons/statik.png
Categories=AudioVideo;Audio;Player;
EOF
legacy="$HOME/.local/share/applications/YouTube Music TUI.desktop"
if [[ -f $legacy ]] && grep -Fxq "Exec=\"$HOME/.local/bin/ytm\" --window" "$legacy"; then
  rm -- "$legacy"
fi
if [[ ${1:-} != --no-bar ]]; then
  for attempt in {1..12}; do
    if omarchy plugin list | awk -v id="$plugin_id" '$1 == id {found=1} END {exit !found}'; then break; fi
    sleep 0.5
  done
  omarchy bar put "$plugin_id" --section right ||
    fail 'Could not add the bar widget. Rerun setup in the Omarchy desktop session.'
fi
[[ $("$HOME/.local/bin/statik-player" --version) == "$expected_version" ]] ||
  fail 'The installed launcher did not report the expected version.'
printf '\n%s is ready. Open STATIK Player from your application launcher and press i.\n' "$expected_version"
printf 'Sign into YouTube Music in %s, then return to STATIK.\n' "$browser"
