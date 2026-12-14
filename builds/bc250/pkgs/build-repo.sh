#!/usr/bin/env bash
# Build the [mudos-bc250] pacman repository: the BC-250 packages no other
# repository carries (umr, cyan-skillfish-governor-smu), for the bc250 image
# and for System › Updates on installed consoles.
#
#   builds/bc250/pkgs/build-repo.sh            build into dist/repo-bc250
#   builds/bc250/pkgs/build-repo.sh --publish  ...and upload it as the GitHub
#                                              release "bc250-repo" (gh)
#
# Build on an up-to-date CachyOS/Arch: the packages link the libraries there.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
OUT=$ROOT/dist/repo-bc250
REPO=mudos-bc250
TAG=bc250-repo
mkdir -p "$OUT"
for pkg in umr cyan-skillfish-governor-smu; do
    work=$(mktemp -d)
    cp "$HERE/$pkg/PKGBUILD" "$work/"
    (cd "$work" && PKGDEST="$OUT" makepkg --force --cleanbuild --noconfirm)
    rm -rf "$work"
done
# Only the newest file of each package stays in the repository.
cd "$OUT"
rm -f "$REPO".db* "$REPO".files*
repo-add --remove "$REPO.db.tar.gz" $(ls -t *.pkg.tar.zst | awk -F- '{n=$0; sub(/-[^-]+-[^-]+-[^-]+$/, "", n); if (!seen[n]++) print $0}')
# GitHub release assets cannot be symlinks: real files under the names pacman asks for.
for f in "$REPO.db" "$REPO.files"; do cp -fL "$f" "$f.real" && mv -f "$f.real" "$f"; done
ls -l "$OUT"
if [[ ${1:-} == --publish ]]; then
    gh release view "$TAG" >/dev/null 2>&1 || gh release create "$TAG" --title "BC-250 package repository" \
        --notes "pacman repository [mudos-bc250] for the Mudos bc250 image: umr, cyan-skillfish-governor-smu. Not a Mudos release." \
        --latest=false
    gh release upload "$TAG" --clobber "$REPO.db" "$REPO.files" "$REPO.db.tar.gz" "$REPO.files.tar.gz" ./*.pkg.tar.zst
fi
