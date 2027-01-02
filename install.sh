#!/usr/bin/env bash
# Install (or update) Mudos on an Arch-based system. Idempotent.
#
#   sudo ./install.sh [--profile pc|bc250|handheld|desktop]
#   sudo ./install.sh --no-build      install a shell already built in shell/build
#   sudo ./install.sh --no-deps       skip package installation (report what is missing)
#   sudo ./install.sh --no-tools      do not download the store tools (legendary, gogdl)
#
# Creates the console user, installs the shell, daemon, recipes and system
# integration, and makes the console the boot target on tty1.
set -euo pipefail

CONSOLE_USER=${MUDOS_USER:-mudos}
SRC=$(cd "$(dirname "$0")" && pwd)
PREFIX=/usr
BUILD=1
DEPS_OK=1
TOOLS=1
PROFILE=""
FORWARD=()   # what install-desktop.sh takes too (P2-41)
while [[ $# -gt 0 ]]; do
    case $1 in
        --no-build) BUILD=0; shift ;;
        --no-deps) DEPS_OK=0; shift ;;
        --no-tools) TOOLS=0; FORWARD+=(--no-tools); shift ;;
        --profile) PROFILE=${2:?}; shift 2 ;;
        --profile=*) PROFILE=${1#--profile=}; shift ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

# Auto-detect hardware profile when not explicitly passed
PROFILE_GIVEN=0
[[ -n "$PROFILE" ]] && PROFILE_GIVEN=1
if [[ -z "$PROFILE" ]]; then
    board=$(cat /sys/class/dmi/id/board_name 2>/dev/null || true)
    prod=$(cat /sys/class/dmi/id/product_name 2>/dev/null || true)
    if [[ "$board" == *BC-250* || "$prod" == *BC-250* ]] || lspci -nn 2>/dev/null | grep -qi '1002:13fe'; then
        PROFILE="bc250"
    elif [[ "$board" == *Jupiter* || "$board" == *Galileo* || "$prod" == *Jupiter* || "$prod" == *Galileo* ]]; then
        PROFILE="handheld"
    else
        PROFILE="pc"
    fi
fi

# A PC with a graphical login: a console install replaces it (mudos-session on
# tty1, limine.conf, inputplumber off), so it is never the silent default
# (P2-43). Asked at a terminal; otherwise the profile must be named.
if [[ $PROFILE_GIVEN -eq 0 ]] && systemctl is-enabled --quiet display-manager.service 2>/dev/null; then
    dm=$(basename "$(readlink -f /etc/systemd/system/display-manager.service 2>/dev/null)" .service)
    echo "This PC starts a desktop login (${dm:-a display manager})." >&2
    echo "Installing the Mudos console ($PROFILE) makes it boot into Mudos instead." >&2
    echo "For the desktop app only: sudo ./install.sh --profile desktop (or ./desktop/install-desktop.sh --user)." >&2
    if [[ -t 0 ]]; then
        read -r -p "Make this PC a Mudos console ($PROFILE)? [y/N] " answer
        [[ $answer == [yY] || $answer == [yY][eE][sS] ]] || { echo "Nothing installed." >&2; exit 1; }
    else
        echo "Pass --profile $PROFILE to install the console anyway." >&2
        exit 1
    fi
fi

case "$PROFILE" in
    desktop)
        exec bash "$SRC/desktop/install-desktop.sh" "${FORWARD[@]}"
        ;;
    pc|bc250|handheld) ;;
    *) echo "unknown profile: $PROFILE (expected pc, bc250, handheld, or desktop)" >&2; exit 2 ;;
esac
[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }
log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
live_systemd() {
    # True only when running against a booted host's systemd, never inside a
    # chroot (arch-chroot bind-mounts /run, so /run/systemd/system exists and
    # systemctl is-active exits 0 while printing "Running in chroot").
    [[ -d /run/systemd/system && -z "${SYSTEMD_IN_CHROOT:-}" ]] || return 1
    if [[ -r /proc/1/root/. ]]; then
        [[ "$(stat -c %d:%i / 2>/dev/null)" == "$(stat -c %d:%i /proc/1/root/. 2>/dev/null)" ]] || return 1
    fi
    if command -v systemd-detect-virt >/dev/null 2>&1; then
        ! systemd-detect-virt -r --quiet 2>/dev/null || return 1
    fi
    return 0
}
log "installing Mudos console profile: $PROFILE"

# --- a power cut or a kill at any point ---------------------------------------
# The console must start, or put itself right at the next start. Until every
# new file is ready beside the old one (stage), nothing it starts from changes;
# then mudos-update-finish swaps them all, and does it again at the next start
# if it was cut off. The updater that runs this may be an older release's, which
# goes by .mudos-release alone, so that names the old release until the end.
STATE=$PREFIX/lib/mudos/.update
RECORD=$SRC/.mudos-release

# One install at a time. What this starts holds the lock with it: after a kill
# it is free once the last of them (a pacman) has ended.
install -d -m755 /run/mudos
exec 9>/run/mudos/install.lock
flock -n 9 || { echo "another update is still being installed" >&2; exit 1; }

put_record() { cat > "$RECORD.tmp"; mv -f "$RECORD.tmp" "$RECORD"; }
if [[ -f $RECORD && -x $PREFIX/lib/mudos/mudos-update ]]; then
    [[ -f $RECORD.new ]] || { cp "$RECORD" "$RECORD.tmp"; mv -f "$RECORD.tmp" "$RECORD.new"; }
    if [[ -f $SRC.prev/.mudos-release ]]; then put_record < "$SRC.prev/.mudos-release"; else put_record <<< '{}'; fi
    touch "$SRC/.mudos-installing"
    sync        # dev.5 and before name the new release first: until here they'd say "up to date"
fi

trap 'flock -u 9' EXIT        # not held on by something this left running
finish() { bash "$PREFIX/lib/mudos/mudos-update-finish" "$@"; }

stage() {     # install, but beside the old file: swapped in by mudos-update-finish
    local opts=() dir="" src dest
    while [[ $1 == -* ]]; do
        case $1 in
            -t) dir=$2; shift 2 ;;
            -o|-g) opts+=("$1" "$2"); shift 2 ;;
            *) opts+=("$1"); shift ;;
        esac
    done
    if [[ -n $dir ]]; then
        for src in "$@"; do
            dest=$dir/$(basename "$src")
            printf '%s\n' "$dest" >> "$STATE/files"
            install "${opts[@]}" "$src" "$dest.mudos-new"
        done
    else
        printf '%s\n' "$2" >> "$STATE/files"
        install "${opts[@]}" "$1" "$2.mudos-new"
    fi
}
stage_dir() { # stage for a whole folder: nothing of the old one stays
    printf '%s\n' "$2" >> "$STATE/files"
    rm -rf "$2.mudos-new"
    install -d "$(dirname "$2")"
    cp -r "$1" "$2.mudos-new"
}

install -d "$PREFIX/lib/mudos" "$STATE"
# An earlier update that was cut off. Files it could not put right are all
# replaced below; packages have to be whole first.
if ! bash "$SRC/system/lib/mudos-update-finish"; then
    grep -qs '^files' "$STATE/pending" || exit 1
    rm -f "$STATE/files"
