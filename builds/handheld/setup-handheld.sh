#!/usr/bin/env bash
# Steam Deck / Handheld hardware setup (called by install.sh --profile handheld).
# Configures Jupiter/Galileo display orientation & refresh rate, touch gestures,
# InputPlumber (prevents Lizard Mode), scx_lavd scheduler, fan daemon, and sleep on Power.
set -euo pipefail

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

board=$(cat /sys/class/dmi/id/board_name 2>/dev/null || true)
prod=$(cat /sys/class/dmi/id/product_name 2>/dev/null || true)

# Steam Deck LCD ("Jupiter") uses a portrait 800x1280 panel rotated left at 60 Hz;
# Steam Deck OLED ("Galileo") uses a native landscape 1280x800 panel at 90 Hz.
IS_OLED=0
if [[ "$board" == *Galileo* || "$prod" == *Galileo* ]]; then
    IS_OLED=1
fi

mkdir -p /etc/mudos
if [[ $IS_OLED -eq 1 ]]; then
    log "detected Steam Deck OLED (Galileo) — 1280x800@90Hz + native DRM panel orientation & touch passthrough"
    cat > /etc/mudos/gamescope.env <<'EOF'
# Mudos Handheld (Steam Deck OLED / Galileo) Gamescope flags
MUDOS_GAMESCOPE_EXTRA_ARGS="-W 1280 -H 800 -w 1280 -h 800 -r 90 --default-touch-mode 4"
EOF
else
    log "configuring Steam Deck LCD (Jupiter) / generic handheld — 1280x800@60Hz + native DRM panel orientation & touch passthrough"
    cat > /etc/mudos/gamescope.env <<'EOF'
# Mudos Handheld (Steam Deck LCD / Jupiter) Gamescope flags
MUDOS_GAMESCOPE_EXTRA_ARGS="-W 1280 -H 800 -w 1280 -h 800 -r 60 --default-touch-mode 4"
EOF
fi

# 1. InputPlumber: critical on non-SteamOS to claim Steam Deck HID controller cleanly
#    and prevent broken Lizard Mode fallback.
if systemctl list-unit-files inputplumber.service >/dev/null 2>&1; then
    log "enabling InputPlumber controller service"
    systemctl enable inputplumber.service >/dev/null 2>&1 || true
fi

# 2. scx_lavd low-latency handheld scheduler (via scx_loader if available)
if [[ -d /etc/scx_loader ]] || systemctl list-unit-files scx_loader.service >/dev/null 2>&1; then
    mkdir -p /etc/scx_loader
    cat > /etc/scx_loader/config.toml <<'EOF'
default_sched = "scx_lavd"
default_mode = "Gaming"
EOF
    systemctl enable scx_loader.service >/dev/null 2>&1 || true
fi

# 3. Fan control daemon (jupiter-fan-control for LCD, sephiroth for OLED if installed)
if [[ $IS_OLED -eq 1 ]] && systemctl list-unit-files sephiroth.service >/dev/null 2>&1; then
    systemctl enable sephiroth.service >/dev/null 2>&1 || true
elif systemctl list-unit-files jupiter-fan-control.service >/dev/null 2>&1; then
    systemctl enable jupiter-fan-control.service >/dev/null 2>&1 || true
fi

# 4. Sleep like a handheld: a press of Power sleeps (a long press still powers
#    off), and a running game is frozen before sleep and thawed after (see
#    mudos-handheld-sleep). The kernel's own sleep state is kept: the Deck LCD
#    reports "deep" (S3), newer handhelds s2idle (S0ix); both are fast.
rm -f /etc/systemd/sleep.conf.d/10-mudos-bc250-nosuspend.conf
install -Dm644 /dev/stdin /etc/systemd/logind.conf.d/10-mudos-handheld-power.conf <<'CONF'
# Mudos Handheld: Power sleeps; hold Power to switch off.
[Login]
HandlePowerKey=suspend
HandlePowerKeyLongPress=poweroff
HandleSuspendKey=suspend
CONF
install -Dm755 "$(dirname "$0")/mudos-handheld-sleep" /usr/lib/systemd/system-sleep/mudos-handheld-sleep

log "Handheld (Steam Deck) hardware profile configured"
