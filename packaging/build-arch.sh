#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
output=${1:?Usage: packaging/build-arch.sh OUTPUT_DIRECTORY}
mkdir -p -- "$output"
output=$(realpath -- "$output")
mkdir -p -- "$repo/.local-build"
work=$(mktemp -d "$repo/.local-build/arch.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/statik"
cd "$repo"
# Package one reviewed revision, never untracked local files or home metadata.
[[ $(git rev-parse --show-toplevel) == "$repo" ]] || exit 1
revision=$(git rev-parse HEAD)
export SOURCE_DATE_EPOCH=$(git show -s --format=%ct "$revision")
git archive "$revision" | tar -xf - -C "$work/statik"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$SOURCE_DATE_EPOCH" \
    --mode='u+rwX,go+rX,go-w' -cf - -C "$work" statik | gzip -n >"$work/statik-source.tar.gz"
digest=$(sha256sum "$work/statik-source.tar.gz" | cut -d ' ' -f1)
sed "s/SOURCE_SHA256/$digest/" "$work/statik/packaging/PKGBUILD" >"$work/PKGBUILD"
# makepkg records both its starting directory and build directory in .BUILDINFO.
# Give those directories a stable name without moving the checkout or outputs.
bwrap --dev-bind / / --tmpfs /tmp \
    --bind "$work" /tmp/statik-build --bind "$output" /tmp/statik-output \
    --chdir /tmp/statik-build --setenv TMPDIR /tmp \
    --setenv BUILDDIR /tmp/statik-build --setenv PKGDEST /tmp/statik-output \
    -- makepkg --nodeps --cleanbuild --clean --noconfirm
