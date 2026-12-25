#!/usr/bin/env bash
# ASRock BC-250 hardware setup (called by install.sh --profile bc250).
# Configures BC-250 kernel parameters, zswap, CU unlock, SMU OC, GPU governor,
# adaptive nct6686 fan curve, and disables unsupported suspend/sleep.
set -euo pipefail

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

# 0. [mudos-bc250]: images carry it from the start; consoles installed before
#    it existed get it here (System › Updates runs this), with its packages.
HERE_REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f /etc/pacman.conf ]] && ! grep -q '^\[mudos-bc250\]' /etc/pacman.conf; then
    log "adding the [mudos-bc250] package repository"
    printf '\n' >> /etc/pacman.conf
    sed -n '/^\[mudos-bc250\]/,/^$/p' "$HERE_REPO/pacman.extra.conf" >> /etc/pacman.conf
fi
if [[ -f /etc/pacman.conf ]] && ! grep -q '^\[bc250-emulators\]' /etc/pacman.conf; then
    log "adding the [bc250-emulators] package repository"
    printf '\n' >> /etc/pacman.conf
    sed -n '/^\[bc250-emulators\]/,$p' "$HERE_REPO/pacman.extra.conf" >> /etc/pacman.conf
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
echo nct6687 > /etc/modules-load.d/bc250-fan.conf
modprobe nct6687 2>/dev/null || true

# 1. Default hardware configs (only created if not already tuned). Stock
#    graphics cores (0x07 = 24 of 40) and no processor overclock (no
#    /etc/bc250-smu-oc.conf): BC-250 Hardware's guided tuning raises them,
#    keeping only what passes its stress tests.
if [[ ! -f /etc/bc250-cu-live-manager.conf ]]; then
    cat > /etc/bc250-cu-live-manager.conf <<'EOF'
# Managed by Mudos BC-250 Hardware Tuning
BC250_WGP_MASKS=0x07,0x07,0x07,0x07
EOF
fi

if [[ ! -f /etc/bc250-fancurve.conf ]]; then
    cat > /etc/bc250-fancurve.conf <<'EOF'
# Managed by Mudos BC-250 Hardware Tuning
PRESET=balanced
CURVE=45:75,55:100,65:135,75:185,82:235,88:255
HYSTERESIS_SEC=15
EMERGENCY_TEMP=88
EOF
fi

# 2. Ensure BC-250 kernel cmdline flags in /etc/default/limine when present
if [[ -f /etc/default/limine ]]; then
    limine_changed=0
    if ! grep -q 'ttm\.pages_limit=' /etc/default/limine; then
        log "appending zswap/ttm parameters to /etc/default/limine"
        sed -i -E 's|^(KERNEL_CMDLINE\[default\]="[^"]*)"|\1 systemd.zram=0 zswap.enabled=1 zswap.max_pool_percent=25 zswap.compressor=lz4 ttm.pages_limit=3670016"|' /etc/default/limine
        limine_changed=1
    fi
    if ! grep -q 'amdgpu\.bc250_cc_write_mode' /etc/default/limine; then
        log "adding BC-250 per-kernel amdgpu parameters to /etc/default/limine"
        printf '\nKERNEL_CMDLINE[linux-cachyos-bc250]+=" amdgpu.bc250_cc_write_mode=3 amdgpu.bc250_tlb_flush_type=0 amdgpu.bc250_flush_by_runlist=3"\n' >> /etc/default/limine
        limine_changed=1
    fi
    # KytyPS5-Native's (MastaG) amdgpu options for its KFD queues: compute scheduling,
    # page-table updates, end-of-frame events. Vulkan games measured the same with them.
    if ! grep -q 'amdgpu\.bc250_gfx_eop_events' /etc/default/limine; then
        log "adding KytyPS5-Native's amdgpu parameters to /etc/default/limine"
        printf '\nKERNEL_CMDLINE[linux-cachyos-bc250]+="%s"\n' " amdgpu.sched_policy=2 amdgpu.vm_update_mode=0 amdgpu.cwsr_enable=0 amdgpu.bc250_gfx_eop_events=2" >> /etc/default/limine
        limine_changed=1
    fi
    if (( limine_changed == 1 )) && command -v limine-update >/dev/null 2>&1; then
        limine-update || true
    fi
