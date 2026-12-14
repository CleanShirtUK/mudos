#!/usr/bin/env bash
# Publish a Mudos release on GitHub from what is built in dist/:
#   builds/release.sh v2026.12.14-dev.1 [--stable] [--notes FILE]
# Uploads the three OS images built from this commit (dist/mudos-{pc,handheld,bc250}-<version>.iso,
# where <version> is the tag without its -dev.N part) and a Mudos Desktop bundle made here.
# A tag with -dev is a pre-release (the Dev channel); --stable is required for a full release.
# The images must be built first (as root): sudo ./builds/build-iso.sh pc|handheld|bc250
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TAG=${1:?usage: $0 <tag> [--stable] [--notes FILE]}; shift
STABLE=0; NOTES=""
while [[ $# -gt 0 ]]; do
    case $1 in --stable) STABLE=1; shift ;; --notes) NOTES=${2:?}; shift 2 ;; *) echo "unknown option $1" >&2; exit 2 ;; esac
done
[[ $TAG =~ ^v[0-9] ]] || { echo "tags start with v<date>" >&2; exit 2; }
[[ $TAG == *-dev* && $STABLE == 1 ]] && { echo "a -dev tag cannot be a stable release" >&2; exit 2; }
[[ $TAG != *-dev* && $STABLE == 0 ]] && { echo "a tag without -dev is a full release: pass --stable" >&2; exit 2; }
cd "$ROOT"
[[ -z $(git status --porcelain --untracked-files=no) ]] || { echo "commit first: releases are built from a clean tree" >&2; exit 1; }
VERSION=${TAG%%-dev*}
COMMIT=$(git rev-parse HEAD)
DIST=$ROOT/dist
isos=()
for p in pc handheld bc250; do
    iso=$DIST/mudos-$p-$VERSION.iso
    [[ -f $iso ]] || { echo "missing $iso: sudo ./builds/build-iso.sh $p" >&2; exit 1; }
    (cd "$DIST" && sha256sum "$(basename "$iso")" > "$(basename "$iso").sha256")
    isos+=("$iso" "$iso.sha256")
done
# Mudos Desktop: the parts it installs from (install-desktop.sh), and Discord's SDK when present.
DESK=mudos-desktop-$TAG
stage=$(mktemp -d)
git archive --prefix="$DESK/" HEAD daemon desktop recipes shell/discord system/lib | tar -x -C "$stage"
if sdk=$(bash shell/discord/find-sdk) && [[ -n $sdk ]]; then
    mkdir -p "$stage/$DESK/third_party" && cp -a "$sdk" "$stage/$DESK/third_party/discord-social-sdk"
fi
tar -czf "$DIST/$DESK.tar.gz" -C "$stage" "$DESK"
rm -rf "$stage"
(cd "$DIST" && sha256sum "$DESK.tar.gz" > "$DESK.tar.gz.sha256")
git tag -f "$TAG" "$COMMIT"
git push -f origin "refs/tags/$TAG"
notes=${NOTES:+--notes-file "$NOTES"}
gh release create "$TAG" --target "$COMMIT" --title "Mudos $TAG" \
    $([[ $STABLE == 1 ]] && echo --latest || echo --prerelease) \
    ${notes:---notes "Mudos $TAG ($COMMIT): OS images for pc, handheld and bc250, and Mudos Desktop."} \
    "${isos[@]}" "$DIST/$DESK.tar.gz" "$DIST/$DESK.tar.gz.sha256"
