#!/usr/bin/env bash
# ASRock BC-250 hardware setup (called by install.sh --profile bc250).
# Configures BC-250 kernel parameters, zswap, CU unlock, SMU OC, GPU governor,
# adaptive nct6686 fan curve, and disables unsupported suspend/sleep.
set -euo pipefail

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

# 1. Default safe hardware configs (only created if not already tuned)
if [[ ! -f /etc/bc250-cu-live-manager.conf ]]; then
    cat > /etc/bc250-cu-live-manager.conf <<'EOF'
# Managed by Mudos BC-250 Hardware Tuning
BC250_WGP_MASKS=0x0f,0x0f,0x0f,0x0f
EOF
fi

if [[ ! -f /etc/bc250-smu-oc.conf ]]; then
    cat > /etc/bc250-smu-oc.conf <<'EOF'
# Managed by Mudos BC-250 Hardware Tuning
[overclock]
frequency = 3000
scale = -10
max_temperature = 80
EOF
    chmod 0644 /etc/bc250-smu-oc.conf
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
install -Dm644 "$HERE/bc250-smu-oc-oneshot.conf" /etc/systemd/system/bc250-smu-oc.service.d/10-mudos-oneshot.conf
# The toolkit's copy, if any, is superseded by /usr/lib/mudos/bc250-fancurve.
[[ -f /usr/local/bin/bc250-fancurve ]] && mv -f /usr/local/bin/bc250-fancurve /usr/local/bin/bc250-fancurve.toolkit
systemctl daemon-reload 2>/dev/null || true
systemctl enable bc250-trial-check.service >/dev/null 2>&1 || true

# 4. Enable BC-250 tuning services when installed
for svc in bc250-cu-live-manager.service bc250-smu-oc.service cyan-skillfish-governor-smu.service bc250-fancurve.service ananicy-cpp.service; do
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