fi

# 3. Disable suspend/hibernate (unsupported on BC-250 Cyan Skillfish platform)
mkdir -p /etc/systemd/sleep.conf.d
cat > /etc/systemd/sleep.conf.d/10-mudos-bc250-nosuspend.conf <<'EOF'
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
install -Dm755 "$HERE/bc250-fancurve" /usr/lib/mudos/bc250-fancurve
install -Dm755 "$HERE/bc250-trial-check" /usr/lib/mudos/bc250-trial-check
install -Dm644 "$HERE/bc250-fancurve.service" /etc/systemd/system/bc250-fancurve.service
install -Dm644 "$HERE/bc250-trial-check.service" /etc/systemd/system/bc250-trial-check.service
# Graphics-core unlock (Mudos's own, through umr from [mudos-bc250]) and the
# processor overclock (bc250_smu_oc, vendored: MIT, bc250-collective).
install -Dm755 "$HERE/bc250-cu-apply" /usr/lib/mudos/bc250-cu-apply
install -Dm644 "$HERE/bc250-cu-apply.service" /etc/systemd/system/bc250-cu-apply.service
# Whole beside the old one first: a power cut must not leave it empty.
rm -rf /usr/lib/bc250-smu-oc.new
install -d /usr/lib/bc250-smu-oc.new
cp -r "$HERE/vendor/bc250_smu_oc/." /usr/lib/bc250-smu-oc.new/
find /usr/lib/bc250-smu-oc.new -type f -exec chmod 644 {} +
sync
rm -rf /usr/lib/bc250-smu-oc
mv /usr/lib/bc250-smu-oc.new /usr/lib/bc250-smu-oc
install -Dm644 "$HERE/bc250-smu-oc.service" /etc/systemd/system/bc250-smu-oc.service
# The two spare CPU cores (BC-250 Hardware › Processor cores): the EFI program
# that turns them on before the bootloader, and its Linux side. Nothing is put
# in the boot order until the player asks for it (bc250-cores trial).
install -Dm644 "$HERE/coreunlock/mudos-coreunlock.efi" /usr/lib/mudos/mudos-coreunlock.efi
install -Dm755 "$HERE/bc250-cores" /usr/lib/mudos/bc250-cores
install -Dm644 "$HERE/bc250-cores-confirm.service" /etc/systemd/system/bc250-cores-confirm.service
install -Dm644 "$HERE/bc250-cores-confirm.timer" /etc/systemd/system/bc250-cores-confirm.timer
install -Dm644 "$HERE/99-mudos-bc250-cores.hook" /etc/pacman.d/hooks/99-mudos-bc250-cores.hook
# An entry already in place (an earlier install) gets the new program.
efi=/boot/EFI/mudos/coreunlock.efi
if [[ -f $efi ]] && ! cmp -s /usr/lib/mudos/mudos-coreunlock.efi "$efi"; then
    install -m644 /usr/lib/mudos/mudos-coreunlock.efi "$efi.new"
    sync
    mv -f "$efi.new" "$efi"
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
    sed -i -E -e '/^\[temperature\]/,/^\[/{s|^throttling[[:space:]]*=.*|throttling = 83|; s|^throttling_recovery[[:space:]]*=.*|throttling_recovery = 78|}' "$gov_conf"
fi

# 4. Enable BC-250 tuning services when installed
for svc in bc250-cu-apply.service bc250-smu-oc.service cyan-skillfish-governor-smu.service bc250-fancurve.service ananicy-cpp.service; do
    if systemctl list-unit-files "$svc" >/dev/null 2>&1; then
        systemctl enable "$svc" >/dev/null 2>&1 || true
    fi
done

mkdir -p /etc/mudos
cat > /etc/mudos/gamescope.env <<'EOF'
# Mudos ASRock BC-250 Gamescope session options
MUDOS_GAMESCOPE_EXTRA_ARGS=""
EOF

log "ASRock BC-250 hardware profile configured"
