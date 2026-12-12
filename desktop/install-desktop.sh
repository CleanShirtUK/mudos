#!/usr/bin/env bash
# Install Mudos Desktop (GTK4 unified game launcher + USB Stick Creator) on a
# standard Linux desktop without touching console-only tty1/gamescope services.
#
#   sudo ./desktop/install-desktop.sh          # system-wide (/usr)
#   ./desktop/install-desktop.sh --user        # user-local (~/.local)
set -euo pipefail

SRC=$(cd "$(dirname "$0")/.." && pwd)
USER_MODE=0
[[ "${1:-}" == "--user" ]] && USER_MODE=1

if [[ $USER_MODE -eq 1 ]]; then
    PREFIX="$HOME/.local"
    LIB="$PREFIX/lib/mudos"
    mkdir -p "$PREFIX/bin" "$LIB/daemon" "$LIB/desktop" "$PREFIX/share/applications" "$PREFIX/share/mudos"
    rm -rf "$LIB/daemon/mudosd" "$LIB/desktop/mudos_desktop" "$PREFIX/share/mudos/recipes"
    cp -r "$SRC/daemon/mudosd" "$LIB/daemon/mudosd"
    cp -r "$SRC/desktop/mudos_desktop" "$LIB/desktop/mudos_desktop"
    cp -r "$SRC/recipes" "$PREFIX/share/mudos/recipes"
    install -Dm755 "$SRC/desktop/bin/mudos-desktop" "$PREFIX/bin/mudos-desktop"
    install -Dm755 "$SRC/desktop/bin/mudos-usb-writer" "$LIB/mudos-usb-writer"
    install -Dm644 "$SRC/desktop/data/mudos-desktop.desktop" "$PREFIX/share/applications/mudos-desktop.desktop"
    install -Dm644 "$SRC/desktop/data/mudos-usb-creator.desktop" "$PREFIX/share/applications/mudos-usb-creator.desktop"
    echo "==> Installed Mudos Desktop for user $USER under $PREFIX"
    echo "    Run: $PREFIX/bin/mudos-desktop  (or --usb-creator)"
    exit 0
fi

[[ $EUID -eq 0 ]] || { echo "Run with sudo for system-wide install, or pass --user." >&2; exit 1; }
PREFIX=/usr
LIB=$PREFIX/lib/mudos
install -d "$LIB/daemon" "$LIB/desktop" "$PREFIX/share/mudos"
rm -rf "$LIB/daemon/mudosd" "$LIB/desktop/mudos_desktop" "$PREFIX/share/mudos/recipes"
cp -r "$SRC/daemon/mudosd" "$LIB/daemon/"
cp -r "$SRC/desktop/mudos_desktop" "$LIB/desktop/"
cp -r "$SRC/recipes" "$PREFIX/share/mudos/recipes"
find "$LIB" -name __pycache__ -prune -exec rm -rf {} +
install -Dm755 "$SRC/desktop/bin/mudos-desktop" "$PREFIX/bin/mudos-desktop"
install -Dm755 "$SRC/desktop/bin/mudos-usb-writer" "$LIB/mudos-usb-writer"
install -Dm644 "$SRC/desktop/data/mudos-desktop.desktop" "$PREFIX/share/applications/mudos-desktop.desktop"
install -Dm644 "$SRC/desktop/data/mudos-usb-creator.desktop" "$PREFIX/share/applications/mudos-usb-creator.desktop"
install -Dm644 "$SRC/desktop/data/org.mudos.usbwriter.policy" "$PREFIX/share/polkit-1/actions/org.mudos.usbwriter.policy"
echo "==> Installed Mudos Desktop system-wide (/usr/bin/mudos-desktop)"