fi
install -m755 "$SRC/system/lib/mudos-update-finish" "$STATE/finish"
sync "$STATE/finish"
mv -f "$STATE/finish" "$PREFIX/lib/mudos/mudos-update-finish"
finish_unit=/etc/systemd/system/mudos-update-finish.service
install -Dm644 "$SRC/system/systemd/system/mudos-update-finish.service" "$finish_unit.mudos-new"
sync "$finish_unit.mudos-new"
mv -f "$finish_unit.mudos-new" "$finish_unit"
install -d /etc/systemd/system/graphical.target.wants
ln -sfn "$finish_unit" /etc/systemd/system/graphical.target.wants/mudos-update-finish.service
sync

# What an interrupted update or roll-back left the kept folders in.
if [[ -f $RECORD ]]; then
    for keep in third_party shell/build; do
        for from in "$SRC.failed/$keep" "$SRC.prev/$keep" "$(dirname "$SRC")/.$(basename "$SRC")"-update-*/x/*/"$keep"; do
            [[ -d $from && ! -e $SRC/$keep ]] || continue
            install -d "$(dirname "$SRC/$keep")"
            mv "$from" "$SRC/$keep"
        done
    done
    rm -rf "$(dirname "$SRC")/.$(basename "$SRC")"-update-*/
fi

if [[ "$PROFILE" == bc250 ]] && grep -qx '\[mudos-bc250\]' /etc/pacman.conf; then
    bash "$SRC/builds/bc250/pkgs/configure-signed-repo.sh" /etc/pacman.conf /etc/pacman.d/gnupg
fi

# --- packages ---------------------------------------------------------------
# Runtime dependencies only. Installed together with a full upgrade so the
# system is never partially upgraded.
DEPS=(gamescope qt6-base qt6-declarative qt6-svg qt6-imageformats qt6-multimedia qt6-multimedia-ffmpeg ffmpeg qt6-webengine qt6-shadertools sdl3 qrencode
      python python-yaml python-websockets python-cryptography efibootmgr systemd-ukify flatpak umu-launcher inter-font xorg-xwayland xcb-util-keysyms
      gnome-keyring xdg-utils)
# Emulation: RetroArch and the cores the system recipes name (recipes/systems).
DEPS+=(retroarch libretro-mesen libretro-snes9x libretro-mupen64plus-next libretro-gambatte
       libretro-mgba libretro-melonds libretro-genesis-plus-gx libretro-beetle-psx-hw
       libretro-ppsspp libretro-flycast libretro-beetle-pce-fast libretro-dolphin
       libretro-kronos libretro-mame libretro-picodrive libretro-beetle-supergrafx)
# Prefer FBNeo for Arcade when available (e.g. CachyOS repo provides libretro-fbneo-git).
pacman -Si libretro-fbneo-git >/dev/null 2>&1 && DEPS+=(libretro-fbneo-git)
# GCC 16 split libatomic.so.1 (needed by libdiscord_partner_sdk.so / mudos-discord)
# into its own package; without it prebuilt check-bin fails and mudos-discord cannot run.
pacman -Si libatomic >/dev/null 2>&1 && DEPS+=(libatomic)
# Steam games that need Valve's client: Aurelia (AUR, built separately)
# starts the native Steam client hidden for them (multilib).
DEPS+=(steam xdotool xorg-xprop)   # Console keyboard actions and game focus checks
DEPS+=(xorg-server-xvfb gcc)   # PC ports: first-run setup off-screen; the file-dialog stand-in
DEPS+=(rclone)   # Ludusavi's cloud: save backups to the home server over SFTP
DEPS+=(lsfg-vk)   # frame generation fallback (Lossless Scaling) as a Vulkan layer; CachyOS repository
DEPS+=(mangohud lib32-mangohud)  # performance overlay (Guide › Performance overlay)
DEPS+=(gamemode lib32-gamemode)  # Feral GameMode: PC games before background tasks (32-bit games too)
DEPS+=(bluez bluez-utils)        # Bluetooth controller pairing and quick settings
DEPS+=(sunshine)  # streaming to other screens with Moonlight (System › Streaming)
DEPS+=(inputplumber)  # owns every controller: games get Mudos's virtual pads (builds/common/inputplumber)
DEPS+=(pacman-contrib fakeroot snapper)   # System › Updates: checkupdates; a snapshot before each update
# Android apps: Waydroid runtime (session starts on demand from mudosd).
pacman -Si waydroid >/dev/null 2>&1 && DEPS+=(waydroid)
BUILD_DEPS=(cmake ninja gcc pkgconf make patch sdl2-compat rust clang git)
if compgen -G "$SRC/shell/i18n/qml_*.ts" >/dev/null; then
    BUILD_DEPS+=(qt6-tools)
fi
missing=()
for pkg in "${DEPS[@]}" $([[ $BUILD == 1 ]] && echo "${BUILD_DEPS[@]}"); do
    pacman -Qq "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
