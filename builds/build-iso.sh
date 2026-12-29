#!/usr/bin/env bash
# Build bootable CachyOS-based Mudos OS installer ISO images for any profile:
#
#   sudo ./builds/build-iso.sh pc        [--version v0.1.0] [--out ./dist]
#   sudo ./builds/build-iso.sh bc250     [--version v0.1.0] [--out ./dist]
#   sudo ./builds/build-iso.sh handheld  [--version v0.1.0] [--out ./dist]
#
# Use --prepare-only to assemble and validate the archiso profile directory
# without invoking mkarchiso (useful for CI/local dry runs without root).
set -euo pipefail

SRC=$(cd "$(dirname "$0")/.." && pwd)
PROFILE=""
VERSION="v$(date -u +%Y.%m.%d)"
OUT_DIR="$SRC/dist"
WORK_DIR=""
PREPARE_ONLY=0
DEV_SSH=""          # empty: the policy decides (builds/common/dev-ssh-policy)
SSH_PUBKEY=""

usage() {
    cat <<EOF
Usage: $0 <pc|bc250|handheld> [--version vX.Y.Z] [--out DIR] [--work DIR] [--dev-ssh|--no-dev-ssh] [--ssh-key PUBKEY] [--prepare-only]
A build from the dev branch (or a -dev tag) carries dev SSH while
builds/common/dev-ssh-policy says so; any other build only with --dev-ssh.
EOF
    exit 2
}

[[ $# -ge 1 ]] || usage
PROFILE=$1
shift
case "$PROFILE" in
    pc|bc250|handheld) ;;
    *) echo "error: invalid profile '$PROFILE' (expected pc, bc250, or handheld)" >&2; usage ;;
esac

while [[ $# -gt 0 ]]; do
    case "$1" in
        --version) VERSION=${2:?}; shift 2 ;;
        --out) OUT_DIR=${2:?}; shift 2 ;;
        --work) WORK_DIR=${2:?}; shift 2 ;;
        --dev-ssh) DEV_SSH=1; shift ;;
        --no-dev-ssh) DEV_SSH=0; shift ;;
        --ssh-key) DEV_SSH=1; SSH_PUBKEY=${2:?}; shift 2 ;;
        --prepare-only) PREPARE_ONLY=1; shift ;;
        -h|--help) usage ;;
        *) echo "unknown option: $1" >&2; usage ;;
    esac
done

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

PROFILE_SRC="$SRC/builds/$PROFILE"
[[ -d "$PROFILE_SRC" ]] || { echo "error: missing profile directory $PROFILE_SRC" >&2; exit 1; }

AUTO_CLEAN=0
if [[ -z "$WORK_DIR" ]]; then
    WORK_BASE="/var/tmp"
    [[ -d "$WORK_BASE" && -w "$WORK_BASE" ]] || WORK_BASE="/tmp"
    WORK_DIR=$(mktemp -d -p "$WORK_BASE" "mudos-iso-${PROFILE}-XXXXXX")
    [[ $PREPARE_ONLY -eq 0 ]] && AUTO_CLEAN=1
fi
cleanup() {
    if [[ $AUTO_CLEAN -eq 1 && -n "$WORK_DIR" && -d "$WORK_DIR" ]]; then
        rm -rf "$WORK_DIR"
    fi
}
trap cleanup EXIT
STAGED="$WORK_DIR/profile"
BUILD_WORK="$WORK_DIR/work"
mkdir -p "$STAGED/airootfs/etc/systemd/system/multi-user.target.wants" \
         "$STAGED/airootfs/etc/systemd/system/graphical.target.wants" \
         "$STAGED/airootfs/etc/mkinitcpio.conf.d" \
         "$STAGED/airootfs/etc/pacman.d" \
         "$STAGED/airootfs/etc/pam.d" \
         "$STAGED/airootfs/etc/plymouth" \
         "$STAGED/airootfs/usr/share/plymouth/themes/mudos" \
         "$STAGED/airootfs/usr/local/bin" \
         "$STAGED/airootfs/usr/lib/mudos" \
         "$STAGED/airootfs/opt/mudos-src" \
         "$STAGED/efiboot/loader/entries" \
         "$STAGED/syslinux" \
         "$OUT_DIR"

