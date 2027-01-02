#!/usr/bin/env bash
# ASRock BC-250 hardware setup (called by install.sh --profile bc250).
# Configures BC-250 kernel parameters, zswap, CU unlock, SMU OC, GPU governor,
# adaptive nct6686 fan curve, and disables unsupported suspend/sleep.
set -euo pipefail

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

# Track temporary files in the owning shell so errors or signals clean them up.
CLEANUP_FILES=()
cleanup_temps() {
    local f
    for f in "${CLEANUP_FILES[@]:-}"; do
        [[ -n "$f" ]] && rm -f -- "$f"
    done
    CLEANUP_FILES=()
}
trap cleanup_temps EXIT
trap 'cleanup_temps; exit 130' INT
trap 'cleanup_temps; exit 143' TERM

track_temp() {
    CLEANUP_FILES+=("$1")
}

untrack_temp() {
    local drop=$1 f next=()
    for f in "${CLEANUP_FILES[@]:-}"; do
        [[ "$f" == "$drop" ]] || next+=("$f")
    done
    CLEANUP_FILES=("${next[@]}")
}

# Atomic file helpers so a power cut cannot leave a truncated config/unit/binary.
write_atomic() {
    local mode=$1 dest=$2 dir tmp
    [[ ! -d "$dest" ]] || { echo "refusing to overwrite directory: $dest" >&2; return 1; }
    dir=$(dirname "$dest")
    mkdir -p "$dir"
    tmp=$(mktemp "$dir/.mudos-tmp.XXXXXX")
    track_temp "$tmp"
    cat > "$tmp"
    chmod "$mode" "$tmp"
    sync "$tmp"
    mv -fT -- "$tmp" "$dest"
    untrack_temp "$tmp"
    sync "$dir"
}

install_atomic() {
    local mode=$1 src=$2 dest=$3 dir tmp
    [[ ! -d "$dest" ]] || { echo "refusing to overwrite directory: $dest" >&2; return 1; }
    dir=$(dirname "$dest")
    mkdir -p "$dir"
    tmp=$(mktemp "$dir/.mudos-tmp.XXXXXX")
    track_temp "$tmp"
    cp -- "$src" "$tmp"
    chmod "$mode" "$tmp"
    sync "$tmp"
    mv -fT -- "$tmp" "$dest"
    untrack_temp "$tmp"
    sync "$dir"
}

stage_copy_atomic() {
    local dest=$1 real dir tmp
    real=$(readlink -f -- "$dest")
    [[ -f "$real" && ! -d "$real" ]] || { echo "cannot stage non-regular file: $dest" >&2; return 1; }
    dir=$(dirname "$real")
    tmp=$(mktemp "$dir/.mudos-tmp.XXXXXX")
    track_temp "$tmp"
    cp -p -- "$real" "$tmp"
    STAGED_REAL=$real
    STAGED_TMP=$tmp
}

commit_temp_atomic() {
    local tmp=$1 dest=$2 real dir
    real=$(readlink -f -- "$dest")
    [[ -e "$real" && ! -d "$real" ]] || { echo "refusing to overwrite directory or missing target: $dest" >&2; return 1; }
    dir=$(dirname "$real")
    if (( $(id -u) == 0 )); then
        chown --reference="$real" "$tmp"
    fi
    chmod --reference="$real" "$tmp"
    sync "$tmp"
    mv -fT -- "$tmp" "$real"
    untrack_temp "$tmp"
    sync "$dir"
}

