# Mudos Desktop

Mudos Desktop is the GTK 4 / libadwaita companion for an existing Linux desktop. It offers the unified launcher and a standalone or embedded USB Stick Creator. It shares `mudosd`, provider modules and recipes with the console, using desktop-mode behaviour for native Steam handoff and desktop-specific dependencies.

## Architecture

- `bin/mudos-desktop` is the Python entry point. `mudos_desktop/app.py` owns the `Adw.Application`, welcome mode choice, onboarding and launcher/USB windows.
- `mudos_desktop/daemon.py` implements the threaded Unix-socket JSON-RPC client and spawns `mudosd` in desktop mode when needed. GTK receives connection and notification callbacks. Console and desktop daemon socket names differ.
- `mudos_desktop/onboarding.py` handles accounts, dependency guidance and optional keys. `launcher/window.py` implements the game browser, actions, settings and embedded USB view. `deps.py` checks host packages and supplies distro-specific guidance.
- `usb_creator/releases.py` selects `pc`, `handheld` or `bc250` release images from GitHub Releases, filters Main/Dev releases and validates the image's SHA-256. `usb_creator/disks.py` enumerates removable drives and excludes system/internal disks.
- `usb_creator/view.py` implements the creator steps, optional setup seed, local ISO selection, progress and cancellation. `bin/mudos-usb-writer` performs the privileged drive write and seed partition creation. It validates the target and streams progress to the caller.

## Installation

Use the dedicated installer on a supported Linux desktop from the checkout root:

```sh
./desktop/install-desktop.sh --user
~/.local/bin/mudos-desktop
```

For a system-wide install, run `sudo ./desktop/install-desktop.sh`. `--no-tools` skips downloading pinned store tools. With prerequisites installed, the entry point can also be run directly from the source (`desktop/bin/mudos-desktop`). Use `--usb-creator` or `--launcher` to select a mode. The desktop installer copies the daemon, recipes and app, installs helpers, downloads verified store tools and builds the optional Discord Social SDK helper if available.

## USB Stick Creator and `MUDOS-SEED`

The creator offers release-channel and hardware profile selection, verified release-image downloads or a user-supplied ISO, then an explicitly confirmed removable-device write. The optional seed exports portable keys (IGDB/SteamGridDB, RomM, RetroAchievements), Home Saves server information, Wi-Fi and console defaults into `mudos-seed.json`. It can import settings from the desktop or export only the JSON. Store OAuth sessions remain device-specific.

The writer adds a `MUDOS-SEED` partition to the flashed USB. `builds/common/mudos-seed-apply` consumes the seed during console startup and passes it to the shared seed import logic in `daemon/mudosd/seed.py`.

Treat seed files as sensitive because they can contain Wi-Fi and service credentials. The player-facing instructions are in the [installation guide](../docs-site/getting-started/install.md).