done
if ((${#missing[@]})) && [[ $DEPS_OK == 0 ]]; then
    echo "warning: not installing missing packages: ${missing[*]}" >&2
elif ((${#missing[@]})); then
    log "installing ${missing[*]} (with a full system upgrade)"
    finish during packages "${missing[@]}" -- pacman -Syu --needed --noconfirm "${missing[@]}"
fi

# MAKO Renderer (frame generation + scaling, pinned v5.9.0); lsfg-vk stays as fallback.
MAKO_VERSION="5.9.0"
MAKO_PKG_URL="https://github.com/eugeniosegala/MAKO/releases/download/render-v${MAKO_VERSION}/mako-renderer-bin-${MAKO_VERSION}-1-x86_64.pkg.tar.zst"
MAKO_PKG_SHA256="69ca7532cfc08ffe181a0310ae324d7cbf292c92529749cc525f8284aa7f3d59"
if [[ $DEPS_OK == 1 && "$(pacman -Q mako-renderer-bin 2>/dev/null | awk '{print $2}')" != "${MAKO_VERSION}-1" ]]; then
    log "installing mako-renderer-bin ${MAKO_VERSION}"
    mako_tmp=$(mktemp -d)
    if curl --fail --silent --show-error --location --proto "=https" --proto-redir "=https" \
            --connect-timeout 30 --speed-limit 1000 --speed-time 60 \
            --output "$mako_tmp/mako-renderer-bin-${MAKO_VERSION}-1-x86_64.pkg.tar.zst" "$MAKO_PKG_URL" &&
       printf '%s  %s\n' "$MAKO_PKG_SHA256" "$mako_tmp/mako-renderer-bin-${MAKO_VERSION}-1-x86_64.pkg.tar.zst" | sha256sum -c --quiet -; then
        finish during packages mako-renderer-bin -- pacman -U --noconfirm "$mako_tmp/mako-renderer-bin-${MAKO_VERSION}-1-x86_64.pkg.tar.zst" || \
            echo "warning: could not install mako-renderer-bin ${MAKO_VERSION}; lsfg-vk remains available" >&2
    else
        echo "warning: could not download or verify mako-renderer-bin ${MAKO_VERSION}; lsfg-vk remains available" >&2
    fi
    rm -rf "$mako_tmp"
fi

# --- shell ------------------------------------------------------------------
# An image or signed release carries the shell and RetroArch compiled for it
# (build-iso.sh / build-prebuilt.sh): used when this is the source they were
# built from and they run with the console's libraries; otherwise an already
# installed binary whose source stamp + libraries still match is kept; else
# compiled here.
dir_hash() {
    local dir=$1 prune=${2:-}
    if [[ -n $prune ]]; then
        (cd "$dir" && find . -path "./$prune" -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')
    else
        (cd "$dir" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | awk '{print $1}')
    fi
}
shell_stamp=$(dir_hash "$SRC/shell" build)
sdk=$(bash "$SRC/shell/discord/find-sdk")
SHELL_KEPT=0
PREBUILT=0
release=$RECORD
[[ ! -f $RECORD.new ]] || release=$RECORD.new       # a second try of this install
if [[ $BUILD == 1 && -d $SRC/prebuilt && -f $release ]] &&
   cmp -s "$SRC/prebuilt/source" "$release"; then
    shell_bins=("$SRC/prebuilt/mudos-shell")
    if [[ -x $SRC/prebuilt/mudos-discord && ( -n $sdk || -f "$PREFIX/lib/mudos/libdiscord_partner_sdk.so" ) ]]; then
        shell_bins+=("$SRC/prebuilt/mudos-discord")
    fi
    shell_deps=$SRC/prebuilt/shell.deps
    [[ -s $shell_deps ]] || shell_deps=$SRC/prebuilt/deps
    if [[ -x $SRC/prebuilt/mudos-shell && -s $shell_deps ]] &&
       bash "$SRC/builds/common/prebuilt.sh" check-bin "$shell_deps" "${shell_bins[@]}"; then
        PREBUILT=1
        log "using the shell compiled for this image"
        install -Dm755 "$SRC/prebuilt/mudos-shell" "$SRC/shell/build/mudos-shell"
        if [[ -x $SRC/prebuilt/mudos-discord ]]; then
            install -Dm755 "$SRC/prebuilt/mudos-discord" "$SRC/shell/build/discord/mudos-discord"
        fi
    fi
    if [[ -x $SRC/prebuilt/retroarch-mudos ]] &&
       { [[ ! -s $SRC/prebuilt/retroarch.deps ]] || bash "$SRC/builds/common/prebuilt.sh" check-bin "$SRC/prebuilt/retroarch.deps" "$SRC/prebuilt/retroarch-mudos"; } &&
       bash "$SRC/builds/common/prebuilt.sh" loads "$SRC/prebuilt/retroarch-mudos"; then
        log "using the RetroArch compiled for this image"
        install -Dm755 "$SRC/prebuilt/retroarch-mudos" "$PREFIX/lib/mudos/bin/retroarch-mudos"
        install -Dm644 "$SRC/prebuilt/retroarch-mudos.build" "$PREFIX/lib/mudos/bin/retroarch-mudos.build"
    fi
fi
if [[ $BUILD == 1 && $PREBUILT == 0 ]]; then
    if [[ -x $PREFIX/bin/mudos-shell &&
          "$(cat "$PREFIX/lib/mudos/shell.stamp" 2>/dev/null)" == "$shell_stamp" &&
          -s $PREFIX/lib/mudos/shell.deps &&
          ( -z $sdk || -x $PREFIX/bin/mudos-discord ) ]] &&
       bash "$SRC/builds/common/prebuilt.sh" check-bin "$PREFIX/lib/mudos/shell.deps" \
            "$PREFIX/bin/mudos-shell" ${sdk:+"$PREFIX/bin/mudos-discord"}; then
        SHELL_KEPT=1
        log "shell unchanged: keeping installed mudos-shell"
    else
        log "building the shell"
        build_user=${SUDO_USER:-root}
        sudo -u "$build_user" cmake -S "$SRC/shell" -B "$SRC/shell/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
            ${sdk:+-DDISCORD_SDK_DIR="$sdk"} >/dev/null
        sudo -u "$build_user" ninja -C "$SRC/shell/build"
    fi
fi
[[ $SHELL_KEPT == 1 || -x $SRC/shell/build/mudos-shell ]] || { echo "shell not built" >&2; exit 1; }

# --- InputPlumber -------------------------------------------------------------
# Mudos's patched build (builds/common/inputplumber), for exactly the package
# installed: the installed copy when version + patches match, else the release/
# image copy when it matches, else compiled here. Without it (or after a
# package update) mudos-inputplumber starts the package's own.
inputplumber_have=$(pacman -Q inputplumber 2>/dev/null | cut -d' ' -f2 || true)
inputplumber_patches=$(cat "$SRC"/builds/common/inputplumber/patches/*.patch | sha256sum | awk '{print $1}')
if [[ -n $inputplumber_have && -x $PREFIX/lib/mudos/bin/inputplumber &&
      "$(cat "$PREFIX/lib/mudos/bin/inputplumber.version" 2>/dev/null)" == "$inputplumber_have" &&
      "$(cat "$PREFIX/lib/mudos/bin/inputplumber.patches" 2>/dev/null)" == "$inputplumber_patches" ]] &&
   bash "$SRC/builds/common/prebuilt.sh" loads "$PREFIX/lib/mudos/bin/inputplumber"; then
    log "InputPlumber $inputplumber_have unchanged: keeping installed build"
elif [[ -n $inputplumber_have && -x $SRC/prebuilt/inputplumber &&
        "$(cat "$SRC/prebuilt/inputplumber.version" 2>/dev/null)" == "$inputplumber_have" ]] &&
     { [[ ! -f $SRC/prebuilt/inputplumber.patches ]] || [[ "$(cat "$SRC/prebuilt/inputplumber.patches" 2>/dev/null)" == "$inputplumber_patches" ]]; } &&
     bash "$SRC/builds/common/prebuilt.sh" loads "$SRC/prebuilt/inputplumber"; then
    log "using the InputPlumber compiled for this image"
    stage -Dm755 "$SRC/prebuilt/inputplumber" "$PREFIX/lib/mudos/bin/inputplumber"
    stage -Dm644 "$SRC/prebuilt/inputplumber.version" "$PREFIX/lib/mudos/bin/inputplumber.version"
    printf '%s\n' "$inputplumber_patches" | stage -Dm644 /dev/stdin "$PREFIX/lib/mudos/bin/inputplumber.patches"
elif [[ -n $inputplumber_have && $BUILD == 1 ]]; then
    log "building InputPlumber $inputplumber_have with Mudos's patches"
    ip_user=${SUDO_USER:-root}
    ip_out=$(sudo -u "$ip_user" mktemp -d)
    if sudo -u "$ip_user" env MUDOS_INPUTPLUMBER_VERSION="$inputplumber_have" \
            bash "$SRC/builds/common/inputplumber/build.sh" "$ip_out"; then
        stage -Dm755 "$ip_out/inputplumber" "$PREFIX/lib/mudos/bin/inputplumber"
        stage -Dm644 "$ip_out/inputplumber.version" "$PREFIX/lib/mudos/bin/inputplumber.version"
        printf '%s\n' "$inputplumber_patches" | stage -Dm644 /dev/stdin "$PREFIX/lib/mudos/bin/inputplumber.patches"
    else
        log "patched InputPlumber unavailable: the package's own runs"
    fi
    rm -rf "$ip_out"
fi
stage -Dm755 "$SRC/builds/common/inputplumber/mudos-inputplumber" "$PREFIX/lib/mudos/bin/mudos-inputplumber"
stage -Dm644 "$SRC/system/systemd/system/inputplumber-mudos.conf" /etc/systemd/system/inputplumber.service.d/mudos.conf

# --- input engine -------------------------------------------------------------
# mudos-inputd (inputd/, docs/input-engine.md): installed copy when unchanged,
# else the release/image copy, else compiled.
inputd_stamp=$(dir_hash "$SRC/inputd" target)
if [[ -x $PREFIX/lib/mudos/bin/mudos-inputd &&
      "$(cat "$PREFIX/lib/mudos/bin/mudos-inputd.stamp" 2>/dev/null)" == "$inputd_stamp" ]] &&
   bash "$SRC/builds/common/prebuilt.sh" loads "$PREFIX/lib/mudos/bin/mudos-inputd"; then
    log "input engine unchanged: keeping installed mudos-inputd"
elif [[ $PREBUILT == 1 && -x $SRC/prebuilt/mudos-inputd ]] &&
     bash "$SRC/builds/common/prebuilt.sh" loads "$SRC/prebuilt/mudos-inputd"; then
    stage -Dm755 "$SRC/prebuilt/mudos-inputd" "$PREFIX/lib/mudos/bin/mudos-inputd"
    printf '%s\n' "$inputd_stamp" | stage -Dm644 /dev/stdin "$PREFIX/lib/mudos/bin/mudos-inputd.stamp"
elif [[ $BUILD == 1 ]]; then
    log "building the input engine"
    inputd_user=${SUDO_USER:-root}
    inputd_out=$(sudo -u "$inputd_user" mktemp -d)
    if sudo -u "$inputd_user" cargo build --quiet --release --locked \
            --manifest-path "$SRC/inputd/Cargo.toml" --target-dir "$inputd_out"; then
        stage -Dm755 "$inputd_out/release/mudos-inputd" "$PREFIX/lib/mudos/bin/mudos-inputd"
        printf '%s\n' "$inputd_stamp" | stage -Dm644 /dev/stdin "$PREFIX/lib/mudos/bin/mudos-inputd.stamp"
    else
        log "input engine unavailable: the shell reads the controllers itself"
    fi
    rm -rf "$inputd_out"
fi
stage -Dm644 "$SRC/system/sysusers.d/mudos-input.conf" "$PREFIX/lib/sysusers.d/mudos-input.conf"
stage -Dm644 "$SRC/docs/input-engine.md" "$PREFIX/share/doc/mudos/input-engine.md"
if [[ $SHELL_KEPT == 0 ]]; then
    stage -Dm755 "$SRC/shell/build/mudos-shell" "$PREFIX/bin/mudos-shell"
    shell_bins=("$SRC/shell/build/mudos-shell")
    if [[ -x $SRC/shell/build/discord/mudos-discord && -n $sdk ]]; then
        shell_bins+=("$SRC/shell/build/discord/mudos-discord")
    fi
    if bash "$SRC/builds/common/prebuilt.sh" record "${shell_bins[@]}" | stage -Dm644 /dev/stdin "$PREFIX/lib/mudos/shell.deps"; then
        printf '%s\n' "$shell_stamp" | stage -Dm644 /dev/stdin "$PREFIX/lib/mudos/shell.stamp"
    fi
fi
if [[ $BUILD == 1 ]] &&
   ! bash "$SRC/builds/common/retroarch/build.sh" "$PREFIX/lib/mudos/bin/retroarch-mudos"; then
    log "RetroArch live settings build unavailable. The system build is available for games."
fi
# Discord in Friends: the helper and Discord's SDK library beside it, so a
# player never installs anything (see shell/discord/CMakeLists.txt). Built
# only where the SDK was found; without it Discord is simply not offered.
if [[ $SHELL_KEPT == 0 && -x $SRC/shell/build/discord/mudos-discord && -n $sdk ]]; then
    stage -Dm755 "$SRC/shell/build/discord/mudos-discord" "$PREFIX/bin/mudos-discord"
    stage -Dm755 "$sdk/lib/libdiscord_partner_sdk.so" "$PREFIX/lib/mudos/libdiscord_partner_sdk.so"
elif [[ $SHELL_KEPT == 1 && -n $sdk && -f $sdk/lib/libdiscord_partner_sdk.so && ! -f $PREFIX/lib/mudos/libdiscord_partner_sdk.so ]]; then
    stage -Dm755 "$sdk/lib/libdiscord_partner_sdk.so" "$PREFIX/lib/mudos/libdiscord_partner_sdk.so"
fi

# --- store tools --------------------------------------------------------------
# Pinned upstream releases, verified against the SHA-256 GitHub publishes for
# each asset. Re-downloaded only when the pin changes.
TOOLS_DIR=$PREFIX/lib/mudos/bin
# A download cut in the middle is tried again, and one that stands still for
# a minute ends (it waited for ever), so that it can be.
fetch() { curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$@"; }
fetch_tool() {  # name url sha256
    local name=$1 url=$2 sum=$3 dest=$TOOLS_DIR/$1
    if [[ -x $dest ]] && echo "$sum  $dest" | sha256sum -c --status; then return; fi
    log "fetching $name"
    local tmp; tmp=$(mktemp)
    fetch "$tmp" "$url"
    if ! echo "$sum  $tmp" | sha256sum -c --status; then
        rm -f "$tmp"; echo "error: $name checksum mismatch; not installed" >&2; return 1
    fi
    install -Dm755 "$tmp" "$dest.new"; sync "$dest.new"; mv -f "$dest.new" "$dest"; rm -f "$tmp"
}
if [[ $TOOLS == 1 ]]; then
# Aurelia: lightweight CLI/daemon Steam runtime for console mode (no Big Picture).
# Don't overwrite a pacman-owned /usr/bin/aurelia package.
# Mudos's build (builds/common/aurelia: the Steam Community's controller
# layouts) when the image carries it or it can be compiled here, else the
# upstream release (everything but those layouts).
if ! pacman -Qo "$PREFIX/bin/aurelia" >/dev/null 2>&1; then
    aurelia_stamp=$(bash "$SRC/builds/common/aurelia/stamp")
    if [[ $(cat "$TOOLS_DIR/aurelia.version" 2>/dev/null) == "$aurelia_stamp" && -x $TOOLS_DIR/aurelia ]]; then
        :   # already Mudos's build of this release
    elif [[ $PREBUILT == 1 && $(cat "$SRC/prebuilt/aurelia.version" 2>/dev/null) == "$aurelia_stamp" ]] &&
         bash "$SRC/builds/common/prebuilt.sh" loads "$SRC/prebuilt/aurelia"; then
        stage -Dm755 "$SRC/prebuilt/aurelia" "$TOOLS_DIR/aurelia"
        stage -Dm644 "$SRC/prebuilt/aurelia.version" "$TOOLS_DIR/aurelia.version"
    elif [[ $BUILD == 1 ]] && command -v cargo >/dev/null &&
         aurelia_out=$(sudo -u "${SUDO_USER:-root}" mktemp -d) &&
         log "building Aurelia with Mudos's patches" &&
         sudo -u "${SUDO_USER:-root}" bash "$SRC/builds/common/aurelia/build.sh" "$aurelia_out"; then
        stage -Dm755 "$aurelia_out/aurelia" "$TOOLS_DIR/aurelia"
        stage -Dm644 "$aurelia_out/aurelia.version" "$TOOLS_DIR/aurelia.version"
        rm -rf "$aurelia_out"
    else
        rm -f "$TOOLS_DIR/aurelia.version"
        fetch_tool aurelia \
            https://github.com/Drackrath/Aurelia/releases/download/v0.5.8/aurelia_linux_x86_64 \
            86fd987f57b95bd9ad3ca3edd4235074e29995483e8597de3e48a5ab6ab53ba9
    fi
    ln -sf "$TOOLS_DIR/aurelia" "$PREFIX/bin/aurelia"
fi
fetch_tool legendary \
    https://github.com/derrod/legendary/releases/download/0.21.1/legendary_linux_x64 \
    dbed33bbe96031e65858233e4badf0a1d401bb6cb0cc995d1237cf3a0c826a45
fetch_tool gogdl \
    https://github.com/Heroic-Games-Launcher/heroic-gogdl/releases/download/v1.4.1/gogdl_linux_x86_64 \
    685d550ee0ccc509e368da375822a44226206ffe39c5ed1bb8967014aab3dd2c
# Comet: GOG Galaxy's communication service for games' achievements and
# stats (see mudos-with-comet), and its stand-in Windows service.
fetch_tool comet \
    https://github.com/imLinguin/comet/releases/download/v0.4.1/comet-x86_64-unknown-linux-gnu \
    868dd0b510f2c1c63a524b8e0466dd92bb2aecdb697217a690bf9effd04d3a5a
# Optima: ownership-backed Ubisoft Connect CLI (Demux catalogue & CDN downloads).
fetch_tool optima-cli \
    https://github.com/Starkka15/Optima/releases/download/v0.4.0/optima-cli-linux-x86_64 \
    76b9ccbd15d47a7e4337723c86e9c04fa5e389d9ae51b94d9ac843e9c08aa952
# Maxima: headless EA app / EA Play CLI (OAuth, CDN downloads, LSX game launch).
# Keep an already-installed patched binary matching the stamp; otherwise prefer
# prebuilt, then local build, then pinned upstream v0.14.4 release.
maxima_stamp=$(bash "$SRC/builds/common/maxima/stamp")
if [[ $(cat "$TOOLS_DIR/maxima-cli.version" 2>/dev/null) == "$maxima_stamp" && -x $TOOLS_DIR/maxima-cli ]]; then
    :
elif [[ $PREBUILT == 1 && -x $SRC/prebuilt/maxima-cli &&
      "$(cat "$SRC/prebuilt/maxima-cli.version" 2>/dev/null)" == "$maxima_stamp" ]] &&
   bash "$SRC/builds/common/prebuilt.sh" loads "$SRC/prebuilt/maxima-cli"; then
    log "using the Maxima compiled for this image"
    stage -Dm755 "$SRC/prebuilt/maxima-cli" "$TOOLS_DIR/maxima-cli"
    stage -Dm644 "$SRC/prebuilt/maxima-cli.version" "$TOOLS_DIR/maxima-cli.version"
elif [[ $BUILD == 1 ]] && command -v cargo >/dev/null &&
     maxima_out=$(sudo -u "${SUDO_USER:-root}" mktemp -d) &&
     log "building Maxima $maxima_stamp with Mudos's patches" &&
     sudo -u "${SUDO_USER:-root}" bash "$SRC/builds/common/maxima/build.sh" "$maxima_out"; then
    stage -Dm755 "$maxima_out/maxima-cli" "$TOOLS_DIR/maxima-cli"
    stage -Dm644 "$maxima_out/maxima-cli.version" "$TOOLS_DIR/maxima-cli.version"
    rm -rf "$maxima_out"
else
    rm -f "$TOOLS_DIR/maxima-cli.version"
    fetch_tool maxima-cli \
        https://github.com/Starkka15/Maxima/releases/download/v0.14.4/maxima-cli-linux-x86_64 \
        46a467cd0ad4d01eb401ec7c6e6ef159865f396c9e631b1388233ed8090e2aaf
fi
stage -Dm755 "$SRC/system/lib/mudos-maxima-bootstrap" "$TOOLS_DIR/maxima-bootstrap"
stage -Dm755 "$SRC/system/lib/mudos-maxima-umu-run" "$TOOLS_DIR/maxima-umu-run"
# Ludusavi: where PC games keep their saves (PCGamingWiki's manifest), for
# backups to the player's home server of saves no store's cloud keeps.
LUDUSAVI=$TOOLS_DIR/ludusavi
if ! { [[ -x $LUDUSAVI ]] && "$LUDUSAVI" --version 2>/dev/null | grep -q "0.31.0"; }; then
    log "fetching ludusavi"
    tmp=$(mktemp -d)
    fetch "$tmp/l.tgz" https://github.com/mtkennerly/ludusavi/releases/download/v0.31.0/ludusavi-v0.31.0-linux.tar.gz
    if echo "7322ff45d41eae7ae064a80d8c9ecccc5b8fb6fc090a603a66369cd4b054068d  $tmp/l.tgz" | sha256sum -c --status; then
        tar -xzf "$tmp/l.tgz" -C "$tmp" ludusavi && install -Dm755 "$tmp/ludusavi" "$LUDUSAVI.new"
        sync "$LUDUSAVI.new"; mv -f "$LUDUSAVI.new" "$LUDUSAVI"
    else
        echo "error: ludusavi checksum mismatch; not installed" >&2
    fi
    rm -rf "$tmp"
fi
GALAXY=$PREFIX/lib/mudos/comet/GalaxyCommunication.exe
GALAXY_VERSION=v0.4.1
GALAXY_SHA256=e89e837fb33d11e4757fe4ff46255ea35d95e1ed32750ef804a28bee8ef7de53
GALAXY_PIN="$GALAXY_VERSION $GALAXY_SHA256"
GALAXY_STAMP="$GALAXY.pin"
# The published checksum is of the archive, so record its pin after extraction.
# Existing installs without a stamp are refreshed once.
if [[ ! -f $GALAXY || ! -f $GALAXY_STAMP || $(<"$GALAXY_STAMP") != "$GALAXY_PIN" ]]; then
    (
        log "fetching comet's Galaxy service ($GALAXY_VERSION)"
        tmp=$(mktemp -d)
        trap 'rm -rf -- "$tmp"' EXIT
        fetch "$tmp/d.zip" "https://github.com/imLinguin/comet/releases/download/$GALAXY_VERSION/dummy-service.zip"
        if ! echo "$GALAXY_SHA256  $tmp/d.zip" | sha256sum -c --status; then
            echo "error: comet's Galaxy service checksum mismatch; not installed" >&2
            exit 1
        fi
        bsdtar -xf "$tmp/d.zip" -C "$tmp" GalaxyCommunication.exe
        rm -f -- "$GALAXY_STAMP"
        install -Dm644 "$tmp/GalaxyCommunication.exe" "$GALAXY.new"
        sync "$GALAXY.new"; mv -f "$GALAXY.new" "$GALAXY"
        printf '%s\n' "$GALAXY_PIN" > "$GALAXY_STAMP"
    )
fi
# Xodus (Nexus backend): Xbox PC / Game Pass GDK/MSIXVC downloader + service.
XODUS_CLI=$TOOLS_DIR/xodus-cli
XODUS_SVC=$TOOLS_DIR/xodus-service
XODUS_VERSION=0.2.16
XODUS_SHA512=6010c0ffbc3b56768119981a39485af9aa6932e0837e0140f4ce754467f6eecaa09907efeaa8142be1d405108319b14cb8d4d80f67b2b43ee0126feda9a21473
XODUS_PIN="$XODUS_VERSION $XODUS_SHA512"
XODUS_STAMP="$TOOLS_DIR/.xodus-nexus-backend.pin"
if [[ ! -x $XODUS_CLI || ! -x $XODUS_SVC || ! -f $XODUS_STAMP || $(<"$XODUS_STAMP") != "$XODUS_PIN" ]]; then
    (
        log "fetching xodus-cli & xodus-service (nexus-backend $XODUS_VERSION)"
        tmp=$(mktemp -d)
        trap 'rm -rf -- "$tmp"' EXIT
        archive="xodus-nexus-backend-$XODUS_VERSION-linux-x86_64"
        fetch "$tmp/x.txz" "https://github.com/domsvoboda/nexus-backend/releases/download/backend-v$XODUS_VERSION/$archive.tar.xz"
        if ! echo "$XODUS_SHA512  $tmp/x.txz" | sha512sum -c --status; then
            echo "error: xodus nexus-backend checksum mismatch; not installed" >&2
            exit 1
        fi
        tar -xf "$tmp/x.txz" -C "$tmp"
        [[ -f "$tmp/$archive/xodus-cli" && -f "$tmp/$archive/xodus-service" ]]
        rm -f -- "$XODUS_STAMP"
        install -Dm755 "$tmp/$archive/xodus-cli" "$XODUS_CLI.new"
        install -Dm755 "$tmp/$archive/xodus-service" "$XODUS_SVC.new"
        sync "$XODUS_CLI.new" "$XODUS_SVC.new"
        mv -f "$XODUS_CLI.new" "$XODUS_CLI"
        mv -f "$XODUS_SVC.new" "$XODUS_SVC"
        printf '%s\n' "$XODUS_PIN" > "$XODUS_STAMP"
    )
fi
fi

# --- daemon, recipes, session ------------------------------------------------
log "installing the console service"
install -d "$PREFIX/lib/mudos/daemon"
stage_dir "$SRC/daemon/mudosd" "$PREFIX/lib/mudos/daemon/mudosd"
find "$PREFIX/lib/mudos/daemon/mudosd.mudos-new" -name __pycache__ -prune -exec rm -rf {} +
stage -Dm755 "$SRC/daemon/mudosctl" "$PREFIX/bin/mudosctl"
# Recipes: systems, ports, port-setup, flatpak, kyty and community-clients
# (ReSkate, Northstar: community_clients.py), all read by mudosd.
stage_dir "$SRC/recipes" "$PREFIX/share/mudos/recipes"
stage -Dm755 "$SRC/system/lib/mudos-session" "$PREFIX/lib/mudos/mudos-session"
stage -Dm755 "$SRC/system/lib/mudos-open-url" "$PREFIX/lib/mudos/mudos-open-url"
stage -Dm755 "$SRC/system/lib/mudos-game-wrapper" "$PREFIX/lib/mudos/mudos-game-wrapper"
stage -Dm755 "$SRC/system/lib/mudos-with-comet" "$PREFIX/lib/mudos/mudos-with-comet"
stage -Dm755 "$SRC/system/lib/mudos-virtual-display" "$PREFIX/lib/mudos/mudos-virtual-display"
stage -Dm755 "$SRC/system/lib/mudos-helper" "$PREFIX/lib/mudos/mudos-helper"
stage -Dm755 "$SRC/system/lib/mudos-firewall" "$PREFIX/lib/mudos/mudos-firewall"
stage -D -o root -g root -m755 "$SRC/system/lib/mudos-polkit-caller" "$PREFIX/lib/mudos/mudos-polkit-caller"
stage -Dm755 "$SRC/system/lib/mudos-update" "$PREFIX/lib/mudos/mudos-update"
# The release key the updater trusts (P1-3): only releases it signed install.
if [[ -f $SRC/system/release-signers ]]; then
    stage -Dm644 "$SRC/system/release-signers" "$PREFIX/lib/mudos/release-signers"
fi
stage -Dm755 "$SRC/system/lib/mudos-reset" "$PREFIX/lib/mudos/mudos-reset"
stage -Dm755 "$SRC/system/lib/mudos-recovery" "$PREFIX/lib/mudos/mudos-recovery"
stage -Dm755 "$SRC/system/lib/mudos-recovery-session" "$PREFIX/lib/mudos/mudos-recovery-session"
stage -Dm755 "$SRC/system/lib/mudos-recovery-fallback" "$PREFIX/lib/mudos/mudos-recovery-fallback"
stage -Dm644 "$SRC/builds/common/mudos_recovery_media.py" "$PREFIX/lib/mudos/mudos_recovery_media.py"
# What answers a PC port's own file dialogs (see system/pick/mudos-pick.c).
stage -Dm755 -t "$PREFIX/lib/mudos/pick/bin" "$SRC/system/pick/zenity" "$SRC/system/pick/kdialog"
pick=$(mktemp)
gcc -shared -fPIC -O2 -o "$pick" "$SRC/system/pick/mudos-pick.c" -ldl
stage -Dm755 "$pick" "$PREFIX/lib/mudos/pick/libmudos-pick.so"; rm -f "$pick"
stage -Dm644 -t /etc/pacman.d/hooks "$SRC"/system/pacman/hooks/*.hook
# Web fonts for sign-in pages (Segoe UI and friends drawn in Inter).
stage -Dm644 -t /etc/fonts/conf.d "$SRC"/system/fontconfig/*.conf
install -d -m755 /var/lib/mudos
if [[ -f "$SRC/docs/architecture.md" ]]; then
    install -Dm644 "$SRC/docs/architecture.md" "$PREFIX/share/doc/mudos/architecture.md"
fi

log "installing system integration"
stage -Dm644 -t /etc/systemd/system "$SRC"/system/systemd/system/*.service
stage -Dm644 -t "$PREFIX/lib/systemd/user" "$SRC"/system/systemd/user/*.service
# First-boot MUDOS-SEED applier and active hardware profile config
stage -Dm755 "$SRC/builds/common/mudos-seed-apply" "$PREFIX/lib/mudos/mudos-seed-apply"
stage -Dm644 "$SRC/builds/common/mudos-seed-apply.service" /etc/systemd/system/mudos-seed-apply.service
install -d -m755 /etc/mudos
printf 'MUDOS_PROFILE=%s\n' "$PROFILE" | stage -Dm644 /dev/stdin /etc/mudos/profile
# A time zone, UTC unless one is set: installs before the installer set one
# have no /etc/localtime, and FEZ's Mono (TimeZoneNotFoundException) and
# others then fail to start. Never replaces a zone the player chose.
if [ ! -e /etc/localtime ]; then
    ln -sfn ../usr/share/zoneinfo/UTC /etc/localtime
fi
# System › Updates follows a release channel: main (full releases) unless the
# source came from a dev build, which starts on dev. The player changes it.
if [[ ! -f /etc/mudos/update.conf ]]; then
    chan=main
    if [[ -f $SRC/.mudos-release ]] && grep -q '"channel": *"dev"' "$SRC/.mudos-release"; then chan=dev; fi
    printf '# System › Updates: main = full releases, dev = pre-releases too\nCHANNEL=%s\n' "$chan" | stage -Dm644 /dev/stdin /etc/mudos/update.conf
fi
# Snapshots to go back to (System › Updates takes one first; the recovery menu
# starts them through Limine's entries): Snapper on a btrfs root, last 5 kept.
if command -v snapper >/dev/null && [[ $(findmnt -n -o FSTYPE /) == btrfs ]]; then
    [[ -f /etc/snapper/configs/root ]] || snapper --no-dbus -c root create-config / || true
    if [[ -f /etc/snapper/configs/root ]]; then
        sed -i -E 's/^NUMBER_LIMIT=.*/NUMBER_LIMIT="5"/; s/^TIMELINE_CREATE=.*/TIMELINE_CREATE="no"/' /etc/snapper/configs/root
    fi
    systemctl enable limine-snapper-sync.service >/dev/null 2>&1 || true
    systemctl enable snapper-cleanup.timer >/dev/null 2>&1 || true
fi
# Keep pacman's cache bounded (last 2 versions kept for mudos-update rollback).
if command -v paccache >/dev/null; then
    stage -Dm644 "$SRC/system/systemd/system/paccache-mudos.conf" /etc/systemd/system/paccache.service.d/mudos.conf
    systemctl enable paccache.timer >/dev/null 2>&1 || true
fi
stage -Dm644 "$SRC/system/pam.d/mudos-session" /etc/pam.d/mudos-session
stage -Dm644 "$SRC/system/profile.d/mudos-hint.sh" /etc/profile.d/mudos-hint.sh
stage -Dm644 -t /etc/polkit-1/rules.d "$SRC"/system/polkit-1/rules.d/*.rules
stage -Dm644 -t /etc/udev/rules.d "$SRC"/system/udev/rules.d/*.rules
stage -Dm644 -t /etc/modprobe.d "$SRC"/system/modprobe.d/*.conf
# Kernel security defaults (2d: restrict ptrace between same-user processes).
[[ -f $SRC/system/sysctl.d/90-mudos-security.conf ]] && \
    stage -Dm644 "$SRC/system/sysctl.d/90-mudos-security.conf" /etc/sysctl.d/90-mudos-security.conf
# lsfg-vk's own manifest names its library without a path, which the Steam
# Linux Runtime cannot resolve; this one (same layer name, found first) can.
stage -Dm644 -t /etc/vulkan/implicit_layer.d "$SRC"/system/vulkan/implicit_layer.d/*.json

log "putting the new files in place"
rm -f "$SRC/.mudos-files-committed" "$SRC/.mudos-files-swapping"
finish seal
touch "$SRC/.mudos-files-swapping"
sync "$SRC/.mudos-files-swapping"
finish
touch "$SRC/.mudos-files-committed"
sync "$SRC/.mudos-files-committed"
rm -f "$SRC/.mudos-files-swapping"
# Gone: raw HID for every app (the input engine owns the pads now).
rm -f /etc/udev/rules.d/70-mudos-controllers.rules

# --- console user ------------------------------------------------------------
if ! id "$CONSOLE_USER" >/dev/null 2>&1; then
    log "creating console user $CONSOLE_USER"
    # A regular (not system) account: it gets a full seat session. No password:
    # it is only ever started by mudos-session.service, or reached over SSH
    # with a key the player added (System › Remote access, off by default).
    useradd --create-home --user-group --shell /bin/bash --comment "Mudos console" "$CONSOLE_USER"
fi
# Remote access needs a shell to land in (no password, so no console login),
# and its logs: the systemd-journal group reads system logs, nothing more.
[[ "$(getent passwd "$CONSOLE_USER" | cut -d: -f7)" == /usr/bin/nologin ]] && usermod --shell /bin/bash "$CONSOLE_USER"
usermod -aG systemd-journal "$CONSOLE_USER"
# GameMode may set the processor's speed while a game runs (its polkit rule).
getent group gamemode >/dev/null && usermod -aG gamemode "$CONSOLE_USER"
home=$(getent passwd "$CONSOLE_USER" | cut -d: -f6)
runuser -u "$CONSOLE_USER" -- flatpak remote-add --user --if-not-exists flathub \
    https://dl.flathub.org/repo/flathub.flatpakrepo || log "Flathub could not be added; the next update tries again"

# --- administrator account ---------------------------------------------------
# Separate from the unprivileged console user ($CONSOLE_USER): locked by
# default until the owner sets a password (System › Remote access / Companion).
# $CONSOLE_USER is never in wheel and never gets passwordless sudo.
if ! id admin >/dev/null 2>&1; then
    log "creating administrator account admin"
    useradd --create-home --user-group --groups "wheel,$CONSOLE_USER,systemd-journal" \
        --shell /bin/bash --comment "Mudos administrator" admin
    passwd -l admin >/dev/null
else
    usermod -aG "wheel,$CONSOLE_USER,systemd-journal" admin
    [[ "$(getent passwd admin | cut -d: -f7)" == /usr/bin/nologin ]] && usermod --shell /bin/bash admin
fi
admin_home=$(getent passwd admin | cut -d: -f6)
[[ -d "$admin_home" ]] && chmod 0700 "$admin_home"
install -d -m 0750 /etc/sudoers.d
sudoers_tmp=$(mktemp /etc/sudoers.d/.10-mudos-admin.XXXXXX)
printf '%%wheel ALL=(ALL:ALL) ALL\n' > "$sudoers_tmp"
chmod 0440 "$sudoers_tmp"
chown root:root "$sudoers_tmp"
if command -v visudo >/dev/null 2>&1 && ! visudo -cf "$sudoers_tmp" >/dev/null 2>&1; then
    rm -f "$sudoers_tmp"
    log "warning: failed to validate /etc/sudoers.d/10-mudos-admin"
else
    mv -f "$sudoers_tmp" /etc/sudoers.d/10-mudos-admin
fi
"$PREFIX/lib/mudos/mudos-helper" admin-refresh-state >/dev/null 2>&1 || true
# Refresh the managed SSH policy for live consoles that already have Remote
# access on (never inside a chroot, where systemctl is-active exits 0).
if live_systemd && systemctl is-active --quiet sshd.service; then
    "$PREFIX/lib/mudos/mudos-helper" remote-on
fi

# --- boot into the console -----------------------------------------------------
# No visible boot loader: Limine starts its default entry quietly with a 1s
# interruptible timeout (a zero timeout bypasses keyboard polling completely,
# whereas timeout: 1 with quiet: yes stays silent unless a key is pressed).
# The primary way to other kernels and snapshots is the console's own recovery
# menu, with the controller (it sets Limine's one-shot entry), which can also
# ask for Limine's menu once. A default_entry that names nothing (e.g.
# "+CachyOS/...": the "+" only marks an expanded menu folder) silently
# disables autoboot. Kernel entries themselves are left to Limine's tools.
for conf in /boot/limine.conf /boot/limine/limine.conf /boot/EFI/limine/limine.conf; do
    [[ -f "$conf" ]] || continue
    log "making $conf start its default entry quietly (1s interruptible timeout)"
    cp -n "$conf" "$conf.pre-mudos-boot" 2>/dev/null || true
    # Written whole beside it, and only when it changes: without this file the
    # console does not start, and the boot partition is FAT.
    sed -E 's|^(default_entry:[[:space:]]*)\+|\1|; s|^timeout:.*$|timeout: 1|; s|^quiet:.*$|quiet: yes|' "$conf" > "$conf.new"
    grep -q '^timeout:' "$conf.new" || sed -i '1i timeout: 1' "$conf.new"
    grep -q '^quiet:' "$conf.new" || sed -i '/^timeout:/a quiet: yes' "$conf.new"
    if cmp -s "$conf.new" "$conf"; then rm -f "$conf.new"; else sync; mv -f "$conf.new" "$conf"; sync; fi
done

# The boot splash (Plymouth, in the initramfs): the same frame the shell's
# BootSplash starts with. The initramfs is rebuilt only when it changed.
theme=/usr/share/plymouth/themes/mudos
if [[ -e $theme/.rebuild ]] || ! cmp -s "$SRC/shell/assets/boot-logo.png" "$theme/logo.png" \
   || ! cmp -s "$SRC/system/plymouth/mudos/mudos.script" "$theme/mudos.script" \
   || ! cmp -s "$SRC/system/plymouth/mudos/mudos.plymouth" "$theme/mudos.plymouth"; then
    log "installing the boot splash"
    install -d "$theme"
    touch "$theme/.rebuild"      # until the initramfs has it: a cut here starts over
    install -Dm644 -t "$theme" "$SRC"/system/plymouth/mudos/mudos.plymouth "$SRC"/system/plymouth/mudos/mudos.script
    install -Dm644 "$SRC/shell/assets/boot-logo.png" "$theme/logo.png"
    rm -f "$theme/mudos-wordmark.png"
    plymouth-set-default-theme mudos
    # With Limine's hook the images live on the ESP, named with their hashes in
    # limine.conf: only its own tool may rebuild them.
    if command -v limine-mkinitcpio >/dev/null; then limine-mkinitcpio >/dev/null
    else mkinitcpio -P >/dev/null; fi
    sync
    rm -f "$theme/.rebuild"
fi
# With config enrollment on, Limine refuses an edited config until re-enrolled.
if grep -qs '^ENABLE_ENROLL_LIMINE_CONFIG=yes' /etc/default/limine && command -v limine-enroll-config >/dev/null; then
    limine-enroll-config
fi

log "enabling the console session"
if live_systemd; then
    systemctl daemon-reload
    udevadm control --reload || true
    udevadm trigger --subsystem-match=hidraw --action=change || true
fi
# Apply kernel security defaults once staged files have been committed.
if live_systemd && [[ -f /etc/sysctl.d/90-mudos-security.conf ]]; then
    sysctl -q -p /etc/sysctl.d/90-mudos-security.conf 2>/dev/null || true
fi
# InputPlumber owns every controller on every console build, so nothing but
# Mudos reads a pad directly (an app reading it natively while the on-screen
# keyboard is open gets the same presses). Started through mudos-inputplumber.
# Check for active games BEFORE restarting either InputPlumber or mudos-inputd;
# if the user manager query fails while a session socket exists, defer restarts.
input_game_running=0
if live_systemd; then
    console_uid=$(id -u "$CONSOLE_USER" 2>/dev/null || true)
    if [[ -n $console_uid && -S "/run/user/$console_uid/systemd/private" ]]; then
        if units_out=$(sudo -u "$CONSOLE_USER" env XDG_RUNTIME_DIR="/run/user/$console_uid" \
                systemctl --user list-units --no-legend --state=active 'mudos-game-*.scope' 2>/dev/null); then
            [[ -n $units_out ]] && input_game_running=1
        else
            input_game_running=1
        fi
    fi
fi
if systemctl list-unit-files inputplumber.service >/dev/null 2>&1; then
    systemctl enable inputplumber.service >/dev/null 2>&1 || true
    if live_systemd; then
        if ! systemctl is-active --quiet inputplumber.service; then
            systemctl start inputplumber.service 2>/dev/null || true
        elif [[ $input_game_running -eq 0 ]]; then
            systemctl restart inputplumber.service 2>/dev/null || true
        fi
    fi
fi
# The input engine takes the pads from InputPlumber. Restart it after an
# InputPlumber restart so it immediately re-claims controllers — unless a game
# is running (or could not be checked), in which case leave it for next boot.
if [[ -x $PREFIX/lib/mudos/bin/mudos-inputd ]]; then
    systemctl enable mudos-inputd.service >/dev/null 2>&1 || true
    if live_systemd; then
        udevadm control --reload 2>/dev/null && udevadm trigger -s hidraw -s misc 2>/dev/null || true
    fi
    if live_systemd; then
        if ! systemctl is-active --quiet mudos-inputd.service; then
            systemctl start mudos-inputd.service 2>/dev/null || true
        elif [[ $input_game_running -eq 0 ]]; then
            systemctl restart mudos-inputd.service 2>/dev/null || true
        fi
    fi
else
    systemctl disable mudos-inputd.service >/dev/null 2>&1 || true
fi
# Profile-specific hardware setup (PC NVIDIA/Mesa, BC-250 tuning stack, Steam Deck Jupiter/InputPlumber)
PROFILE_SCRIPT="$SRC/builds/$PROFILE/setup-$PROFILE.sh"
if [[ -f "$PROFILE_SCRIPT" ]]; then
    log "applying $PROFILE hardware profile ($PROFILE_SCRIPT)"
    finish during packages -- bash "$PROFILE_SCRIPT"     # it may install some of its own
fi
# The companion page (files from a phone) listens on 8090: reachable from the
# home network only, never the internet.
COMPANION_PORT=8090
# Streaming (Sunshine, for Moonlight): the same, home network only. Its web
# page stays on localhost; only the console uses it.
STREAM_TCP=47984,47989,48010
STREAM_UDP=47998:48000,48002,48010
if command -v ufw >/dev/null; then
    # P1-1: switched on here (it used to be installed and left off, so
    # "home network only" held nowhere). Rules and the allow list:
    # system/lib/mudos-firewall.
    "$PREFIX/lib/mudos/mudos-firewall" apply || log "firewall: could not apply the rules"
elif command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
    firewall-cmd --permanent --zone=home --add-port="$COMPANION_PORT/tcp" >/dev/null
    for port in 47984 47989 48010; do firewall-cmd --permanent --zone=home --add-port="$port/tcp" >/dev/null; done
    for port in 47998-48000 48002 48010; do firewall-cmd --permanent --zone=home --add-port="$port/udp" >/dev/null; done
    firewall-cmd --reload >/dev/null
fi
# The clock: nothing kept it right (a console was seen 48 s fast), and sign-ins
# and certificates go by it. Starting it waits for nothing, so a console with no
# network boots as before. Another time service already in use is left alone.
enable_time_sync() {
    local unit
    for unit in chronyd chrony ntpd ntpsec openntpd; do
        if systemctl is-enabled --quiet "$unit.service" 2>/dev/null; then
            log "time sync: $unit is already enabled"
            return 0
        fi
    done
    systemctl enable systemd-timesyncd.service >/dev/null 2>&1 \
        || { log "time sync: could not enable systemd-timesyncd"; return 0; }
    if live_systemd; then
        systemctl start systemd-timesyncd.service 2>/dev/null || true
    fi
}
enable_time_sync
systemctl set-default graphical.target >/dev/null
systemctl enable mudos-session.service mudos-virtual-display.service mudos-seed-apply.service
# Pick up new daemon code in a running console (the session itself is left alone).
if live_systemd && systemctl --user -M "$CONSOLE_USER@" is-active --quiet mudosd.service 2>/dev/null; then
    systemctl --user -M "$CONSOLE_USER@" daemon-reload
    systemctl --user -M "$CONSOLE_USER@" restart mudosd.service
    log "restarted the console service"
fi
# One-time bridge repair: if an older coupled mudos-update upgraded
# libdisplay-info ahead of vulkan-radeon before this install.sh ran, roll back
# cached 0.3.0 packages so Vulkan stays working after reboot.
if [[ -f /usr/lib/libvulkan_radeon.so ]] \
   && ldd /usr/lib/libvulkan_radeon.so 2>/dev/null | grep -q 'libdisplay-info\.so\.3 => not found'; then
    old_di=()
    for prefix in libdisplay-info-0.3.0- lib32-libdisplay-info-0.3.0-; do
        match=$(find /var/cache/pacman/pkg -maxdepth 1 -type f -name "${prefix}*.pkg.tar.*" ! -name '*.sig' 2>/dev/null | sort -V | tail -n 1)
        [[ -n "$match" ]] && old_di+=("$match")
    done
    if (( ${#old_di[@]} > 0 )); then
        log "repairing libdisplay-info.so.3 mismatch for vulkan-radeon"
        finish during cached "${old_di[@]}" -- pacman -U --noconfirm "${old_di[@]}" || true
    fi
fi
# Whole: from here this is the release that is installed.
sync
if [[ -f $RECORD.new ]]; then mv -f "$RECORD.new" "$RECORD"; fi
rm -f "$SRC/.mudos-installing" "$SRC/.mudos-files-committed" "$SRC/.mudos-files-swapping"
sync
log "done: console user $CONSOLE_USER, home $home"
echo "Start it now with: systemctl restart mudos-session.service"