log "assembling archiso profile for Mudos '$PROFILE' ($VERSION) in $STAGED"

# 1. profiledef.sh (expanded for target profile/version; keep ISO label <= 11 chars)
case "$PROFILE" in
    pc)       LABEL_UP="PC" ;;
    bc250)    LABEL_UP="BC250" ;;
    handheld) LABEL_UP="DECK" ;;
esac
sed -e "s/@PROFILE@/$PROFILE/g" \
    -e "s/@LABEL@/$LABEL_UP/g" \
    -e "s/@VERSION@/$VERSION/g" \
    "$SRC/builds/common/profiledef.sh" > "$STAGED/profiledef.sh"

# 2. pacman.conf (base CachyOS repos + optional profile repo snippet)
cp "$SRC/builds/common/pacman.conf" "$STAGED/pacman.conf"
if [[ -f "$PROFILE_SRC/pacman.extra.conf" ]]; then
    printf '\n' >> "$STAGED/pacman.conf"
    cat "$PROFILE_SRC/pacman.extra.conf" >> "$STAGED/pacman.conf"
fi

# 3. Merged package list (common live packages + profile packages). Omit target-only heavyweights
#    from the live installer airootfs so ARCHISO_EFI stays slim and the ISO stays under GitHub's
#    2 GiB release asset limit; the unmodified builds/<profile>/packages.x86_64 is still bundled
#    in /opt/mudos-src so pacstrap installs all of them onto the target console.
{
    cat "$SRC/builds/common/packages.x86_64"
    printf '\n# --- Profile: %s ---\n' "$PROFILE"
    if [[ -f "$PROFILE_SRC/packages.x86_64" ]]; then
        cat "$PROFILE_SRC/packages.x86_64"
    fi
} | awk '
    /^[[:space:]]*#/ || !NF { next }
    $0 == "linux-cachyos-lts" ||
    $0 ~ /-headers$/ ||
    $0 ~ /^lib32-/ ||
    $0 == "kytyps5-native-git" ||
    $0 == "scx-scheds" ||
    $0 == "scx-tools" ||
    $0 == "stress-ng" ||
    $0 == "memtest_vulkan" ||
    $0 == "ananicy-cpp" ||
    $0 == "cachyos-ananicy-rules" ||
    $0 == "umr" { next }
    !seen[$0]++
' > "$STAGED/packages.x86_64"

# 4. Bootloader configs (UEFI systemd-boot + BIOS syslinux)
KERNEL_NAME="vmlinuz-linux-cachyos"
INITRD_NAME="initramfs-linux-cachyos.img"
EXTRA_CMDLINE=""
case "$PROFILE" in
    bc250)
        KERNEL_NAME="vmlinuz-linux-cachyos-bc250"
        INITRD_NAME="initramfs-linux-cachyos-bc250.img"
        EXTRA_CMDLINE="ttm.pages_limit=3670016 amdgpu.bc250_cc_write_mode=3 amdgpu.bc250_tlb_flush_type=0 amdgpu.bc250_flush_by_runlist=3 amdgpu.sched_policy=2 amdgpu.vm_update_mode=0 amdgpu.cwsr_enable=0 amdgpu.bc250_gfx_eop_events=2"
        ;;
    handheld)
        KERNEL_NAME="vmlinuz-linux-cachyos-deckify"
        INITRD_NAME="initramfs-linux-cachyos-deckify.img"
        EXTRA_CMDLINE="fbcon=rotate:1"
        ;;
esac

# Instant boot into Mudos OS Graphical Installer (avoids rotated UEFI menu on Steam Deck LCD)
cat > "$STAGED/efiboot/loader/loader.conf" <<'EOF'
timeout 0
default 01-mudos.conf
EOF

