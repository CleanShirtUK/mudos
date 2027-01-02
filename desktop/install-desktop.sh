#!/usr/bin/env bash
# Install Mudos Desktop (GTK4 unified game launcher + USB Stick Creator) on a
# standard Linux desktop without touching console-only tty1/gamescope services.
#
#   sudo ./desktop/install-desktop.sh          # system-wide (/usr)
#   ./desktop/install-desktop.sh --user        # user-local (~/.local)
#   ./desktop/install-desktop.sh --user --no-tools  # skip downloading store tools
#   ./desktop/install-desktop.sh [--user] --uninstall  # remove it again
set -euo pipefail

SRC=$(cd "$(dirname "$0")/.." && pwd)
USER_MODE=0
TOOLS=1
UNINSTALL=0
for arg in "$@"; do
    case "$arg" in
        --user) USER_MODE=1 ;;
        --no-tools) TOOLS=0 ;;
        --uninstall) UNINSTALL=1 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

APP_ID=uk.cleanshirt.MudosDesktop
# Desktop entries named after the app id (GNOME and KDE match the window to
# its entry by it), with an absolute Exec: ~/.local/bin is not on every
# session's PATH (P2-41). Older installs' entries are removed.
install_entries() { # prefix
    local prefix=$1 apps="$1/share/applications" name
    mkdir -p "$apps"
    for name in "$APP_ID.desktop" "$APP_ID.UsbCreator.desktop"; do
        sed "s|^Exec=mudos-desktop|Exec=$prefix/bin/mudos-desktop|" "$SRC/desktop/data/$name" > "$apps/$name.tmp"
        chmod 644 "$apps/$name.tmp"
        mv -f "$apps/$name.tmp" "$apps/$name"
    done
    rm -f "$apps/mudos-desktop.desktop" "$apps/mudos-usb-creator.desktop"
    command -v update-desktop-database >/dev/null && update-desktop-database -q "$apps" 2>/dev/null || true
}

# A --user install cannot delete an older system-wide install's entries, and
# under their pre-P2-41 names they do not share its desktop-file ids, so the
# launcher listed Mudos twice. Same-named user entries with Hidden=true mask
# them (XDG: the first data dir holding an id wins). --uninstall removes these.
install_icons() { # prefix
    local prefix=$1 dst="$1/share/icons/hicolor"
    [[ -d "$SRC/desktop/data/icons/hicolor" ]] || return 0
    mkdir -p "$dst"
    cp -r "$SRC/desktop/data/icons/hicolor/." "$dst/"
    command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "$dst" >/dev/null 2>&1 || true
}

mask_legacy_system_entries() { # user apps dir
    local apps=$1 dir name found=0
    IFS=: read -ra dirs <<< "${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
    for name in mudos-desktop.desktop mudos-usb-creator.desktop; do
        for dir in "${dirs[@]}"; do
            [[ -n $dir && -f "$dir/applications/$name" ]] || continue
            printf '[Desktop Entry]\nType=Application\nName=Mudos (older install)\nHidden=true\n' > "$apps/$name"
            found=1
            break
        done
    done
    command -v update-desktop-database >/dev/null && update-desktop-database -q "$apps" 2>/dev/null || true
    if [[ $found -eq 1 ]]; then
        echo "==> Hid an older system-wide Mudos Desktop's launcher entries."
        echo "    To remove that install: sudo $SRC/desktop/install-desktop.sh --uninstall"
    fi
}

uninstall() { # prefix
    local prefix=$1 lib="$1/lib/mudos" apps="$1/share/applications"
    rm -f "$prefix/bin/mudos-desktop" "$prefix/bin/mudos-discord" "$prefix/bin/mudos-shell"
    rm -f "$apps/$APP_ID.desktop" "$apps/$APP_ID.UsbCreator.desktop" \
          "$apps/mudos-desktop.desktop" "$apps/mudos-usb-creator.desktop"
    rm -rf "$lib/daemon" "$lib/desktop" "$prefix/share/mudos/recipes"
    rm -f "$lib/mudos-usb-writer" "$lib/mudos-game-wrapper" "$lib/mudos-with-comet" \
          "$lib/bin/maxima-bootstrap" "$lib/bin/maxima-umu-run" "$lib/libdiscord_partner_sdk.so"
    [[ $prefix == /usr ]] && rm -f "$prefix/share/polkit-1/actions/org.mudos.usbwriter.policy"
    if [[ -d "$prefix/share/icons/hicolor" ]]; then
        find "$prefix/share/icons/hicolor" \( -name "$APP_ID*" -o -name "mudos-usb-creator*" \) -delete
        command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "$prefix/share/icons/hicolor" >/dev/null 2>&1 || true
    fi
    echo "==> Removed Mudos Desktop from $prefix"
    echo "    Kept: the store tools in $lib/bin, and your settings and sign-ins"
    echo "    (~/.config/mudos, ~/.local/share/mudos). Delete those yourself to remove them too."
}

