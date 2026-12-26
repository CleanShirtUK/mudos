#!/usr/bin/env bash
# Build Maxima (the console's EA CLI) at the release Mudos pins (./version)
# with Mudos's patches (patches/*.patch): game-rewritten .dlf licences omit
# <Nonce> and add <EndTime>, which upstream v0.14.4 rejects (B51).
#
#   build.sh OUT_DIR [SOURCE_CACHE]
#
# OUT_DIR receives maxima-cli and maxima-cli.version (the release and the
# patches' hash: install.sh keeps a binary whose stamp matches, and falls back
# to the upstream release otherwise). MUDOS_MAXIMA_JOBS limits cargo's jobs.
set -euo pipefail

out=${1:?usage: build.sh OUT_DIR [SOURCE_CACHE]}
cache=${2:-${XDG_CACHE_HOME:-$HOME/.cache}/mudos/maxima-source}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
tag=$(<"$here/version")
want_commit=ba49e440f333d6c9dc3d5b503654eeb5efd4a83e
src=$cache/$tag

mkdir -p "$cache"
exec 9>"$cache/.$tag.lock"
flock 9

if ! { [[ -d $src/.git ]] && [[ "$(GIT_CEILING_DIRECTORIES="$cache" git -C "$src" rev-parse --verify HEAD 2>/dev/null)" == "$want_commit" ]]; }; then
    rm -rf "$src"
    tmp=$(mktemp -d "$cache/.clone.XXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT
    git -c advice.detachedHead=false clone -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 -q --depth 1 --branch "$tag" https://github.com/Starkka15/Maxima.git "$tmp"
    got_commit=$(GIT_CEILING_DIRECTORIES="$cache" git -C "$tmp" rev-parse --verify HEAD)
    if [[ $got_commit != "$want_commit" ]]; then
        echo "maxima: expected commit $want_commit for $tag, got $got_commit" >&2
        exit 1
    fi
    mv -T "$tmp" "$src"
    trap - EXIT
fi
git -C "$src" reset -q --hard
git -C "$src" clean -qfd -e target
git -C "$src" apply --whitespace=nowarn "$here"/patches/*.patch

# Upstream v0.14.4 pins nightly in rust-toolchain.toml for unused feature gates
# and string_remove_matches, and does not ship a committed Cargo.lock;
# RUSTC_BOOTSTRAP=1 builds cleanly on Arch's rustc.
RUSTC_BOOTSTRAP=1 cargo build --quiet --manifest-path "$src/Cargo.toml" --release -p maxima-cli \
    ${MUDOS_MAXIMA_JOBS:+--jobs "$MUDOS_MAXIMA_JOBS"}
install -Dm755 "$src/target/release/maxima-cli" "$out/maxima-cli"
bash "$here/stamp" > "$out/maxima-cli.version"