# Atomically swap a staged directory into place using renameat2(RENAME_EXCHANGE)
# so the live service path is never absent for even a moment. If the filesystem
# lacks RENAME_EXCHANGE, fail closed before touching the live directory.
swap_dir_atomic() {
    local newdir=$1 dest=$2 parent
    parent=$(dirname "$dest")
    find "$newdir" -depth -print0 | xargs -0 sync --
    if [[ -e "$dest" && ! -L "$dest" && -d "$dest" ]]; then
        local rc=0
        python3 - "$newdir" "$dest" <<'PY' || rc=$?
import ctypes, errno, os, sys
newdir, dest = sys.argv[1].encode(), sys.argv[2].encode()
RENAME_EXCHANGE = 2
AT_FDCWD = -100
libc = ctypes.CDLL("libc.so.6", use_errno=True)
if hasattr(libc, "renameat2"):
    rc = libc.renameat2(AT_FDCWD, newdir, AT_FDCWD, dest, RENAME_EXCHANGE)
    if rc == 0:
        raise SystemExit(0)
    err = ctypes.get_errno()
    if err not in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
        raise OSError(err, os.strerror(err))
raise SystemExit(10)
PY
        if (( rc == 0 )); then
            sync "$parent"
            rm -rf -- "$newdir"
            sync "$parent"
            return 0
        elif (( rc == 10 )); then
            echo "atomic directory exchange unsupported on $dest" >&2
            return 1
        fi
        return "$rc"
    fi
    mv -fT -- "$newdir" "$dest"
    sync "$parent"
}

# 0. [mudos-bc250]: images carry it from the start; consoles installed before
#    it existed get it here (System › Updates runs this), with its packages.
HERE_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f /etc/pacman.conf ]]; then
    pacman_changed=0
    stage_copy_atomic /etc/pacman.conf
    pacman_real=$STAGED_REAL
    pacman_tmp=$STAGED_TMP
    if ! grep -q '^\[mudos-bc250\]' "$pacman_tmp"; then
        log "adding the [mudos-bc250] package repository"
        printf '\n' >> "$pacman_tmp"
        sed -n '/^\[mudos-bc250\]/,/^$/p' "$HERE_REPO/pacman.extra.conf" >> "$pacman_tmp"
        pacman_changed=1
    fi
    if ! grep -q '^\[bc250-emulators\]' "$pacman_tmp"; then
        log "adding the [bc250-emulators] package repository"
        printf '\n' >> "$pacman_tmp"
        sed -n '/^\[bc250-emulators\]/,$p' "$HERE_REPO/pacman.extra.conf" >> "$pacman_tmp"
        pacman_changed=1
    fi
    if (( pacman_changed == 1 )); then
        commit_temp_atomic "$pacman_tmp" "$pacman_real"
    else
        rm -f -- "$pacman_tmp"
        untrack_temp "$pacman_tmp"
    fi