# copytoram=y: the live system runs from RAM (about 1.5 GB), so a stick that
# drops out (a loose USB-C port, P13) no longer takes the installer with it.
# The on-disk installer's own entry keeps copytoram=n (mudos_recovery_media).
cat > "$STAGED/efiboot/loader/entries/01-mudos.conf" <<EOF
title   Install Mudos OS (${PROFILE} ${VERSION})
linux   /%INSTALL_DIR%/boot/x86_64/${KERNEL_NAME}
initrd  /%INSTALL_DIR%/boot/x86_64/${INITRD_NAME}
options archisobasedir=%INSTALL_DIR% archisosearchuuid=%ARCHISO_UUID% copytoram=y cow_spacesize=4G quiet loglevel=3 udev.log_level=3 vt.global_cursor_default=0 ${EXTRA_CMDLINE}
EOF

cat > "$STAGED/syslinux/syslinux.cfg" <<EOF
DEFAULT mudos
TIMEOUT 10
PROMPT 0

LABEL mudos
    MENU LABEL Install Mudos OS (${PROFILE} ${VERSION})
    LINUX /%INSTALL_DIR%/boot/x86_64/${KERNEL_NAME}
    INITRD /%INSTALL_DIR%/boot/x86_64/${INITRD_NAME}
    APPEND archisobasedir=%INSTALL_DIR% archisosearchuuid=%ARCHISO_UUID% copytoram=y cow_spacesize=4G quiet loglevel=3 udev.log_level=3 vt.global_cursor_default=0 ${EXTRA_CMDLINE}
EOF

# Required live-ISO initramfs hooks (omit `kms` here so initramfs stays ~35 MiB instead of 235 MiB,
# preventing UEFI Out-Of-Resources boot failures on Steam Deck; GPU drivers load right after root mount)
cat > "$STAGED/airootfs/etc/mkinitcpio.conf.d/archiso.conf" <<'EOF'
HOOKS=(base udev microcode modconf memdisk archiso archiso_loop_mnt block filesystems keyboard)
COMPRESSION="zstd"
EOF

# Mudos Plymouth theme inside live ISO
install -Dm644 "$SRC/system/plymouth/mudos/mudos.plymouth" "$STAGED/airootfs/usr/share/plymouth/themes/mudos/mudos.plymouth"
install -Dm644 "$SRC/system/plymouth/mudos/mudos.script" "$STAGED/airootfs/usr/share/plymouth/themes/mudos/mudos.script"
install -Dm644 "$SRC/shell/assets/boot-logo.png" "$STAGED/airootfs/usr/share/plymouth/themes/mudos/logo.png"
cat > "$STAGED/airootfs/etc/plymouth/plymouthd.conf" <<'EOF'
[Daemon]
Theme=mudos
ShowDelay=0
EOF

# Seed base live root account, hostname, locale, timezone & CachyOS pacman config
# so systemd-firstboot NEVER hijacks boot before the graphical installer!
if [[ -f /usr/share/archiso/configs/releng/airootfs/etc/passwd ]]; then
    sed 's|/usr/bin/zsh|/usr/bin/bash|g' /usr/share/archiso/configs/releng/airootfs/etc/passwd \
        > "$STAGED/airootfs/etc/passwd"
    cp /usr/share/archiso/configs/releng/airootfs/etc/shadow "$STAGED/airootfs/etc/shadow"
fi
printf 'mudos-live\n' > "$STAGED/airootfs/etc/hostname"
printf 'LANG=en_US.UTF-8\n' > "$STAGED/airootfs/etc/locale.conf"
printf 'KEYMAP=us\n' > "$STAGED/airootfs/etc/vconsole.conf"
ln -sf /usr/share/zoneinfo/UTC "$STAGED/airootfs/etc/localtime"
ln -sf /dev/null "$STAGED/airootfs/etc/systemd/system/systemd-firstboot.service"
cp "$STAGED/pacman.conf" "$STAGED/airootfs/etc/pacman.conf"
for ml in /etc/pacman.d/mirrorlist /etc/pacman.d/cachyos*mirrorlist; do
    [[ -f "$ml" ]] && cp "$ml" "$STAGED/airootfs/etc/pacman.d/"
