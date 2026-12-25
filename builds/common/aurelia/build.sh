#!/usr/bin/env bash
# Build Aurelia (the console's Steam client) at the release Mudos pins
# (./version) with Mudos's patches (patches/*.patch): the Steam Community's
# controller layouts need QueryFiles by file type and key-value tag.
#
#   build.sh OUT_DIR [SOURCE_CACHE]
#
# OUT_DIR receives aurelia and aurelia.version (the release and the patches'
# hash: install.sh keeps a binary whose stamp matches, and installs the
# upstream release otherwise). MUDOS_AURELIA_JOBS limits cargo's jobs.
set -euo pipefail

out=${1:?usage: build.sh OUT_DIR [SOURCE_CACHE]}
cache=${2:-${XDG_CACHE_HOME:-$HOME/.cache}/mudos/aurelia-source}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
tag=$(<"$here/version")
src=$cache/$tag

mkdir -p "$cache"
exec 9>"$cache/.$tag.lock"
flock 9

if ! { [[ -d $src/.git ]] && GIT_CEILING_DIRECTORIES="$cache" git -C "$src" rev-parse --verify HEAD >/dev/null 2>&1; }; then
    rm -rf "$src"
    tmp=$(mktemp -d "$cache/.clone.XXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT
    git -c advice.detachedHead=false clone -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 -q --depth 1 --branch "$tag" https://github.com/Drackrath/Aurelia.git "$tmp"
    GIT_CEILING_DIRECTORIES="$cache" git -C "$tmp" rev-parse --verify HEAD >/dev/null 2>&1
    mv -T "$tmp" "$src"
    trap - EXIT
fi
git -C "$src" reset -q --hard
git -C "$src" clean -qfd -e target
git -C "$src" apply --whitespace=nowarn "$here"/patches/*.patch

cargo build --quiet --manifest-path "$src/Cargo.toml" --release --locked \
    ${MUDOS_AURELIA_JOBS:+--jobs "$MUDOS_AURELIA_JOBS"}
install -Dm755 "$src/target/release/aurelia" "$out/aurelia"
bash "$here/stamp" > "$out/aurelia.version"
