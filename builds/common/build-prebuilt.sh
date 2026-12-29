#!/usr/bin/env bash
# Build (or reuse from cache) Mudos's prebuilt binaries for a signed release:
#   bash builds/common/build-prebuilt.sh OUT_DIR [COMMIT_SHA]
#
# Runs as a normal (non-root) user on the build machine and populates OUT_DIR
# with the binaries, stamps, dependency record (`deps`), and optional `commit`
# marker that `builds/release.sh` packs into mudos-prebuilt-<tag>-<arch>.tar.gz.
set -euo pipefail

if [[ $EUID -eq 0 ]]; then
    echo "build-prebuilt.sh must run as a non-root user" >&2
    exit 1
fi

out=${1:?usage: $0 OUT_DIR [COMMIT_SHA]}
commit=${2:-}
root=$(cd "$(dirname "$0")/../.." && pwd)
cache_root=${XDG_CACHE_HOME:-$HOME/.cache}/mudos
pre_cache=$cache_root/prebuilt
jobs=$(nproc)

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

dir_hash() {
    local dir=$1 prune=${2:-}
    if [[ -n $prune ]]; then
        (cd "$dir" && find . -path "./$prune" -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')
    else
        (cd "$dir" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')
    fi
}

cleanup_dirs=()
cleanup() {
    for d in "${cleanup_dirs[@]}"; do
        rm -rf "$d"
    done
}
trap cleanup EXIT

src=$root
if [[ -n $commit ]]; then
    full_commit=$(git -C "$root" rev-parse "$commit^{commit}")
    head_commit=$(git -C "$root" rev-parse HEAD)
    if [[ $head_commit != "$full_commit" ]] || ! git -C "$root" diff --quiet "$full_commit" --; then
        export_dir=$(mktemp -d)
        cleanup_dirs+=("$export_dir")
        git -C "$root" archive "$full_commit" | tar -x -C "$export_dir"
        src=$export_dir
    fi
    commit=$full_commit
fi

mkdir -p "$out" "$pre_cache"
prebuilt_sh=$root/builds/common/prebuilt.sh

# --- Shell (+ optional Discord helper) ----------------------------------------
shell_stamp=$(dir_hash "$src/shell" build)
sdk=$(bash "$src/shell/discord/find-sdk")
[[ -n $sdk ]] || sdk=$(bash "$root/shell/discord/find-sdk")
export DISCORD_SDK_DIR=$sdk
shell_cache=$pre_cache/shell-$shell_stamp${sdk:+-discord}
shell_ok=0
if [[ -s $shell_cache/shell.deps && -x $shell_cache/mudos-shell && ( -z $sdk || -x $shell_cache/mudos-discord ) ]]; then
    check_bins=("$shell_cache/mudos-shell")
    [[ -n $sdk ]] && check_bins+=("$shell_cache/mudos-discord")
    if bash "$prebuilt_sh" check-bin "$shell_cache/shell.deps" "${check_bins[@]}" >/dev/null 2>&1; then
        shell_ok=1
        log "prebuilt shell: reusing $shell_cache"
    fi
fi
if [[ $shell_ok == 0 ]]; then
    log "compiling the shell ($jobs jobs)"
    work=$(mktemp -d)
    cleanup_dirs+=("$work")
    cmake -S "$src/shell" -B "$work/shell" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        ${sdk:+-DDISCORD_SDK_DIR="$sdk"} >/dev/null
    ninja -C "$work/shell" >/dev/null
    rm -rf "$shell_cache"
    mkdir -p "$shell_cache"
    cp -a "$work/shell/mudos-shell" "$shell_cache/"
    bins=("$shell_cache/mudos-shell")
    if [[ -x $work/shell/discord/mudos-discord ]]; then
        cp -a "$work/shell/discord/mudos-discord" "$shell_cache/"
        bins+=("$shell_cache/mudos-discord")
    fi
    bash "$prebuilt_sh" record "${bins[@]}" > "$shell_cache/shell.deps"
fi
cp -a "$shell_cache/mudos-shell" "$out/"
[[ -x $shell_cache/mudos-discord ]] && cp -a "$shell_cache/mudos-discord" "$out/"
cp -a "$shell_cache/shell.deps" "$out/shell.deps"
printf '%s\n' "$shell_stamp" > "$out/shell.stamp"

# --- RetroArch ----------------------------------------------------------------
ra_cache=$pre_cache/retroarch
mkdir -p "$ra_cache" "$cache_root/retroarch-source"
MUDOS_RETROARCH_JOBS="$jobs" bash "$src/builds/common/retroarch/build.sh" \
    "$ra_cache/retroarch-mudos" "$cache_root/retroarch-source"
bash "$prebuilt_sh" loads "$ra_cache/retroarch-mudos"
cp -a "$ra_cache/retroarch-mudos" "$ra_cache/retroarch-mudos.build" "$out/"
bash "$prebuilt_sh" record "$out/retroarch-mudos" > "$out/retroarch.deps"

# Combined deps record for prebuilt.sh check (shell, retroarch, optional discord).
dep_bins=("$out/mudos-shell" "$out/retroarch-mudos")
[[ -x $out/mudos-discord ]] && dep_bins+=("$out/mudos-discord")
bash "$prebuilt_sh" record "${dep_bins[@]}" > "$out/deps"

# --- InputPlumber -------------------------------------------------------------
ip_ver=$(pacman -Si inputplumber 2>/dev/null | awk '$1 == "Version" { print $3; exit }' || true)
[[ -n $ip_ver ]] || ip_ver=$(pacman -Q inputplumber 2>/dev/null | cut -d' ' -f2 || true)
if [[ -n $ip_ver ]]; then
    ip_patches=$(cat "$src"/builds/common/inputplumber/patches/*.patch | sha256sum | awk '{print $1}')
    ip_cache=$pre_cache/inputplumber-$ip_ver-${ip_patches:0:16}
    if [[ -x $ip_cache/inputplumber ]] && bash "$prebuilt_sh" loads "$ip_cache/inputplumber" >/dev/null 2>&1; then
        log "prebuilt InputPlumber $ip_ver: reusing $ip_cache"
    else
        log "compiling InputPlumber $ip_ver with Mudos's patches"
        mkdir -p "$ip_cache" "$cache_root/inputplumber-source"
        MUDOS_INPUTPLUMBER_VERSION="$ip_ver" bash "$src/builds/common/inputplumber/build.sh" \
            "$ip_cache" "$cache_root/inputplumber-source"
        printf '%s\n' "$ip_patches" > "$ip_cache/inputplumber.patches"
    fi
    [[ -f $ip_cache/inputplumber.patches ]] || printf '%s\n' "$ip_patches" > "$ip_cache/inputplumber.patches"
    cp -a "$ip_cache/inputplumber" "$ip_cache/inputplumber.version" "$ip_cache/inputplumber.patches" "$out/"
else
    echo "warning: inputplumber package version unavailable; skipping prebuilt InputPlumber" >&2
fi

# --- Aurelia ------------------------------------------------------------------
aurelia_stamp=$(bash "$src/builds/common/aurelia/stamp")
aurelia_cache=$pre_cache/aurelia-$aurelia_stamp
if [[ -x $aurelia_cache/aurelia ]] && bash "$prebuilt_sh" loads "$aurelia_cache/aurelia" >/dev/null 2>&1; then
    log "prebuilt Aurelia $aurelia_stamp: reusing $aurelia_cache"
else
    log "compiling Aurelia $aurelia_stamp"
    mkdir -p "$aurelia_cache" "$cache_root/aurelia-source"
    bash "$src/builds/common/aurelia/build.sh" "$aurelia_cache" "$cache_root/aurelia-source"
fi
cp -a "$aurelia_cache/aurelia" "$aurelia_cache/aurelia.version" "$out/"

# --- Maxima -------------------------------------------------------------------
maxima_stamp=$(bash "$src/builds/common/maxima/stamp")
maxima_cache=$pre_cache/maxima-$maxima_stamp
if [[ -x $maxima_cache/maxima-cli ]] && bash "$prebuilt_sh" loads "$maxima_cache/maxima-cli" >/dev/null 2>&1; then
    log "prebuilt Maxima $maxima_stamp: reusing $maxima_cache"
else
    log "compiling Maxima $maxima_stamp"
    mkdir -p "$maxima_cache" "$cache_root/maxima-source"
    bash "$src/builds/common/maxima/build.sh" "$maxima_cache" "$cache_root/maxima-source"
fi
cp -a "$maxima_cache/maxima-cli" "$maxima_cache/maxima-cli.version" "$out/"

# --- mudos-inputd -------------------------------------------------------------
inputd_stamp=$(dir_hash "$src/inputd" target)
inputd_cache=$pre_cache/inputd-$inputd_stamp
if [[ -x $inputd_cache/mudos-inputd ]] && bash "$prebuilt_sh" loads "$inputd_cache/mudos-inputd" >/dev/null 2>&1; then
    log "prebuilt mudos-inputd: reusing $inputd_cache"
else
    log "compiling the input engine"
    mkdir -p "$inputd_cache" "$cache_root/inputd-target"
    cargo build --quiet --release --locked --manifest-path "$src/inputd/Cargo.toml" \
        --target-dir "$cache_root/inputd-target"
    cp -a "$cache_root/inputd-target/release/mudos-inputd" "$inputd_cache/"
    printf '%s\n' "$inputd_stamp" > "$inputd_cache/mudos-inputd.stamp"
fi
cp -a "$inputd_cache/mudos-inputd" "$inputd_cache/mudos-inputd.stamp" "$out/"

if [[ -n $commit ]]; then
    printf '%s\n' "$commit" > "$out/commit"
fi

bash "$prebuilt_sh" check "$out/deps"
bash "$prebuilt_sh" programs "$out" >/dev/null
log "prebuilt bundle ready in $out"