done

# PAM profile for the live graphical installer session on tty1 (Wayland DRM seat0)
cat > "$STAGED/airootfs/etc/pam.d/mudos-installer" <<'EOF'
#%PAM-1.0
auth       sufficient pam_permit.so
account    sufficient pam_permit.so
session    required   pam_loginuid.so
session    optional   pam_systemd.so class=user type=wayland
session    required   pam_unix.so
EOF

# Enable NetworkManager + graphical target + guided installer on tty1 (mask getty@tty1 so no Arch TTY appears)
ln -sf /usr/lib/systemd/system/NetworkManager.service \
    "$STAGED/airootfs/etc/systemd/system/multi-user.target.wants/NetworkManager.service"
ln -sf /usr/lib/systemd/system/graphical.target \
    "$STAGED/airootfs/etc/systemd/system/default.target"
ln -sf /dev/null "$STAGED/airootfs/etc/systemd/system/getty@tty1.service"
if [[ "$PROFILE" == "handheld" ]]; then
    ln -sf /usr/lib/systemd/system/inputplumber.service \
        "$STAGED/airootfs/etc/systemd/system/multi-user.target.wants/inputplumber.service"
fi

# Developer SSH debugging inside the live ISO (key-only root login): dev
# builds by default while the policy says so, others only with --dev-ssh.
if [[ -z $DEV_SSH ]]; then
    DEV_SSH=0
    # shellcheck source=common/dev-ssh-policy
    source "$SRC/builds/common/dev-ssh-policy"
    gitq=(git -c safe.directory='*' -C "$SRC")
    tag_now=$("${gitq[@]}" describe --tags --exact-match HEAD 2>/dev/null || true)
    if [[ $DEV_SSH_ON_DEV_BUILDS == 1 ]] && [[ $tag_now != *-rc* ]] && { [[ $("${gitq[@]}" rev-parse --abbrev-ref HEAD 2>/dev/null) == dev ]] ||
            [[ $tag_now == *-dev* ]]; }; then
        DEV_SSH=1
        log "dev build: dev SSH on (--no-dev-ssh to leave it out)"
    fi
fi
if [[ $DEV_SSH -eq 1 ]]; then
    if [[ -z "$SSH_PUBKEY" ]]; then
        invoking_user=${SUDO_USER:-$USER}
        invoking_home=$(getent passwd "$invoking_user" | cut -d: -f6 || echo "$HOME")
        for cand in "$invoking_home/.ssh/id_ed25519.pub" "$invoking_home/.ssh/id_rsa.pub"; do
            [[ -f "$cand" ]] && { SSH_PUBKEY="$cand"; break; }
        done
    fi
    if [[ -n "$SSH_PUBKEY" && -f "$SSH_PUBKEY" ]]; then
        log "enabling dev SSH debugging in live ISO with pubkey: $SSH_PUBKEY"
        mkdir -p "$STAGED/airootfs/root/.ssh" "$STAGED/airootfs/etc/ssh/sshd_config.d"
        install -Dm600 "$SSH_PUBKEY" "$STAGED/airootfs/root/.ssh/authorized_keys"
        # 00-: before System › Remote access's 00-mudos-remote.conf, whose
        # "PermitRootLogin no" would otherwise win (sshd keeps the first
        # value); AllowUsers lines add up, so the console user keeps its own.
        cat > "$STAGED/airootfs/etc/ssh/sshd_config.d/00-mudos-dev.conf" <<'EOF'
PermitRootLogin prohibit-password
AllowUsers mudos root
PasswordAuthentication no
EOF
        ln -sf /usr/lib/systemd/system/sshd.service \
            "$STAGED/airootfs/etc/systemd/system/multi-user.target.wants/sshd.service"
        cat >> "$STAGED/profiledef.sh" <<'EOF'
