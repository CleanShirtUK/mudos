#!/usr/bin/env bash
# Publish a Mudos release on GitHub from what is built in dist/:
#   builds/release.sh v2026.12.14-dev.1 [--stable] [--notes FILE] [--source-only] [--no-prebuilt]
# --source-only (dev and rc pre-release tags only): no OS images, for updating
# consoles already installed between image builds: the signed source and Mudos
# Desktop for HEAD (committed and pushed). Mudos Desktop's USB creator skips
# releases without an image, so it keeps offering the last one that has them.
# Uploads the three OS images built from this commit (dist/mudos-{pc,handheld,bc250}-<tag or version>.iso,
# where <version> is the tag without its -dev.N/-rc.N part) and a Mudos Desktop bundle, all from the
# commit the images record. Refuses dirty builds and mixed commits, and dev-SSH
# images except in a dev release while builds/common/dev-ssh-policy allows them (never on -rc or stable).
# Tags with -dev or -rc are pre-releases; --stable is required for a full release.
# The images must be built first (as root): sudo ./builds/build-iso.sh pc|handheld|bc250
# Every release is signed (P1-3): mudos-release.json lists the tag, the commit and each
# asset's sha256, signed with the owner's key ($MUDOS_SIGNING_KEY, default
# ~/.config/mudos-release/release-signing; ssh-keygen asks for its passphrase). Consoles
# install only what that key signed, from the source tarball the manifest names. The
# signature is checked against system/release-signers as committed in the images' commit.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TAG=${1:?usage: $0 <tag> [--stable] [--notes FILE] [--source-only] [--no-prebuilt]}; shift
STABLE=0; NOTES=""; SOURCE_ONLY=0; PREBUILT=1
while [[ $# -gt 0 ]]; do
    case $1 in --stable) STABLE=1; shift ;; --notes) NOTES=${2:?}; shift 2 ;;
        --source-only) SOURCE_ONLY=1; shift ;; --no-prebuilt) PREBUILT=0; shift ;;
        *) echo "unknown option $1" >&2; exit 2 ;; esac
done
[[ $SOURCE_ONLY == 1 && $STABLE == 1 ]] && { echo "--source-only is for pre-releases (-dev or -rc)" >&2; exit 2; }
[[ $TAG =~ ^v[0-9] ]] || { echo "tags start with v<date>" >&2; exit 2; }
IS_DEV=0; IS_RC=0
[[ $TAG == *-dev* ]] && IS_DEV=1
[[ $TAG == *-rc* && $IS_DEV == 0 ]] && IS_RC=1
[[ ( $IS_DEV == 1 || $IS_RC == 1 ) && $STABLE == 1 ]] && { echo "a -dev or -rc tag cannot be a stable release" >&2; exit 2; }
[[ $IS_DEV == 0 && $IS_RC == 0 && $STABLE == 0 ]] && { echo "a tag without -dev or -rc is a full release: pass --stable" >&2; exit 2; }
cd "$ROOT"
VERSION=${TAG%%-dev*}
VERSION=${VERSION%%-rc*}
DIST=$ROOT/dist
KEY=${MUDOS_SIGNING_KEY:-$HOME/.config/mudos-release/release-signing}
[[ -f $KEY ]] || { echo "no signing key at $KEY (set MUDOS_SIGNING_KEY)" >&2; exit 1; }
OUT=$(mktemp -d)          # dist/ belongs to root (the images are built with sudo)
trap 'rm -rf "$OUT"' EXIT
# Tag the commit the images were built from (build-iso.sh records it in
# /opt/mudos-src/.mudos-release), not whatever HEAD is now; all three must agree.
COMMIT=""
isos=()
if [[ $SOURCE_ONLY == 1 ]]; then
    git diff --quiet HEAD -- || { echo "--source-only: commit your changes first" >&2; exit 1; }
    COMMIT=$(git rev-parse HEAD)
