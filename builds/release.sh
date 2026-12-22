#!/usr/bin/env bash
# Publish a Mudos release on GitHub from what is built in dist/:
#   builds/release.sh v2026.12.14-dev.1 [--stable] [--notes FILE]
# Uploads the three OS images built from this commit (dist/mudos-{pc,handheld,bc250}-<version>.iso,
# where <version> is the tag without its -dev.N part) and a Mudos Desktop bundle, all from the
# commit the images record. Refuses dev-SSH images, dirty builds and mixed commits.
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
VERSION=${TAG%%-dev*}
DIST=$ROOT/dist
OUT=$(mktemp -d)          # dist/ belongs to root (the images are built with sudo)
trap 'rm -rf "$OUT"' EXIT
# Tag the commit the images were built from (build-iso.sh records it in
# /opt/mudos-src/.mudos-release), not whatever HEAD is now; all three must agree.
COMMIT=""
isos=()
for p in pc handheld bc250; do
    iso=$DIST/mudos-$p-$VERSION.iso
    [[ -f $iso ]] || { echo "missing $iso: sudo ./builds/build-iso.sh $p" >&2; exit 1; }
    size=$(stat -c%s "$iso")
    (( size < 2147483648 )) || { echo "$iso is $size bytes (>= 2 GiB GitHub release asset limit)" >&2; exit 1; }
    sfs=$(bsdtar -tf "$iso" | grep 'airootfs.sfs$' | head -1)
    bsdtar -xOf "$iso" "$sfs" > "$OUT/root.sfs"
    meta=$(unsquashfs -cat "$OUT/root.sfs" opt/mudos-src/.mudos-release)
    # A dev-SSH image carries a key and root login: never publish one.
    if unsquashfs -l "$OUT/root.sfs" | grep -q -E 'root/\.ssh/authorized_keys|sshd_config\.d/10-mudos-dev\.conf'; then
        echo "$iso was built with --dev-ssh: rebuild it without" >&2; exit 1
    fi
    rm -f "$OUT/root.sfs"
    c=$(python3 -c 'import json,sys; m=json.loads(sys.argv[1]); print(m["commit"] + ("-dirty" if m.get("dirty") else ""))' "$meta")
    [[ $c != *-dirty ]] || { echo "$iso was built from uncommitted changes" >&2; exit 1; }
    [[ -z $COMMIT || $COMMIT == "$c" ]] || { echo "images are from different commits ($COMMIT, $c)" >&2; exit 1; }
    COMMIT=$c
    (cd "$DIST" && sha256sum "$(basename "$iso")") > "$OUT/$(basename "$iso").sha256"
    isos+=("$iso" "$OUT/$(basename "$iso").sha256")
done
git cat-file -e "$COMMIT^{commit}" && git merge-base --is-ancestor "$COMMIT" "origin/$(git rev-parse --abbrev-ref HEAD)" \
    || { echo "push $COMMIT first" >&2; exit 1; }
# Mudos Desktop: the parts it installs from (install-desktop.sh), and Discord's SDK when present.
DESK=mudos-desktop-$TAG
stage=$OUT/stage; mkdir -p "$stage"
git archive --prefix="$DESK/" "$COMMIT" daemon desktop recipes shell/discord system/lib | tar -x -C "$stage"
if sdk=$(bash shell/discord/find-sdk) && [[ -n $sdk ]]; then
    mkdir -p "$stage/$DESK/third_party" && cp -a "$sdk" "$stage/$DESK/third_party/discord-social-sdk"
fi
tar -czf "$OUT/$DESK.tar.gz" -C "$stage" "$DESK"
(cd "$OUT" && sha256sum "$DESK.tar.gz" > "$DESK.tar.gz.sha256")
# Safe to run again after a failed upload (P2-42): a tag already on $COMMIT
# is kept (one elsewhere stops it), and a release that exists gets the files.
if tagged=$(git rev-parse -q --verify "refs/tags/$TAG^{commit}"); then
    [[ $tagged == "$(git rev-parse "$COMMIT^{commit}")" ]] \
        || { echo "tag $TAG already points at $tagged, not $COMMIT" >&2; exit 1; }
else
    git tag "$TAG" "$COMMIT"
fi
git push origin "refs/tags/$TAG"
assets=("${isos[@]}" "$OUT/$DESK.tar.gz" "$OUT/$DESK.tar.gz.sha256")
if gh release view "$TAG" >/dev/null 2>&1; then
    echo "release $TAG exists: uploading its files again"
    gh release upload "$TAG" --clobber "${assets[@]}"
else
    notes=${NOTES:+--notes-file "$NOTES"}
    gh release create "$TAG" --target "$COMMIT" --title "Mudos $TAG" \
        $([[ $STABLE == 1 ]] && echo --latest || echo --prerelease) \
        ${notes:---notes "Mudos $TAG ($COMMIT): OS images for pc, handheld and bc250, and Mudos Desktop."} \
        "${assets[@]}"
fi