# Mudos Desktop is GTK 4 and libadwaita through PyGObject: without them it
# installed fine and then never opened (P2-41).
preflight() {
    if ! python3 - <<'PY' 2>/dev/null
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: F401
PY
    then
        echo "error: Mudos Desktop needs Python 3 with PyGObject, GTK 4 and libadwaita." >&2
        echo "  Arch:   sudo pacman -S python-gobject gtk4 libadwaita" >&2
        echo "  Fedora: sudo dnf install python3-gobject gtk4 libadwaita" >&2
        echo "  Debian/Ubuntu: sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1" >&2
        exit 1
    fi
    if ! command -v gamescope >/dev/null 2>&1; then
        echo "note: optional package 'gamescope' is not installed (recommended so Big Picture nests games in one window)."
    fi
    if ! command -v aurelia >/dev/null 2>&1; then
        echo "note: optional package 'aurelia-bin' (AUR) is not installed (enables Steam QR sign-in & hybrid achievements)."
    fi
}

fetch_tool() { # dest_dir name url sha256
    local dir=$1 name=$2 url=$3 sum=$4 dest="$1/$2"
    mkdir -p "$dir"
    if [[ -x "$dest" ]] && echo "$sum  $dest" | sha256sum -c --status; then
        return 0
    fi
    echo "==> Fetching $name"
    local tmp; tmp=$(mktemp)
    curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$tmp" "$url"
    if ! echo "$sum  $tmp" | sha256sum -c --status; then
        rm -f "$tmp"
        echo "error: $name checksum mismatch; not installed" >&2
        return 1
    fi
    install -Dm755 "$tmp" "$dest"
    rm -f "$tmp"
}

