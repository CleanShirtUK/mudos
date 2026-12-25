#!/usr/bin/env bash
# Build InputPlumber with Mudos's patches (patches/*.patch) for the version
# the package repositories install, so the patched binary runs with that
# package's device configs, udev rules and polkit policy.
#
#   build.sh OUT_DIR [SOURCE_CACHE]
#
# OUT_DIR receives inputplumber and inputplumber.version (the package version
# it was built for; mudos-inputplumber only starts it when they match).
# MUDOS_INPUTPLUMBER_VERSION overrides the version (e.g. 0.86.1-1.1);
# MUDOS_INPUTPLUMBER_JOBS limits cargo's jobs.
set -euo pipefail

out=${1:?usage: build.sh OUT_DIR [SOURCE_CACHE]}
cache=${2:-${XDG_CACHE_HOME:-$HOME/.cache}/mudos/inputplumber-source}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

pkgver=${MUDOS_INPUTPLUMBER_VERSION:-}
if [[ -z $pkgver ]]; then
    pkgver=$(pacman -Si inputplumber 2>/dev/null | awk '$1 == "Version" { print $3; exit }')
fi
[[ -n $pkgver ]] || { echo "inputplumber: no package version to build for" >&2; exit 1; }
upstream=${pkgver#*:}
upstream=${upstream%-*}
tag=v$upstream
src=$cache/$tag

mkdir -p "$cache"
exec 9>"$cache/.$tag.lock"
flock 9

if ! { [[ -d $src/.git ]] && GIT_CEILING_DIRECTORIES="$cache" git -C "$src" rev-parse --verify HEAD >/dev/null 2>&1; }; then
    rm -rf "$src"
    tmp=$(mktemp -d "$cache/.clone.XXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT
    git -c advice.detachedHead=false clone -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60 -q --depth 1 --branch "$tag" https://github.com/ShadowBlip/InputPlumber.git "$tmp"
    GIT_CEILING_DIRECTORIES="$cache" git -C "$tmp" rev-parse --verify HEAD >/dev/null 2>&1
    mv -T "$tmp" "$src"
    trap - EXIT
fi
# Start from the release itself every time (keeping cargo's target/).
git -C "$src" reset -q --hard
git -C "$src" clean -qfd -e target
git -C "$src" apply --whitespace=nowarn "$here"/patches/*.patch

cargo build --quiet --manifest-path "$src/Cargo.toml" --release --locked \
    ${MUDOS_INPUTPLUMBER_JOBS:+--jobs "$MUDOS_INPUTPLUMBER_JOBS"}
install -Dm755 "$src/target/release/inputplumber" "$out/inputplumber"
printf '%s\n' "$pkgver" > "$out/inputplumber.version"
