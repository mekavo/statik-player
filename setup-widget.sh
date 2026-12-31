#!/usr/bin/env bash
set -euo pipefail
root=$(dirname "$(readlink -f "$0")")
if ! command -v omarchy >/dev/null || ! omarchy shell shell ping >/dev/null 2>&1; then
    echo 'Open a terminal in Omarchy and run statik-player --setup to add the bar card.' >&2
    exit 1
fi
runtime=${XDG_RUNTIME_DIR:-/run/user/$UID}
exec 9>"$runtime/statik-setup.lock"
flock 9
state=${XDG_STATE_HOME:-$HOME/.local/state}/ytm-tui
stamp="$state/native-widget-setup"
pending="$stamp.pending"
if [[ ${1:-} == --auto && -f $stamp ]]; then
    exit 0
fi
existing=$(/usr/bin/python3 "$root/plugin_id.py")
add_to_bar=true
if [[ ${1:-} == --auto && ! -f $pending && -d $HOME/.config/omarchy/plugins/$existing ]]; then
    add_to_bar=false
fi
mkdir -p -m 700 "$state"
if "$add_to_bar"; then
    touch "$pending"
fi
id=$(/usr/bin/python3 "$root/plugin_id.py" --stage-widget "$root/statik.player")
# Give Omarchy's file watcher time to register an atomically installed folder.
for attempt in {1..20}; do
    if omarchy plugin list | awk -v id="$id" '$1 == id {found=1} END {exit !found}'; then
        break
    fi
    sleep 0.2
done
/usr/bin/python3 "$root/plugin_id.py" --native-launcher
# Existing Marketplace files remain managed by Omarchy. A put operation keeps an
# existing slot in place. Omit the section so Omarchy searches every bar section.
omarchy plugin validate "$HOME/.config/omarchy/plugins/$id"
if "$add_to_bar"; then
    omarchy bar put "$id"
fi
touch "$stamp"
rm -f "$pending"
