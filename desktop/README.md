# Mudos Desktop

Mudos Desktop is the GTK 4 / libadwaita companion for an existing Linux desktop. It offers the unified launcher and a standalone or embedded USB Stick Creator. It shares `mudosd`, provider modules and recipes with the console, using desktop-mode behaviour for native Steam handoff and desktop-specific dependencies.

## Architecture

- `bin/mudos-desktop` is the Python entry point. `mudos_desktop/app.py` owns the `Adw.Application`, welcome mode choice, onboarding and launcher/USB windows.
- `mudos_desktop/daemon.py` implements the threaded Unix-socket JSON-RPC client and spawns `mudosd` in desktop mode when needed. GTK receives connection and notification callbacks. Console and desktop daemon socket names differ.
- `mudos_desktop/onboarding.py` handles accounts, dependency guidance and optional keys. `launcher/window.py` implements the game browser, actions, settings and embedded USB view. `deps.py` checks host packages and supplies distro-specific guidance.
- `usb_creator/releases.py` selects `pc`, `handheld` or `bc250` release images from GitHub Releases, filters Main/Dev releases and validates the image's SHA-256. `usb_creator/disks.py` enumerates removable drives and excludes system/internal disks.
- `usb_creator/view.py` implements the creator steps, optional setup seed, local ISO selection, progress and cancellation. `usb_creator/accounts.py` owns account staging and PIN bundle creation, and `usb_creator/seed_rows.py` maps social account state and device-handoff messages into the UI. `bin/mudos-usb-writer` performs the privileged drive write and seed partition creation. It validates the target and streams progress to the caller.

## Installation

Use the dedicated installer on a supported Linux desktop from the checkout root:

```sh
./desktop/install-desktop.sh --user
~/.local/bin/mudos-desktop
```

For a system-wide install, run `sudo ./desktop/install-desktop.sh`. `--no-tools` skips downloading pinned store tools. With prerequisites installed, the entry point can also be run directly from the source (`desktop/bin/mudos-desktop`). Use `--usb-creator` or `--launcher` to select a mode. The desktop installer copies the daemon, recipes and app, installs helpers, downloads verified store tools and builds the optional Discord Social SDK helper if available.

## USB Stick Creator and `MUDOS-SEED`

**Mudos Desktop on Linux is the recommended way to create a Mudos OS installer USB** for the PC, handheld or BC-250 builds. The creator offers release-channel and hardware profile selection, verified release-image downloads or a user-supplied ISO, then an explicitly confirmed removable-device write. Under **2. Pre-Seed Keys & Setup Info (Optional)**, it prepares portable keys (IGDB/SteamGridDB, RomM, RetroAchievements), Home Saves server information, Wi-Fi, time zone and console defaults including theme. When connected to the Desktop daemon it can import settings, and it can export the JSON separately. Manual ISO flashing with balenaEtcher, Rufus or `dd` on the appropriate host remains supported, with Wi-Fi and accounts set up on the console.

### Accounts to pre-seed

**3. Accounts to Pre-Seed (Optional)** offers **Pre-seed my accounts**, **Console PIN**, **One-time stick** (enabled by default), and sign-in rows for Epic Games, GOG, EA, Ubisoft, Battle.net, Xbox / Game Pass, Discord and Fluxer. **Also sign in to launcher runtimes** additionally offers Ubisoft Connect and Battle.net runtime sign-ins, installing each Windows client into the staging area first. On the console, the player unlocks the accounts with one PIN and completes the two Steam Guard QR approvals in a single Steam setup step.

`StagingAccounts` in `mudos_desktop/usb_creator/accounts.py` starts a separate desktop-mode `DaemonClient` with its own socket in `$XDG_CACHE_HOME/mudos/usb-staging` (default `~/.cache/mudos/usb-staging`). Its `MUDOS_HOME`, `HOME` and XDG directories point into this mode-0700 staging home. Separate sign-ins avoid OAuth refresh-token rotation collisions with the desktop's own accounts. Ubisoft Connect's remember-me token is single-use, so a staged runtime session must be transferred without starting the staging client again. Proton and umu downloads can be shared via symlinks. Xbox is the exception to home isolation because Xodus uses the system Secret Service keyring, and the complete four-item set can work on both machines.

Discord and Fluxer sign-in rows use `social.signIn` on the staging daemon, followed by browser approval of the device code. `seed_rows.py` derives visibility, subtitle and button state from `social.overview`. Fluxer supports **Sign Out** in the staging area too.

When building the stick, `collect()` stops the staging daemon to prevent refresh races, then uses `mudosd.seed_accounts.collect_accounts()` to collect its allow-listed credential files and optional runtime data. `mudosd.seed.split_seed()` moves metadata, RomM, RetroAchievements and Home Saves settings into the encrypted payload. `seed_accounts.new_pin()` generates the six-digit PIN and `encrypt_bundle()` derives a 256-bit key with salted scrypt (`N=2^17`, `r=8`, `p=1`) and encrypts with AES-256-GCM using a random nonce and the header as associated data.

`bin/mudos-usb-writer` writes `mudos-seed.json` and, when requested, `mudos-accounts.enc` to the FAT32 `MUDOS-SEED` partition. The JSON holds the readable Wi-Fi details (including password), time zone, appearance and defaults, and `accountsOneTime` tells the live installer whether to remove the encrypted file after copying it. With account pre-seeding disabled, settings and keys travel in plaintext JSON. Once the bundle has been successfully written, the creator removes the staging home and displays the PIN again. The shared Xbox keyring is outside that home. See [build and installer handoff](../builds/README.md#usb-seed-handoff) and [seed security](../docs-site/recovery/faq.md#how-does-the-usb-seed-protect-my-accounts).

### Desktop RC1 fixes

- `mudos_desktop/dialogs.py` sends the RomM `code` field by ID and offers **Address at home (optional, e.g. http://192.168.0.10:8080)** through `localUrl`. Epic/GOG embedded OAuth supports related WebKit SSO pop-up views, and **Open in External Browser Instead** opens the manual paste-and-**Complete Sign-In** flow. Embedded Xbox sign-in suppresses WebAuthn at document start (including subframes), allowing password, code or Authenticator alternatives.
- `mudos_desktop/onboarding.py` includes Xbox / Game Pass and listens to `social.changed` and `signin.failed` for Discord, showing the device code while browser approval is pending.
- `launcher/detail.py` queries `steamDesktop.hasWorkshop` for installed Steam games. `providers/steam_desktop.py` caches Steam store category 30 results, hides **Steam Workshop** when the game has no Workshop, and allows the action if the answer is unknown. Supported **Mods** remains a separate action. For cold starts, `steamDesktop.openWorkshop` resends the Workshop URL once native or Flatpak Steam is running and has settled.
- `usb_creator/view.py` reports dismissed or refused `pkexec` authorization, including the possible temporary account lock after several wrong passwords. Local ISO build errors reach the GTK idle callback with the error text captured before the exception goes out of scope, restoring the creation controls.