file_permissions["/root/.ssh"]="0:0:700"
file_permissions["/root/.ssh/authorized_keys"]="0:0:600"
EOF
    else
        echo "warning: --dev-ssh requested but no SSH public key found (pass --ssh-key <path>)" >&2
    fi
fi

# 5. Live airootfs: guided graphical installer, backend CLI installer, seed applier, and Mudos source bundle
printf '%s\n' "$PROFILE" > "$STAGED/airootfs/etc/mudos-iso-profile"
printf '%s\n' "$VERSION" > "$STAGED/airootfs/etc/mudos-recovery-version"
printf '%s\n' arch "$KERNEL_NAME" "$INITRD_NAME" "$EXTRA_CMDLINE" > "$STAGED/airootfs/etc/mudos-recovery-paths"
install -Dm644 "$SRC/builds/common/mudos_recovery_media.py" "$STAGED/airootfs/usr/lib/mudos/mudos_recovery_media.py"
install -Dm644 "$SRC/builds/common/mudos_dualboot.py" "$STAGED/airootfs/usr/lib/mudos/mudos_dualboot.py"
install -Dm755 "$SRC/builds/common/mudos-live-installer" "$STAGED/airootfs/usr/local/bin/mudos-live-installer"
install -Dm755 "$SRC/builds/common/mudos-installer-ui" "$STAGED/airootfs/usr/lib/mudos/mudos-installer-ui"
if [[ -d "$SRC/builds/common/assets" ]]; then
    install -d "$STAGED/airootfs/usr/lib/mudos/assets"
    install -m644 "$SRC/builds/common/assets/"*.svg "$STAGED/airootfs/usr/lib/mudos/assets/"
fi
install -Dm644 "$SRC/builds/common/mudos-installer-gamepad.py" "$STAGED/airootfs/usr/lib/mudos/mudos-installer-gamepad.py"
install -Dm755 "$SRC/builds/common/mudos-installer-session" "$STAGED/airootfs/usr/lib/mudos/mudos-installer-session"
install -Dm644 "$SRC/builds/common/mudos-live-installer.service" \
    "$STAGED/airootfs/etc/systemd/system/mudos-live-installer.service"
# The live system stops quickly (B7): Restart after installing waited the
# default 90 s on the installer's own session (Gamescope and the installer UI).
install -d "$STAGED/airootfs/etc/systemd/system.conf.d"
printf '[Manager]\nDefaultTimeoutStopSec=8s\n' > "$STAGED/airootfs/etc/systemd/system.conf.d/10-mudos-live-stop.conf"
ln -sf /etc/systemd/system/mudos-live-installer.service \
    "$STAGED/airootfs/etc/systemd/system/graphical.target.wants/mudos-live-installer.service"
install -Dm755 "$SRC/builds/common/mudos-seed-apply" "$STAGED/airootfs/usr/lib/mudos/mudos-seed-apply"
install -Dm644 "$SRC/builds/common/mudos-seed-apply.service" \
    "$STAGED/airootfs/etc/systemd/system/mudos-seed-apply.service"
install -d "$STAGED/airootfs/etc/systemd/system/mudos-seed-apply.service.d"
printf '[Unit]\nConditionKernelCommandLine=!mudos.recovery\n' > \
    "$STAGED/airootfs/etc/systemd/system/mudos-seed-apply.service.d/10-recovery.conf"

# Copy clean source tree into airootfs/opt/mudos-src (excluding build dirs, .git, caches)
rsync -a \
    --exclude='.git' \
    --exclude='shell/build' \
    --exclude='dist' \
    --exclude='docs-site' \
    --exclude='docs/uat-screens' \
    --exclude='branding' \
    --exclude='__pycache__' \
    --exclude='*.pyc' \
    "$SRC/" "$STAGED/airootfs/opt/mudos-src/"