fi
# With bash: the image's copy of the source has no executable files.
bash "$HERE_REPO/pkgs/configure-signed-repo.sh" /etc/pacman.conf /etc/pacman.d/gnupg
missing=()
# bc250-fixes: ksoftirqd above Kyty's real-time game threads, MGLRU min_ttl_ms 0 (the
# CachyOS default had the OOM killer end PS5 games with memory free), no compaction of
# locked pages. scx-scheds / scx-tools: scx_lavd for a PS5 game's session (mudos-helper bc250-ps5).
# kytyps5-native-git: kyty-lodhw (see pacman.extra.conf).
for pkg in umr cyan-skillfish-governor-smu bc250-fixes scx-scheds scx-tools kytyps5-native-git; do pacman -Qq "$pkg" >/dev/null 2>&1 || missing+=("$pkg"); done
if ((${#missing[@]})); then
    log "installing ${missing[*]} (with a full system upgrade)"
    pacman -Syu --needed --noconfirm "${missing[@]}" || log "could not install ${missing[*]}: tuning stays at stock until the next update"
fi

# 0a. KytyPS5-Native's kyty-lodhw (the controller's touch pad while a game runs) needs
#     the console user in "render"; bc250-ksoftirqd-rt is bc250-fixes' service.
id mudos >/dev/null 2>&1 && usermod -aG render mudos
systemctl enable bc250-ksoftirqd-rt.service kyty-lodhw.service 2>/dev/null || true

# 0b. The fan/sensor chip (NCT6686D) has no ACPI or PCI id, so nothing loads
#     its driver: without nct6687 (linux-cachyos-bc250) there is no "nct6686"
#     hwmon, bc250-fancurve cannot start and the fans stay on the board's default.
write_atomic 644 /etc/modules-load.d/bc250-fan.conf <<<'nct6687'
modprobe nct6687 2>/dev/null || true

# 1. Default hardware configs (only created if not already tuned). Stock
#    graphics cores (those this board's factory left on) and no processor overclock (no
#    /etc/bc250-smu-oc.conf): BC-250 Hardware's guided tuning raises them,
#    keeping only what passes its stress tests.
if [[ ! -f /etc/bc250-cu-live-manager.conf ]]; then
    write_atomic 644 /etc/bc250-cu-live-manager.conf <<'EOF'
# Managed by Mudos BC-250 Hardware Tuning
BC250_WGP_MASKS=stock
EOF
fi

if [[ ! -f /etc/bc250-fancurve.conf ]]; then
    write_atomic 644 /etc/bc250-fancurve.conf <<'EOF'
# Managed by Mudos BC-250 Hardware Tuning
PRESET=balanced
CURVE=45:75,55:100,65:135,75:185,82:235,88:255
HYSTERESIS_SEC=15
EMERGENCY_TEMP=88
EOF
fi

# 2. Ensure BC-250 kernel cmdline flags in /etc/default/limine when present.
#    Persist a pending marker before committing /etc/default/limine so a retry
#    always runs limine-update even if the flags are already written.
LIMINE_PENDING=/var/lib/mudos/bc250-limine-pending
if [[ -f /etc/default/limine ]]; then
    limine_changed=0
    stage_copy_atomic /etc/default/limine
    limine_real=$STAGED_REAL
    limine_tmp=$STAGED_TMP
    if ! grep -q 'ttm\.pages_limit=' "$limine_tmp"; then
        log "appending zswap/ttm parameters to /etc/default/limine"
        limine_sed=$(mktemp "$(dirname "$limine_real")/.mudos-tmp.XXXXXX")
        track_temp "$limine_sed"
        sed -E 's|^(KERNEL_CMDLINE\[default\]="[^"]*)"|\1 systemd.zram=0 zswap.enabled=1 zswap.max_pool_percent=25 zswap.compressor=lz4 ttm.pages_limit=3670016"|' "$limine_tmp" > "$limine_sed"
        mv -fT -- "$limine_sed" "$limine_tmp"
        untrack_temp "$limine_sed"
        limine_changed=1
    fi
    if grep -q 'amdgpu\.bc250_cc_write_mode=3' "$limine_tmp"; then
        log "removing unconditional amdgpu.bc250_cc_write_mode=3 from /etc/default/limine"
        limine_sed=$(mktemp "$(dirname "$limine_real")/.mudos-tmp.XXXXXX")
        track_temp "$limine_sed"
        sed -E 's/[[:space:]]*amdgpu\.bc250_cc_write_mode=3//g' "$limine_tmp" > "$limine_sed"
        mv -fT -- "$limine_sed" "$limine_tmp"
        untrack_temp "$limine_sed"
        limine_changed=1
    fi
    if ! grep -q 'amdgpu\.bc250_tlb_flush_type' "$limine_tmp"; then
        log "adding BC-250 per-kernel amdgpu parameters to /etc/default/limine"
        printf '\nKERNEL_CMDLINE[linux-cachyos-bc250]+=" amdgpu.bc250_tlb_flush_type=0 amdgpu.bc250_flush_by_runlist=3"\n' >> "$limine_tmp"
        limine_changed=1
    fi
    # KytyPS5-Native's (MastaG) amdgpu options for its KFD queues: compute scheduling,
    # page-table updates, end-of-frame events. Vulkan games measured the same with them.
    if ! grep -q 'amdgpu\.bc250_gfx_eop_events' "$limine_tmp"; then
        log "adding KytyPS5-Native's amdgpu parameters to /etc/default/limine"
        printf '\nKERNEL_CMDLINE[linux-cachyos-bc250]+="%s"\n' " amdgpu.sched_policy=2 amdgpu.vm_update_mode=0 amdgpu.cwsr_enable=0 amdgpu.bc250_gfx_eop_events=2" >> "$limine_tmp"
        limine_changed=1
    fi
    if (( limine_changed == 1 )); then
        write_atomic 644 "$LIMINE_PENDING" <<<'limine-update'
        commit_temp_atomic "$limine_tmp" "$limine_real"
    else
        rm -f -- "$limine_tmp"
        untrack_temp "$limine_tmp"
    fi
    if [[ -f "$LIMINE_PENDING" ]]; then
        if command -v limine-update >/dev/null 2>&1; then
            limine-update
            rm -f -- "$LIMINE_PENDING"
            sync "$(dirname "$LIMINE_PENDING")"
        else
            echo "limine-update is required to apply BC-250 kernel parameters" >&2
            exit 1
        fi
    fi
fi

# 3. Disable suspend/hibernate (unsupported on BC-250 Cyan Skillfish platform)
write_atomic 644 /etc/systemd/sleep.conf.d/10-mudos-bc250-nosuspend.conf <<'EOF'
[Sleep]
AllowSuspend=no
AllowHibernation=no
AllowHybridSleep=no
AllowSuspendThenHibernate=no
EOF

# 3b. Mudos-owned BC-250 services: the config-aware fan curve (replaces the
#     toolkit's hard-coded one, which ignored /etc/bc250-fancurve.conf), the
#     boot-time rollback of an interrupted tuning trial, and a oneshot drop-in
#     for the toolkit's bc250-smu-oc.service.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
install_atomic 755 "$HERE/bc250-fancurve" /usr/lib/mudos/bc250-fancurve
install_atomic 755 "$HERE/bc250-trial-check" /usr/lib/mudos/bc250-trial-check
install_atomic 644 "$HERE/bc250-fancurve.service" /etc/systemd/system/bc250-fancurve.service
install_atomic 644 "$HERE/bc250-trial-check.service" /etc/systemd/system/bc250-trial-check.service
# Graphics-core unlock (Mudos's own, through umr from [mudos-bc250]) and the
# processor overclock (bc250_smu_oc, vendored: MIT, bc250-collective).
install_atomic 755 "$HERE/bc250-cu-apply" /usr/lib/mudos/bc250-cu-apply
install_atomic 644 "$HERE/bc250-cu-apply.service" /etc/systemd/system/bc250-cu-apply.service
# Recover an interrupted legacy swap before cleaning up stale staging directories.
if [[ ! -e /usr/lib/bc250-smu-oc && -d /usr/lib/bc250-smu-oc.old ]]; then
    mv -T -- /usr/lib/bc250-smu-oc.old /usr/lib/bc250-smu-oc
    sync /usr/lib
fi
# Whole beside the old one first, exchanged atomically so the service path is never absent.
rm -rf -- /usr/lib/bc250-smu-oc.new /usr/lib/bc250-smu-oc.old
install -d /usr/lib/bc250-smu-oc.new
cp -r "$HERE/vendor/bc250_smu_oc/." /usr/lib/bc250-smu-oc.new/
find /usr/lib/bc250-smu-oc.new -type f -exec chmod 644 {} +
swap_dir_atomic /usr/lib/bc250-smu-oc.new /usr/lib/bc250-smu-oc
install_atomic 644 "$HERE/bc250-smu-oc.service" /etc/systemd/system/bc250-smu-oc.service
# The two spare CPU cores (BC-250 Hardware › Processor cores): the EFI program
# that turns them on before the bootloader, and its Linux side. Nothing is put
# in the boot order until the player asks for it (bc250-cores trial).
install_atomic 644 "$HERE/coreunlock/mudos-coreunlock.efi" /usr/lib/mudos/mudos-coreunlock.efi
install_atomic 755 "$HERE/bc250-cores" /usr/lib/mudos/bc250-cores
install_atomic 644 "$HERE/bc250-cores-confirm.service" /etc/systemd/system/bc250-cores-confirm.service
install_atomic 644 "$HERE/bc250-cores-confirm.timer" /etc/systemd/system/bc250-cores-confirm.timer
install_atomic 644 "$HERE/99-mudos-bc250-cores.hook" /etc/pacman.d/hooks/99-mudos-bc250-cores.hook
# Opt-in experimental hibernate + USB 3.0 controller wake (off by default).
install_atomic 755 "$HERE/bc250-hibernate" /usr/lib/mudos/bc250-hibernate
install_atomic 644 "$HERE/90-mudos-bc250-usb-wake.rules" /usr/share/mudos/bc250/90-mudos-bc250-usb-wake.rules
install_atomic 644 "$HERE/bc250-hibernate-resume.service" /etc/systemd/system/bc250-hibernate-resume.service
install_atomic 644 "$HERE/bc250-hibernate-boot-check.service" /etc/systemd/system/bc250-hibernate-boot-check.service
# An entry already in place (an earlier install) gets the new program.
efi=/boot/EFI/mudos/coreunlock.efi
if [[ -f $efi ]] && ! cmp -s /usr/lib/mudos/mudos-coreunlock.efi "$efi"; then
    install_atomic 644 /usr/lib/mudos/mudos-coreunlock.efi "$efi"
fi
rm -rf /etc/systemd/system/bc250-smu-oc.service.d
# The community toolkit's copies (an older hand set-up) give way to these.
[[ -f /usr/local/bin/bc250-fancurve ]] && mv -f /usr/local/bin/bc250-fancurve /usr/local/bin/bc250-fancurve.toolkit
if [[ -f /etc/systemd/system/bc250-cu-live-manager.service ]]; then
    systemctl disable bc250-cu-live-manager.service >/dev/null 2>&1 || true
    mv -f /etc/systemd/system/bc250-cu-live-manager.service /etc/systemd/system/bc250-cu-live-manager.service.toolkit
fi
systemctl daemon-reload 2>/dev/null || true
systemctl enable bc250-trial-check.service >/dev/null 2>&1 || true
systemctl enable bc250-cores-confirm.timer >/dev/null 2>&1 || true

# GPU throttle at 83 °C, recovering at 78 (the package ships 80/75, which held
# heavy games' GPU at about 1220 of 1850 MHz with the fans at full). Same value
# as GPU_THROTTLE_C in daemon/mudosd/hardware/bc250.py.
gov_conf=/etc/cyan-skillfish-governor-smu/config.toml
if [[ -f "$gov_conf" ]]; then
    gov_real=$(readlink -f -- "$gov_conf")
    gov_dir=$(dirname "$gov_real")
    gov_tmp=$(mktemp "$gov_dir/.mudos-tmp.XXXXXX")
    track_temp "$gov_tmp"
    sed -E -e '/^\[temperature\]/,/^\[/{s|^throttling[[:space:]]*=.*|throttling = 83|; s|^throttling_recovery[[:space:]]*=.*|throttling_recovery = 78|}' "$gov_real" > "$gov_tmp"
    if ! cmp -s "$gov_real" "$gov_tmp"; then
        commit_temp_atomic "$gov_tmp" "$gov_real"
    else
        rm -f -- "$gov_tmp"
        untrack_temp "$gov_tmp"
    fi
fi

# 4. Enable BC-250 tuning services when installed
for svc in bc250-cu-apply.service bc250-smu-oc.service cyan-skillfish-governor-smu.service bc250-fancurve.service ananicy-cpp.service; do
    if systemctl list-unit-files "$svc" >/dev/null 2>&1; then
        systemctl enable "$svc" >/dev/null 2>&1 || true
    fi
done

write_atomic 644 /etc/mudos/gamescope.env <<'EOF'
# Mudos ASRock BC-250 Gamescope session options
MUDOS_GAMESCOPE_EXTRA_ARGS=""
EOF

log "ASRock BC-250 hardware profile configured"