fi
for p in pc handheld bc250; do
    [[ $SOURCE_ONLY == 1 ]] && break
    iso=$DIST/mudos-$p-$TAG.iso
    [[ -f $iso ]] || iso=$DIST/mudos-$p-$VERSION.iso
    [[ -f $iso ]] || { echo "missing $iso: sudo ./builds/build-iso.sh $p" >&2; exit 1; }
    size=$(stat -c%s "$iso")
    (( size < 2147483648 )) || { echo "$iso is $size bytes (>= 2 GiB GitHub release asset limit)" >&2; exit 1; }
    sfs=$(bsdtar -tf "$iso" | grep 'airootfs.sfs$' | head -1)
    bsdtar -xOf "$iso" "$sfs" > "$OUT/root.sfs"
    meta=$(unsquashfs -cat "$OUT/root.sfs" opt/mudos-src/.mudos-release)
    # A dev-SSH image carries a key and root login: only dev releases before
    # RC1 may (builds/common/dev-ssh-policy); -rc and stable never.
    if unsquashfs -l "$OUT/root.sfs" | grep -q -E 'root/\.ssh/authorized_keys|sshd_config\.d/[01]0-mudos-dev\.conf'; then
        # shellcheck source=common/dev-ssh-policy
        source "$ROOT/builds/common/dev-ssh-policy"
        if [[ $STABLE == 1 || $IS_RC == 1 || $DEV_SSH_ON_DEV_BUILDS != 1 ]]; then
            echo "$iso was built with dev SSH: rebuild it with --no-dev-ssh" >&2; exit 1
        fi
        echo "note: $(basename "$iso") carries dev SSH (a dev release before RC1)" >&2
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
# What a console's updater installs: the commit's source, in a folder named as
# GitHub's archive names it (mudos-<full commit>).
FULL=$(git rev-parse "$COMMIT^{commit}")
SRCTAR=mudos-source-$TAG.tar.gz
git archive --format=tar.gz --prefix="mudos-$FULL/" -o "$OUT/$SRCTAR" "$FULL"
PRETAR=""; ARCH=""; prebuilt_files=()
if [[ $PREBUILT == 1 ]]; then
    ARCH=$(uname -m)
    PRETAR=mudos-prebuilt-$TAG-$ARCH.tar.gz
    mkdir -p "$OUT/prebuilt-stage/prebuilt"
    bash "$ROOT/builds/common/build-prebuilt.sh" "$OUT/prebuilt-stage/prebuilt" "$FULL"
    tar -czf "$OUT/$PRETAR" -C "$OUT/prebuilt-stage" prebuilt
    prebuilt_files=("$OUT/$PRETAR")
fi
# The signed manifest, checked against the key the images' commit pins.
git show "$FULL:system/release-signers" > "$OUT/signers" 2>/dev/null \
    || { echo "$COMMIT has no system/release-signers: commit the release key first" >&2; exit 1; }
python3 - "$TAG" "$FULL" "$SRCTAR" "$PRETAR" "$ARCH" "$OUT/mudos-release.json" "${isos[@]}" "$OUT/$DESK.tar.gz" "$OUT/$SRCTAR" "${prebuilt_files[@]}" <<'PY'
import hashlib, json, sys
from pathlib import Path
tag, commit, src, pretar, arch, out, *files = sys.argv[1:]
files = [Path(f) for f in files if not f.endswith(".sha256")]
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()
sums = {f.name: digest(f) for f in files}
manifest = {"format": 1, "tag": tag, "commit": commit,
            "source": {"name": src, "sha256": sums[src]}, "assets": sums}
if pretar:
    manifest["prebuilt"] = {"name": pretar, "sha256": sums[pretar], "arch": arch}
Path(out).write_text(json.dumps(manifest, indent=1) + "\n")
PY
rm -f "$OUT/mudos-release.json.sig"
ssh-keygen -Y sign -n mudos-release -f "$KEY" "$OUT/mudos-release.json"
ssh-keygen -Y verify -f "$OUT/signers" -I mudos-release -n mudos-release -s "$OUT/mudos-release.json.sig" \
    < "$OUT/mudos-release.json" >/dev/null \
    || { echo "the signature does not match system/release-signers in $COMMIT: wrong key?" >&2; exit 1; }
# Safe to run again after a failed upload (P2-42): a tag already on $COMMIT
# is kept (one elsewhere stops it), and a release that exists gets the files.
if tagged=$(git rev-parse -q --verify "refs/tags/$TAG^{commit}"); then
    [[ $tagged == "$(git rev-parse "$COMMIT^{commit}")" ]] \
        || { echo "tag $TAG already points at $tagged, not $COMMIT" >&2; exit 1; }
else
    git tag "$TAG" "$COMMIT"
fi
git push origin "refs/tags/$TAG"
assets=("${isos[@]}" "$OUT/$DESK.tar.gz" "$OUT/$DESK.tar.gz.sha256" "$OUT/$SRCTAR" "${prebuilt_files[@]}"
        "$OUT/mudos-release.json" "$OUT/mudos-release.json.sig")
if gh release view "$TAG" >/dev/null 2>&1; then
    echo "release $TAG exists: uploading its files again"
    gh release upload "$TAG" --clobber "${assets[@]}"
else
    notes=${NOTES:+--notes-file "$NOTES"}
    gh release create "$TAG" --target "$COMMIT" --title "Mudos $TAG" \
        $([[ $STABLE == 1 ]] && echo --latest || echo --prerelease) \
        ${notes:---notes "$([[ $SOURCE_ONLY == 1 ]] \
            && echo "Mudos $TAG ($COMMIT): an update for installed consoles and Mudos Desktop, no OS images (install from the last release with images)." \
            || echo "Mudos $TAG ($COMMIT): OS images for pc, handheld and bc250, and Mudos Desktop.")"} \
        "${assets[@]}"
fi