install_store_tools() { # lib_dir
    local lib=$1
    local bin="$lib/bin"
    fetch_tool "$bin" legendary \
        https://github.com/derrod/legendary/releases/download/0.21.1/legendary_linux_x64 \
        dbed33bbe96031e65858233e4badf0a1d401bb6cb0cc995d1237cf3a0c826a45
    fetch_tool "$bin" gogdl \
        https://github.com/Heroic-Games-Launcher/heroic-gogdl/releases/download/v1.4.1/gogdl_linux_x86_64 \
        685d550ee0ccc509e368da375822a44226206ffe39c5ed1bb8967014aab3dd2c
    fetch_tool "$bin" comet \
        https://github.com/imLinguin/comet/releases/download/v0.4.1/comet-x86_64-unknown-linux-gnu \
        868dd0b510f2c1c63a524b8e0466dd92bb2aecdb697217a690bf9effd04d3a5a
    # Optima: ownership-backed Ubisoft Connect CLI (Demux catalogue & CDN
    # downloads); Maxima: headless EA app CLI (OAuth, CDN downloads, LSX
    # launch). Same pins as install.sh: the USB creator signs in to both too.
    fetch_tool "$bin" optima-cli \
        https://github.com/Starkka15/Optima/releases/download/v0.4.0/optima-cli-linux-x86_64 \
        76b9ccbd15d47a7e4337723c86e9c04fa5e389d9ae51b94d9ac843e9c08aa952
    fetch_tool "$bin" maxima-cli \
        https://github.com/Starkka15/Maxima/releases/download/v0.14.4/maxima-cli-linux-x86_64 \
        46a467cd0ad4d01eb401ec7c6e6ef159865f396c9e631b1388233ed8090e2aaf

    local ludusavi="$bin/ludusavi"
    if ! { [[ -x "$ludusavi" ]] && "$ludusavi" --version 2>/dev/null | grep -q "0.31.0"; }; then
        echo "==> Fetching ludusavi"
        local tmp; tmp=$(mktemp -d)
        curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$tmp/l.tgz" https://github.com/mtkennerly/ludusavi/releases/download/v0.31.0/ludusavi-v0.31.0-linux.tar.gz
        if echo "7322ff45d41eae7ae064a80d8c9ecccc5b8fb6fc090a603a66369cd4b054068d  $tmp/l.tgz" | sha256sum -c --status; then
            tar -xzf "$tmp/l.tgz" -C "$tmp" ludusavi && install -Dm755 "$tmp/ludusavi" "$ludusavi"
        else
            echo "error: ludusavi checksum mismatch; not installed" >&2
        fi
        rm -rf "$tmp"
    fi

    local galaxy="$lib/comet/GalaxyCommunication.exe"
    if [[ ! -f "$galaxy" ]]; then
        echo "==> Fetching comet Galaxy service"
        local tmp; tmp=$(mktemp -d)
        curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$tmp/d.zip" https://github.com/imLinguin/comet/releases/download/v0.4.1/dummy-service.zip
        if echo "e89e837fb33d11e4757fe4ff46255ea35d95e1ed32750ef804a28bee8ef7de53  $tmp/d.zip" | sha256sum -c --status; then
            bsdtar -xf "$tmp/d.zip" -C "$tmp" GalaxyCommunication.exe && install -Dm644 "$tmp/GalaxyCommunication.exe" "$galaxy"
        else
            echo "error: comet Galaxy service checksum mismatch; not installed" >&2
        fi
        rm -rf "$tmp"
    fi

    local xcli="$bin/xodus-cli" xsvc="$bin/xodus-service"
    if [[ ! -x "$xcli" || ! -x "$xsvc" ]]; then
        echo "==> Fetching xodus-cli & xodus-service (nexus-backend 0.2.16)"
        local tmp; tmp=$(mktemp -d)
        curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$tmp/x.txz" https://github.com/domsvoboda/nexus-backend/releases/download/backend-v0.2.16/xodus-nexus-backend-0.2.16-linux-x86_64.tar.xz
        if echo "6010c0ffbc3b56768119981a39485af9aa6932e0837e0140f4ce754467f6eecaa09907efeaa8142be1d405108319b14cb8d4d80f67b2b43ee0126feda9a21473  $tmp/x.txz" | sha512sum -c --status; then
            tar -xf "$tmp/x.txz" -C "$tmp" \
                && install -Dm755 "$tmp/xodus-nexus-backend-0.2.16-linux-x86_64/xodus-cli" "$xcli" \
                && install -Dm755 "$tmp/xodus-nexus-backend-0.2.16-linux-x86_64/xodus-service" "$xsvc"
        else
            echo "error: xodus nexus-backend checksum mismatch; not installed" >&2
        fi
        rm -rf "$tmp"
    fi
}

install_shell() {
    local binary
    for binary in "$SRC/shell/build/mudos-shell" "$SRC/prebuilt/mudos-shell"; do
        if [[ -f "$binary" ]]; then
            install -Dm755 "$binary" "$1/bin/mudos-shell"
            return
        fi
    done
}

# Discord in Friends: the helper built against Discord's Social SDK (Qt Core
# only), with the SDK's library beside it in <prefix>/lib/mudos so nobody
# installs anything else. Skipped, and Discord not offered, when this checkout
# has no SDK (see shell/discord/find-sdk) or no Qt/CMake to build with.
install_discord() {
    local prefix=$1 sdk build
    sdk=$(bash "$SRC/shell/discord/find-sdk")
    if [[ -z $sdk ]]; then
        echo "==> Discord: no Social SDK in this checkout; Discord will not be offered"
        return
    fi
    build=$(mktemp -d)
    if cmake -S "$SRC/shell/discord" -B "$build" -DCMAKE_BUILD_TYPE=Release -DDISCORD_SDK_DIR="$sdk" >/dev/null \
        && cmake --build "$build" >/dev/null; then
        install -Dm755 "$build/mudos-discord" "$prefix/bin/mudos-discord"
        install -Dm755 "$sdk/lib/libdiscord_partner_sdk.so" "$prefix/lib/mudos/libdiscord_partner_sdk.so"
        echo "==> Discord: helper installed"
    else
        echo "warning: could not build the Discord helper (needs cmake and qt6-base); Discord will not be offered" >&2
    fi
    rm -rf "$build"
}