# What this source is, for System › Updates: the commit (updates compare
# against it), its tag if any, and the channel to start on (a dev build: dev).
GIT=(git -c safe.directory='*' -C "$SRC")
if commit=$("${GIT[@]}" rev-parse HEAD 2>/dev/null); then
    tag=$("${GIT[@]}" describe --tags --exact-match HEAD 2>/dev/null || true)
    branch=$("${GIT[@]}" rev-parse --abbrev-ref HEAD 2>/dev/null || true)
    chan=main
    [[ $tag != *-rc* ]] && { [[ $branch == dev || $tag == *-dev* ]] && chan=dev; }
    dirty=false
    [[ -n $("${GIT[@]}" status --porcelain --untracked-files=no 2>/dev/null) ]] && dirty=true
    printf '{"tag": "%s", "commit": "%s", "channel": "%s", "dirty": %s}\n' "$tag" "$commit" "$chan" "$dirty" \
        > "$STAGED/airootfs/opt/mudos-src/.mudos-release"
    log "source: ${tag:-$commit} (channel $chan)"
    [[ $dirty == false ]] || log "note: uncommitted changes are bundled; updates compare by commit"
fi

# Discord's Social SDK (not in git): carried in the source bundle so the
# installed system's install.sh builds mudos-discord and ships the SDK library
# with it; players never install it. Found by shell/discord/find-sdk.
DISCORD_SDK=$(bash "$SRC/shell/discord/find-sdk")
if [[ -n $DISCORD_SDK ]]; then
    log "bundling Discord Social SDK $(cat "$DISCORD_SDK/VERSION" 2>/dev/null) from $DISCORD_SDK"
    mkdir -p "$STAGED/airootfs/opt/mudos-src/third_party"
    rsync -a --delete "$DISCORD_SDK/" "$STAGED/airootfs/opt/mudos-src/third_party/discord-social-sdk/"
else
    echo "warning: Discord Social SDK not found (see shell/discord/find-sdk): this image will not offer Discord" >&2
fi

if [[ $PREPARE_ONLY -eq 1 ]]; then
    log "prepare-only complete: $STAGED"
    exit 0
fi

