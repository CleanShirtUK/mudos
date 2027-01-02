#!/usr/bin/env bash
# Install Mudos Desktop (GTK4 unified game launcher + USB Stick Creator) on a
# standard Linux desktop without touching console-only tty1/gamescope services.
#
#   sudo ./desktop/install-desktop.sh          # system-wide (/usr)
#   ./desktop/install-desktop.sh --user        # user-local (~/.local)
#   ./desktop/install-desktop.sh --user --no-tools  # skip downloading store tools
#   sudo ./desktop/install-desktop.sh --no-deps     # skip system package installs
#   ./desktop/install-desktop.sh [--user] --uninstall  # remove it again
set -euo pipefail

SRC=$(cd "$(dirname "$0")/.." && pwd)
USER_MODE=0
TOOLS=1
DEPS_OK=1
UNINSTALL=0
for arg in "$@"; do
    case "$arg" in
        --user) USER_MODE=1 ;;
        --no-tools) TOOLS=0 ;;
        --no-deps) DEPS_OK=0 ;;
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
    if [[ -L "$prefix/bin/aurelia" && "$(readlink "$prefix/bin/aurelia")" == "$lib/bin/aurelia" ]]; then
        rm -f "$prefix/bin/aurelia"
    fi
    if [[ -L "$prefix/bin/xodus-cli" && "$(readlink "$prefix/bin/xodus-cli")" == "$lib/bin/xodus-cli" ]]; then
        rm -f "$prefix/bin/xodus-cli"
    fi
    if [[ -L "$prefix/bin/xodus-service" && "$(readlink "$prefix/bin/xodus-service")" == "$lib/bin/xodus-service" ]]; then
        rm -f "$prefix/bin/xodus-service"
    fi
    rm -f "$apps/$APP_ID.desktop" "$apps/$APP_ID.UsbCreator.desktop" \
          "$apps/mudos-desktop.desktop" "$apps/mudos-usb-creator.desktop"
    rm -rf "$lib/daemon" "$lib/desktop" "$lib/mako-render" "$prefix/share/mudos/recipes" \
           "$prefix/share/mako-render"
    rm -f "$prefix/share/vulkan/implicit_layer.d/VkLayer_MAKO_render.json" \
          "$prefix/share/vulkan/implicit_layer.d/VkLayer_MAKO_spatial_scaling.json"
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
    if command -v pacman >/dev/null 2>&1; then
        local desktop_pkgs=(
            python-gobject gtk4 libadwaita webkitgtk-6.0
            python-cryptography python-yaml python-websockets
            gamescope qrencode umu-launcher mangohud lib32-mangohud
            flatpak retroarch rclone xorg-server-xvfb xdotool
            curl zstd libarchive
        )
        local opt_pkg
        for opt_pkg in lsfg-vk waydroid; do
            pacman -Si "$opt_pkg" >/dev/null 2>&1 && desktop_pkgs+=("$opt_pkg")
        done
        local missing=() pkg
        for pkg in "${desktop_pkgs[@]}"; do
            pacman -Qq "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
        done
        if ((${#missing[@]})); then
            if [[ $USER_MODE -eq 0 && $EUID -eq 0 && $DEPS_OK -eq 1 ]]; then
                echo "==> Installing system packages: ${missing[*]}"
                pacman -S --needed --noconfirm "${missing[@]}"
            else
                echo "note: optional/recommended packages not installed: ${missing[*]}"
                echo "      sudo pacman -S --needed ${missing[*]}"
            fi
        fi
    elif command -v dnf >/dev/null 2>&1 && [[ $USER_MODE -eq 0 && $EUID -eq 0 && $DEPS_OK -eq 1 ]]; then
        dnf install -y python3-gobject gtk4 libadwaita webkitgtk6.0 \
            python3-cryptography python3-pyyaml python3-websockets \
            gamescope qrencode mangohud flatpak retroarch rclone \
            xorg-x11-server-Xvfb xdotool curl zstd bsdtar || true
    elif command -v apt-get >/dev/null 2>&1 && [[ $USER_MODE -eq 0 && $EUID -eq 0 && $DEPS_OK -eq 1 ]]; then
        DEBIAN_FRONTEND=noninteractive apt-get update && \
        DEBIAN_FRONTEND=noninteractive apt-get install -y \
            python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-webkit-6.0 \
            python3-cryptography python3-yaml python3-websockets \
            gamescope qrencode mangohud flatpak retroarch rclone \
            xvfb xdotool curl zstd libarchive-tools || true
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

install_store_tools() { # prefix lib_dir
    local prefix=$1
    local lib=$2
    local bin="$lib/bin"
    mkdir -p "$bin" "$prefix/bin"

    # Aurelia: lightweight CLI/daemon Steam runtime (QR sign-in, library, achievements).
    # Don't overwrite a pacman-owned /usr/bin/aurelia package.
    if [[ $prefix != /usr ]] || ! pacman -Qo "$prefix/bin/aurelia" >/dev/null 2>&1; then
        local aurelia_stamp
        aurelia_stamp=$(bash "$SRC/builds/common/aurelia/stamp")
        if [[ "$(cat "$bin/aurelia.version" 2>/dev/null)" == "$aurelia_stamp" && -x "$bin/aurelia" ]]; then
            :
        elif [[ -x "$SRC/prebuilt/aurelia" && "$(cat "$SRC/prebuilt/aurelia.version" 2>/dev/null)" == "$aurelia_stamp" ]] &&
             bash "$SRC/builds/common/prebuilt.sh" loads "$SRC/prebuilt/aurelia" >/dev/null 2>&1; then
            echo "==> Installing prebuilt patched Aurelia ($aurelia_stamp)"
            install -Dm755 "$SRC/prebuilt/aurelia" "$bin/aurelia"
            install -Dm644 "$SRC/prebuilt/aurelia.version" "$bin/aurelia.version"
        elif [[ -x "$HOME/.cache/mudos/prebuilt/aurelia-$aurelia_stamp/aurelia" &&
                "$(cat "$HOME/.cache/mudos/prebuilt/aurelia-$aurelia_stamp/aurelia.version" 2>/dev/null)" == "$aurelia_stamp" ]] &&
             bash "$SRC/builds/common/prebuilt.sh" loads "$HOME/.cache/mudos/prebuilt/aurelia-$aurelia_stamp/aurelia" >/dev/null 2>&1; then
            echo "==> Installing cached patched Aurelia ($aurelia_stamp)"
            install -Dm755 "$HOME/.cache/mudos/prebuilt/aurelia-$aurelia_stamp/aurelia" "$bin/aurelia"
            install -Dm644 "$HOME/.cache/mudos/prebuilt/aurelia-$aurelia_stamp/aurelia.version" "$bin/aurelia.version"
        else
            rm -f "$bin/aurelia.version"
            fetch_tool "$bin" aurelia \
                https://github.com/Drackrath/Aurelia/releases/download/v0.5.8/aurelia_linux_x86_64 \
                86fd987f57b95bd9ad3ca3edd4235074e29995483e8597de3e48a5ab6ab53ba9
        fi
        ln -sf "$bin/aurelia" "$prefix/bin/aurelia"
    fi

    fetch_tool "$bin" legendary \
        https://github.com/derrod/legendary/releases/download/0.21.1/legendary_linux_x64 \
        dbed33bbe96031e65858233e4badf0a1d401bb6cb0cc995d1237cf3a0c826a45
    fetch_tool "$bin" gogdl \
        https://github.com/Heroic-Games-Launcher/heroic-gogdl/releases/download/v1.4.1/gogdl_linux_x86_64 \
        685d550ee0ccc509e368da375822a44226206ffe39c5ed1bb8967014aab3dd2c
    fetch_tool "$bin" comet \
        https://github.com/imLinguin/comet/releases/download/v0.4.1/comet-x86_64-unknown-linux-gnu \
        868dd0b510f2c1c63a524b8e0466dd92bb2aecdb697217a690bf9effd04d3a5a
    # Optima: ownership-backed Ubisoft Connect CLI (Demux catalogue & CDN downloads).
    fetch_tool "$bin" optima-cli \
        https://github.com/Starkka15/Optima/releases/download/v0.4.0/optima-cli-linux-x86_64 \
        76b9ccbd15d47a7e4337723c86e9c04fa5e389d9ae51b94d9ac843e9c08aa952
    # Maxima: headless EA app / EA Play CLI (prefer Mudos's patched build when available).
    local maxima_stamp
    maxima_stamp=$(bash "$SRC/builds/common/maxima/stamp")
    if [[ "$(cat "$bin/maxima-cli.version" 2>/dev/null)" == "$maxima_stamp" && -x "$bin/maxima-cli" ]]; then
        :
    elif [[ -x "$SRC/prebuilt/maxima-cli" && "$(cat "$SRC/prebuilt/maxima-cli.version" 2>/dev/null)" == "$maxima_stamp" ]] &&
         bash "$SRC/builds/common/prebuilt.sh" loads "$SRC/prebuilt/maxima-cli" >/dev/null 2>&1; then
        echo "==> Installing prebuilt patched Maxima ($maxima_stamp)"
        install -Dm755 "$SRC/prebuilt/maxima-cli" "$bin/maxima-cli"
        install -Dm644 "$SRC/prebuilt/maxima-cli.version" "$bin/maxima-cli.version"
    elif [[ -x "$HOME/.cache/mudos/prebuilt/maxima-$maxima_stamp/maxima-cli" &&
            "$(cat "$HOME/.cache/mudos/prebuilt/maxima-$maxima_stamp/maxima-cli.version" 2>/dev/null)" == "$maxima_stamp" ]] &&
         bash "$SRC/builds/common/prebuilt.sh" loads "$HOME/.cache/mudos/prebuilt/maxima-$maxima_stamp/maxima-cli" >/dev/null 2>&1; then
        echo "==> Installing cached patched Maxima ($maxima_stamp)"
        install -Dm755 "$HOME/.cache/mudos/prebuilt/maxima-$maxima_stamp/maxima-cli" "$bin/maxima-cli"
        install -Dm644 "$HOME/.cache/mudos/prebuilt/maxima-$maxima_stamp/maxima-cli.version" "$bin/maxima-cli.version"
    else
        rm -f "$bin/maxima-cli.version"
        fetch_tool "$bin" maxima-cli \
            https://github.com/Starkka15/Maxima/releases/download/v0.14.4/maxima-cli-linux-x86_64 \
            46a467cd0ad4d01eb401ec7c6e6ef159865f396c9e631b1388233ed8090e2aaf
    fi
    # Nile: Amazon Games CLI (v1.2.0).
    fetch_tool "$bin" nile \
        https://github.com/imLinguin/nile/releases/download/v1.2.0/nile_linux_x86_64 \
        d73519514df9d52c50c6feec629373cc3a0d9504e087b6c7372a8ca8a95e7bfe
    # Orbis: PS4 .pkg unpacker AppImage (v0.6.0).
    fetch_tool "$bin" orbis \
        https://github.com/Antti/orbis/releases/download/v0.6.0/orbis-cli-0.6.0-linux-x86_64.AppImage \
        698328815d4ffc3395bb4364b65095598c06bef34d900ac4bfe5b30fd77efbdd
    # Butler: itch.io CLI + shared libraries.
    local butler_ver="14520a9ce53420f46d9f79860c166aefe7f7b47a"
    local butler_sha="847dca3f2723541fb44e30664026d8ab7c0a0589f7e1d15b0f021abc09277c1f"
    local butler_dir="$lib/butler"
    if ! { [[ -x "$butler_dir/butler" ]] && [[ "$(cat "$butler_dir/.version" 2>/dev/null)" == "$butler_ver" ]]; }; then
        echo "==> Fetching butler (itch.io)"
        local tmp; tmp=$(mktemp -d)
        curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 \
            -o "$tmp/butler.zip" "https://broth.itch.zone/butler/linux-amd64-head/$butler_ver/archive/default"
        if echo "$butler_sha  $tmp/butler.zip" | sha256sum -c --status; then
            rm -rf "$butler_dir" && mkdir -p "$butler_dir"
            bsdtar -xf "$tmp/butler.zip" -C "$butler_dir"
            chmod 755 "$butler_dir/butler"
            printf '%s\n' "$butler_ver" > "$butler_dir/.version"
            ln -sf "../butler/butler" "$bin/butler"
        else
            echo "error: butler checksum mismatch; not installed" >&2
        fi
        rm -rf "$tmp"
    else
        ln -sf "../butler/butler" "$bin/butler"
    fi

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
    local galaxy_ver="v0.4.1"
    local galaxy_sha="e89e837fb33d11e4757fe4ff46255ea35d95e1ed32750ef804a28bee8ef7de53"
    local galaxy_pin="$galaxy_ver $galaxy_sha"
    local galaxy_stamp="$galaxy.pin"
    if [[ ! -f "$galaxy" || ! -f "$galaxy_stamp" || "$(<"$galaxy_stamp")" != "$galaxy_pin" ]]; then
        echo "==> Fetching comet Galaxy service ($galaxy_ver)"
        local tmp; tmp=$(mktemp -d)
        curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$tmp/d.zip" "https://github.com/imLinguin/comet/releases/download/$galaxy_ver/dummy-service.zip"
        if echo "$galaxy_sha  $tmp/d.zip" | sha256sum -c --status; then
            bsdtar -xf "$tmp/d.zip" -C "$tmp" GalaxyCommunication.exe \
                && install -Dm644 "$tmp/GalaxyCommunication.exe" "$galaxy" \
                && printf '%s\n' "$galaxy_pin" > "$galaxy_stamp"
        else
            echo "error: comet Galaxy service checksum mismatch; not installed" >&2
        fi
        rm -rf "$tmp"
    fi

    local xcli="$bin/xodus-cli" xsvc="$bin/xodus-service"
    local xodus_ver="0.2.16"
    local xodus_sha512="6010c0ffbc3b56768119981a39485af9aa6932e0837e0140f4ce754467f6eecaa09907efeaa8142be1d405108319b14cb8d4d80f67b2b43ee0126feda9a21473"
    local xodus_pin="$xodus_ver $xodus_sha512"
    local xodus_stamp="$bin/.xodus-nexus-backend.pin"
    if [[ ! -x "$xcli" || ! -x "$xsvc" || ! -f "$xodus_stamp" || "$(<"$xodus_stamp")" != "$xodus_pin" ]]; then
        echo "==> Fetching xodus-cli & xodus-service (nexus-backend $xodus_ver)"
        local tmp; tmp=$(mktemp -d)
        local archive="xodus-nexus-backend-$xodus_ver-linux-x86_64"
        curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 -o "$tmp/x.txz" "https://github.com/domsvoboda/nexus-backend/releases/download/backend-v$xodus_ver/$archive.tar.xz"
        if echo "$xodus_sha512  $tmp/x.txz" | sha512sum -c --status; then
            tar -xf "$tmp/x.txz" -C "$tmp" \
                && install -Dm755 "$tmp/$archive/xodus-cli" "$xcli" \
                && install -Dm755 "$tmp/$archive/xodus-service" "$xsvc" \
                && printf '%s\n' "$xodus_pin" > "$xodus_stamp"
        else
            echo "error: xodus nexus-backend checksum mismatch; not installed" >&2
        fi
        rm -rf "$tmp"
    fi
    if [[ $prefix != /usr ]]; then
        ln -sf "$xcli" "$prefix/bin/xodus-cli"
        ln -sf "$xsvc" "$prefix/bin/xodus-service"
    fi

    install_mako "$prefix" "$lib"
}

install_mako() { # prefix lib_dir
    local prefix=$1 lib=$2
    local mako_ver="5.9.0"
    local mako_url="https://github.com/eugeniosegala/MAKO/releases/download/render-v${mako_ver}/mako-renderer-bin-${mako_ver}-1-x86_64.pkg.tar.zst"
    local mako_sha="69ca7532cfc08ffe181a0310ae324d7cbf292c92529749cc525f8284aa7f3d59"

    if [[ $prefix == /usr ]] && command -v pacman >/dev/null 2>&1; then
        if [[ $DEPS_OK -eq 1 && "$(pacman -Q mako-renderer-bin 2>/dev/null | awk '{print $2}')" != "${mako_ver}-1" ]]; then
            echo "==> Installing mako-renderer-bin ${mako_ver}"
            local tmp; tmp=$(mktemp -d)
            if curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 \
                    -o "$tmp/mako-renderer-bin-${mako_ver}-1-x86_64.pkg.tar.zst" "$mako_url" \
               && echo "$mako_sha  $tmp/mako-renderer-bin-${mako_ver}-1-x86_64.pkg.tar.zst" | sha256sum -c --status; then
                pacman -U --noconfirm "$tmp/mako-renderer-bin-${mako_ver}-1-x86_64.pkg.tar.zst" || \
                    echo "warning: could not install mako-renderer-bin ${mako_ver}" >&2
            else
                echo "warning: could not download/verify mako-renderer-bin ${mako_ver}" >&2
            fi
            rm -rf "$tmp"
        fi
        return 0
    fi

    if [[ -f /usr/share/vulkan/implicit_layer.d/VkLayer_MAKO_render.json ]]; then
        return 0
    fi
    local mako_lib="$lib/mako-render"
    local mako_share="$prefix/share/mako-render"
    local layer_dir="$prefix/share/vulkan/implicit_layer.d"
    local stamp="$mako_lib/.version"
    if [[ "$(cat "$stamp" 2>/dev/null)" == "$mako_ver" && -f "$layer_dir/VkLayer_MAKO_render.json" ]]; then
        return 0
    fi
    echo "==> Installing MAKO Renderer ${mako_ver} (user-local)"
    local tmp; tmp=$(mktemp -d)
    local pkg="$tmp/mako.pkg.tar.zst"
    if ! curl -fsSL --retry 3 --retry-all-errors --connect-timeout 30 --speed-limit 1000 --speed-time 60 \
            -o "$pkg" "$mako_url"; then
        echo "warning: could not download MAKO Renderer ${mako_ver}" >&2
        rm -rf "$tmp"
        return 0
    fi
    if ! echo "$mako_sha  $pkg" | sha256sum -c --status; then
        echo "error: mako-renderer-bin checksum mismatch; not installed" >&2
        rm -rf "$tmp"
        return 1
    fi
    mkdir -p "$tmp/x" "$mako_lib" "$layer_dir"
    if command -v bsdtar >/dev/null 2>&1; then
        bsdtar -xf "$pkg" -C "$tmp/x"
    else
        tar --zstd -xf "$pkg" -C "$tmp/x"
    fi
    rm -rf "$mako_lib" "$mako_share"
    mkdir -p "$mako_lib" "$mako_share"
    [[ -d "$tmp/x/usr/lib" ]] && cp -a "$tmp/x/usr/lib/." "$mako_lib/lib/"
    [[ -d "$tmp/x/usr/lib32" ]] && cp -a "$tmp/x/usr/lib32/." "$mako_lib/lib32/"
    [[ -d "$tmp/x/usr/share/mako-render" ]] && cp -a "$tmp/x/usr/share/mako-render/." "$mako_share/"
    [[ -d "$tmp/x/usr/share/vulkan/implicit_layer.d" ]] && cp -a "$tmp/x/usr/share/vulkan/implicit_layer.d/." "$layer_dir/"
    python3 - "$mako_lib" "$mako_share" "$layer_dir" <<'PY'
import json, pathlib, sys
mako_lib, mako_share, layer_dir = map(pathlib.Path, sys.argv[1:4])
manifests = list(layer_dir.glob("*.json"))
vk_dir = mako_share / "vulkan" / "vkbasalt.d"
if vk_dir.is_dir():
    manifests.extend(vk_dir.glob("*.json"))
for mf in manifests:
    try:
        data = json.loads(mf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        continue
    layer = data.get("layer")
    if not isinstance(layer, dict):
        continue
    lib_path = str(layer.get("library_path") or "")
    if not lib_path or lib_path.startswith("/"):
        continue
    arch = str(layer.get("library_arch") or "64")
    base = mako_lib / ("lib32" if arch == "32" else "lib")
    name = pathlib.Path(lib_path).name
    matches = list(base.rglob(name)) if base.is_dir() else []
    if matches:
        layer["library_path"] = str(matches[0])
        mf.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
    printf '%s\n' "$mako_ver" > "$stamp"
    rm -rf "$tmp"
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
    [[ $TOOLS -eq 1 ]] && install_store_tools "$PREFIX" "$LIB"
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
[[ $TOOLS -eq 1 ]] && install_store_tools "$PREFIX" "$LIB"
install_shell "$PREFIX"
install_discord "$PREFIX"
echo "==> Installed Mudos Desktop system-wide (/usr/bin/mudos-desktop)"