if [[ $UNINSTALL -eq 1 ]]; then
    if [[ $USER_MODE -eq 1 ]]; then
        uninstall "$HOME/.local"
    else
        [[ $EUID -eq 0 ]] || { echo "Run with sudo to remove the system-wide install, or pass --user." >&2; exit 1; }
        uninstall /usr
    fi
    exit 0
fi

preflight

if [[ $USER_MODE -eq 1 ]]; then
    PREFIX="$HOME/.local"
    LIB="$PREFIX/lib/mudos"
    mkdir -p "$PREFIX/bin" "$LIB/daemon" "$LIB/desktop" "$LIB/bin" "$PREFIX/share/applications" "$PREFIX/share/mudos"
    rm -rf "$LIB/daemon/mudosd" "$LIB/desktop/mudos_desktop" "$PREFIX/share/mudos/recipes"
    cp -r "$SRC/daemon/mudosd" "$LIB/daemon/mudosd"
    cp -r "$SRC/desktop/mudos_desktop" "$LIB/desktop/mudos_desktop"
    cp -r "$SRC/recipes" "$PREFIX/share/mudos/recipes"
    install -Dm755 "$SRC/desktop/bin/mudos-desktop" "$PREFIX/bin/mudos-desktop"
    install -Dm755 "$SRC/desktop/bin/mudos-usb-writer" "$LIB/mudos-usb-writer"
    install -Dm755 "$SRC/system/lib/mudos-game-wrapper" "$LIB/mudos-game-wrapper"
    install -Dm755 "$SRC/system/lib/mudos-with-comet" "$LIB/mudos-with-comet"
    install -Dm755 "$SRC/system/lib/mudos-maxima-bootstrap" "$LIB/bin/maxima-bootstrap"   # maxima-cli's launch shim
    install -Dm755 "$SRC/system/lib/mudos-maxima-umu-run" "$LIB/bin/maxima-umu-run"   # its umu-run, without repeat registry imports
    install_entries "$PREFIX"
    install_icons "$PREFIX"
    mask_legacy_system_entries "$PREFIX/share/applications"
    [[ $TOOLS -eq 1 ]] && install_store_tools "$LIB"
    install_shell "$PREFIX"
    install_discord "$PREFIX"
    echo "==> Installed Mudos Desktop for user $USER under $PREFIX"
    echo "    Run: $PREFIX/bin/mudos-desktop  (or --usb-creator)"
    exit 0
fi

[[ $EUID -eq 0 ]] || { echo "Run with sudo for system-wide install, or pass --user." >&2; exit 1; }
PREFIX=/usr
LIB=$PREFIX/lib/mudos
install -d "$LIB/daemon" "$LIB/desktop" "$LIB/bin" "$PREFIX/share/mudos"
rm -rf "$LIB/daemon/mudosd" "$LIB/desktop/mudos_desktop" "$PREFIX/share/mudos/recipes"
cp -r "$SRC/daemon/mudosd" "$LIB/daemon/"
cp -r "$SRC/desktop/mudos_desktop" "$LIB/desktop/"
cp -r "$SRC/recipes" "$PREFIX/share/mudos/recipes"
find "$LIB" -name __pycache__ -prune -exec rm -rf {} +
install -Dm755 "$SRC/desktop/bin/mudos-desktop" "$PREFIX/bin/mudos-desktop"
install -Dm755 "$SRC/desktop/bin/mudos-usb-writer" "$LIB/mudos-usb-writer"
install -Dm755 "$SRC/system/lib/mudos-game-wrapper" "$LIB/mudos-game-wrapper"
install -Dm755 "$SRC/system/lib/mudos-with-comet" "$LIB/mudos-with-comet"
install -Dm755 "$SRC/system/lib/mudos-maxima-bootstrap" "$LIB/bin/maxima-bootstrap"   # maxima-cli's launch shim
install -Dm755 "$SRC/system/lib/mudos-maxima-umu-run" "$LIB/bin/maxima-umu-run"   # its umu-run, without repeat registry imports
install_entries "$PREFIX"
install_icons "$PREFIX"
install -Dm644 "$SRC/desktop/data/org.mudos.usbwriter.policy" "$PREFIX/share/polkit-1/actions/org.mudos.usbwriter.policy"
[[ $TOOLS -eq 1 ]] && install_store_tools "$LIB"
install_shell "$PREFIX"
install_discord "$PREFIX"
echo "==> Installed Mudos Desktop system-wide (/usr/bin/mudos-desktop)"