# The shell, its Discord helper and RetroArch's console build, compiled here
# rather than on every console it installs (about 7 minutes on a Steam Deck).
# install.sh uses them only if they run with the libraries the console has
# (builds/common/prebuilt.sh) and compiles them otherwise.
# Built as the user who ran sudo, once per commit (the three images share it).
# InputPlumber with Mudos's patches (builds/common/inputplumber), for the
# version the repositories install now; cached by that version and the patches.
prebuild_inputplumber() {
    local user=$1 home=$2 out=$3 ver key cache
    ver=$(pacman -Si inputplumber 2>/dev/null | awk '$1 == "Version" { print $3; exit }')
    [[ -n $ver ]] || return 1
    key=$(cat "$SRC"/builds/common/inputplumber/patches/*.patch | sha256sum | cut -c1-16)
    cache=$home/.cache/mudos/prebuilt/inputplumber-$ver-$key
    if [[ ! -x $cache/inputplumber ]]; then
        log "compiling InputPlumber $ver with Mudos's patches"
        sudo -u "$user" env MUDOS_INPUTPLUMBER_VERSION="$ver" \
            bash "$SRC/builds/common/inputplumber/build.sh" "$cache" "$home/.cache/mudos/inputplumber-source" || return 1
    else
        log "patched InputPlumber $ver: reusing $cache"
    fi
    cp -a "$cache/inputplumber" "$cache/inputplumber.version" "$out/"
}

prebuild() {
    local user=${SUDO_USER:-}
    [[ -n $user && $user != root ]] || { echo "warning: run with sudo from your user to bundle prebuilt binaries" >&2; return 1; }
    local home cache work out jobs
    home=$(getent passwd "$user" | cut -d: -f6)
    jobs=$(nproc)
    key=${commit:-none}; [[ ${dirty:-true} == false ]] || key=dirty
    cache=$home/.cache/mudos/prebuilt/$key
    out=$STAGED/airootfs/opt/mudos-src/prebuilt
    if [[ $key == dirty || ! -s $cache/deps ]] || ! bash "$SRC/builds/common/prebuilt.sh" check "$cache/deps" 2>/dev/null; then
        log "compiling the shell and RetroArch for the image ($jobs jobs)"
        work=$(sudo -u "$user" mktemp -d)
        sudo -u "$user" mkdir -p "$home/.cache/mudos/retroarch-source"
        sudo -u "$user" cmake -S "$SRC/shell" -B "$work/shell" -G Ninja -DCMAKE_BUILD_TYPE=Release \
            ${DISCORD_SDK:+-DDISCORD_SDK_DIR="$DISCORD_SDK"} >/dev/null || return 1
        sudo -u "$user" ninja -C "$work/shell" >/dev/null || return 1
        sudo -u "$user" env MUDOS_RETROARCH_JOBS="$jobs" bash "$SRC/builds/common/retroarch/build.sh" \
            "$work/retroarch-mudos" "$home/.cache/mudos/retroarch-source" >/dev/null || return 1
        rm -rf "$cache"; sudo -u "$user" mkdir -p "$cache"
        bins=("$work/shell/mudos-shell" "$work/retroarch-mudos")
        [[ -x $work/shell/discord/mudos-discord ]] && bins+=("$work/shell/discord/mudos-discord")
        cp -a "${bins[@]}" "$work/retroarch-mudos.build" "$cache/"
        bash "$SRC/builds/common/prebuilt.sh" record "${bins[@]}" > "$cache/deps" || { rm -rf "$cache" "$work"; return 1; }
        rm -rf "$work"
    else
        log "prebuilt shell and RetroArch: reusing $cache"
    fi
    mkdir -p "$out"
    cp -a "$cache/." "$out/"
    cp "$STAGED/airootfs/opt/mudos-src/.mudos-release" "$out/source" 2>/dev/null || true
    prebuild_inputplumber "$user" "$home" "$out" ||
        echo "warning: no patched InputPlumber in this image: consoles will compile it" >&2
    local stamp aurelia=$home/.cache/mudos/prebuilt/aurelia-
    stamp=$(bash "$SRC/builds/common/aurelia/stamp")
    aurelia+=$stamp
    if [[ ! -x $aurelia/aurelia ]]; then
        log "compiling Aurelia $stamp"
        sudo -u "$user" bash "$SRC/builds/common/aurelia/build.sh" "$aurelia" "$home/.cache/mudos/aurelia-source" ||
            echo "warning: no patched Aurelia in this image: no Steam Community layouts" >&2
    fi
    [[ -x $aurelia/aurelia ]] && cp -a "$aurelia/aurelia" "$aurelia/aurelia.version" "$out/"
    local maxima_stamp maxima=$home/.cache/mudos/prebuilt/maxima-
    maxima_stamp=$(bash "$SRC/builds/common/maxima/stamp")
    maxima+=$maxima_stamp
    if [[ ! -x $maxima/maxima-cli ]]; then
        log "compiling Maxima $maxima_stamp"
        sudo -u "$user" bash "$SRC/builds/common/maxima/build.sh" "$maxima" "$home/.cache/mudos/maxima-source" ||
            echo "warning: no patched Maxima in this image: consoles will compile or use upstream" >&2
    fi
    [[ -x $maxima/maxima-cli ]] && cp -a "$maxima/maxima-cli" "$maxima/maxima-cli.version" "$out/"
    log "compiling the input engine"
    local inputd=$home/.cache/mudos/inputd-target
    sudo -u "$user" cargo build --quiet --release --locked --manifest-path "$SRC/inputd/Cargo.toml" \
        --target-dir "$inputd" && cp "$inputd/release/mudos-inputd" "$out/" ||
        echo "warning: no input engine in this image: consoles will compile it" >&2
    chown -R root:root "$out"
}
prebuild || echo "warning: no prebuilt binaries in this image: consoles will compile the shell and RetroArch" >&2
# mkarchiso copies the files without their modes: name each program, or
# install.sh finds none it can run and compiles them all on the player's PC.
if [[ -d $STAGED/airootfs/opt/mudos-src/prebuilt ]]; then
    programs=$(bash "$SRC/builds/common/prebuilt.sh" programs "$STAGED/airootfs/opt/mudos-src/prebuilt")
    for bin in $programs; do
        printf 'file_permissions["/opt/mudos-src/prebuilt/%s"]="0:0:755"\n' "$bin" >> "$STAGED/profiledef.sh"
    done
fi

[[ $EUID -eq 0 ]] || { echo "error: run with sudo to invoke mkarchiso (or use --prepare-only)" >&2; exit 1; }
command -v mkarchiso >/dev/null 2>&1 || {
    echo "error: mkarchiso not found — install with: sudo pacman -S archiso" >&2
    exit 1
}

log "running mkarchiso for mudos-${PROFILE}-${VERSION}.iso"
if [[ "$PROFILE" == bc250 && ( -e "$PROFILE_SRC/pkgs/mudos-bc250.asc" || -e "$PROFILE_SRC/pkgs/mudos-bc250.fingerprint" ) ]]; then
    # mkarchiso downloads packages on the build host. Use a separate keyring
    # for this build and keep the live target's default GPGDir.
    build_keyring="$BUILD_WORK/mudos-pacman-keys"
    install -dm700 "$build_keyring"
    pacman-key --gpgdir "$build_keyring" --init
    pacman-key --gpgdir "$build_keyring" --populate archlinux cachyos
    "$PROFILE_SRC/pkgs/configure-signed-repo.sh" "$STAGED/pacman.conf" "$build_keyring"
    sed "/^\[options\]/a GPGDir = $build_keyring" "$STAGED/pacman.conf" > "$BUILD_WORK/mudos-build-pacman.conf"
    mkarchiso -v -C "$BUILD_WORK/mudos-build-pacman.conf" -w "$BUILD_WORK" -o "$OUT_DIR" "$STAGED"
else
    mkarchiso -v -w "$BUILD_WORK" -o "$OUT_DIR" "$STAGED"
fi
if [[ -d $STAGED/airootfs/opt/mudos-src/prebuilt ]]; then
    # What went into the image, not what was meant to.
    built=$(bash "$SRC/builds/common/prebuilt.sh" programs "$BUILD_WORK/x86_64/airootfs/opt/mudos-src/prebuilt") &&
        [[ $built == "$programs" ]] || { echo "error: the image's prebuilt programs are missing or not executable" >&2; exit 1; }
fi

# Normalize output filename & emit SHA-256 checksum sidecar (matching USB Creator releases.py)
BUILT=$(find "$OUT_DIR" -maxdepth 1 -name "mudos-${PROFILE}-*.iso" -printf '%T@ %p\n' | sort -nr | head -1 | cut -d' ' -f2-)
TARGET="$OUT_DIR/mudos-${PROFILE}-${VERSION}.iso"
if [[ -n "$BUILT" && "$BUILT" != "$TARGET" ]]; then
    mv -f "$BUILT" "$TARGET"
fi
if [[ -f "$TARGET" ]]; then
    (cd "$OUT_DIR" && sha256sum "$(basename "$TARGET")" > "$(basename "$TARGET").sha256")
    log "built ISO: $TARGET"
    log "checksum:  ${TARGET}.sha256"
    size=$(stat -c%s "$TARGET")
    if (( size >= 2147483648 )); then
        mib=$(( size / 1048576 ))
        printf 'error: %s is %s bytes (%s MiB), exceeding the 2 GiB (2147483648 bytes) GitHub Releases asset limit\n' \
            "$TARGET" "$size" "$mib" >&2
        exit 1
    fi
fi
