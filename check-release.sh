#!/usr/bin/env bash
# Run from the checkout or an extracted source archive. No desktop installation.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
for cmd in uv mpv tmux playerctl dbus-run-session omarchy; do
  command -v "$cmd" >/dev/null || { echo "Missing release test tool: $cmd" >&2; exit 1; }
done
for script in ytm install.sh check-release.sh; do bash -n "$script"; done
uv lock --check
if ! /usr/bin/python3 -I glycin_decode.py 16777216 1 < assets/turntable.png > /dev/null ||
   ! /usr/bin/magick -size 1x1 xc:black -write jpeg:/dev/null sixel:- > /dev/null; then
  echo "Artwork check failed. Check glycin, bubblewrap, python-gobject, gdk-pixbuf2 and imagemagick." >&2
  exit 1
fi
uv sync --locked
uv run --frozen ruff check ./*.py
uv run --frozen ruff format --check ./*.py
omarchy plugin validate "$PWD/statik.player"
./ytm --version
uv run --frozen pytest -q -rs
