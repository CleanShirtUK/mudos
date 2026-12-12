#!/usr/bin/env bash
# Standard PC hardware setup (called by install.sh --profile pc).
# Auto-detects NVIDIA GPUs to install open kernel modules + DRM modeset;
# AMD & Intel Mesa/Vulkan drivers are already included in builds/pc/packages.x86_64.
set -euo pipefail

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

# Ensure generic AMD/Intel Vulkan userspace packages are installed when running on Arch/CachyOS
if command -v pacman >/dev/null 2>&1; then
    PC_PKGS=(mesa lib32-mesa vulkan-radeon lib32-vulkan-radeon vulkan-intel lib32-vulkan-intel)
    # Detect NVIDIA GPU (PCI vendor 10de)
    if command -v lspci >/dev/null 2>&1 && lspci -nn | grep -iE 'VGA|3D|Display' | grep -qi '10de:' 2>/dev/null; then
        log "NVIDIA GPU detected — adding nvidia-open-dkms & userspace drivers"
        PC_PKGS+=(nvidia-open-dkms nvidia-utils lib32-nvidia-utils)
        mkdir -p /etc/modprobe.d
        printf 'options nvidia_drm modeset=1 fbdev=1\n' > /etc/modprobe.d/mudos-nvidia.conf
    fi
    missing=()
    for p in "${PC_PKGS[@]}"; do
        pacman -Qq "$p" >/dev/null 2>&1 || missing+=("$p")
    done
    if ((${#missing[@]})); then
        log "installing PC graphics packages: ${missing[*]}"
        pacman -S --needed --noconfirm "${missing[@]}" || true
    fi
fi

# Standard PC Gamescope defaults (native display output, no handheld orientation override)
mkdir -p /etc/mudos
cat > /etc/mudos/gamescope.env <<'EOF'
# Mudos Standard PC Gamescope session options
MUDOS_GAMESCOPE_EXTRA_ARGS=""
EOF

log "Standard PC hardware profile configured"
