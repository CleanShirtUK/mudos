# Mudos architecture

Mudos turns a Linux box (reference hardware: ASRock BC250, CachyOS) into a games
console. The console is operated with a game controller. Our launcher owns the
normal console experience, including guided account sign-ins and interactions
with provider runtime windows where required. The companion Mudos Desktop can
prepare a new console's credentials and settings from an existing Linux PC.

## Product rules

1. **Controller only.** Every flow, including first run, Wi-Fi, account sign-in,
   installing, updating and fixing problems, works with a gamepad. Text entry uses
   the built-in on-screen keyboard. A phone may be offered as a *convenience*
   (scan a QR code), never as a requirement, except where the provider itself
   only offers that (the console's Steam setup uses Steam Guard QR approvals).
2. **Providers are equal.** Steam, Epic, GOG, emulated systems and ports are all
   providers implementing the same interface. Mudos owns library and game
   navigation. Where games require a vendor runtime, Mudos manages its setup
   and launch, including Valve's background Steam client for DRM games and
   publisher-specific Windows clients.
3. **Credentials once per required account or runtime.** Tokens are stored by the
   provider backend and refreshed silently. Failure to refresh surfaces as a
   sign-in action for the provider or runtime. Steam requires independent
   library and DRM approvals. Supported store and social sessions can be
   prepared on the USB creator before console setup.
4. **Games launch from our UI**, directly, with Proton/Wine (via umu) where needed.
5. **The console must not lose the player.** The Guide button always works,
   a game can always be closed, and a broken component degrades instead of
   blocking the session.

## Processes

```text
systemd (system)
├─ inputplumber.service (patched)                     takes every controller
├─ mudos-inputd.service  User=mudos-input (Rust)      input engine: reads the
│                                                     pads, makes games' pads
└─ mudos-session.service  User=mudos  PAMName=mudos-session  TTY=tty1
   └─ gamescope -e  ──────────────────────────────── one compositor, always
      └─ mudos-shell (C++/Qt Quick)                   UI, input, window focus
systemd --user (mudos)
├─ mudosd.service (Python, asyncio)                   library, providers, jobs,
│                                                     launch, system settings,
│                                                     companion web
└─ mudos-game-<id>.scope (transient, per launch)      the running game
```

* **mudos-shell** owns everything the player sees and touches: the UI, gamepad
  input (from the input engine, or SDL3 without it), the on-screen keyboard, the Guide overlay (a second window
  tagged `STEAM_OVERLAY`) and gamescope focus (`GAMESCOPECTRL_BASELAYER_APPID`).
  It holds no business logic.
* **mudosd** owns state and side effects. One process, one event loop, one
  SQLite database. It never draws UI.
* **Games** run in a transient systemd scope, with additional units (including
  Flatpaks started by wrappers) tracked throughout the game. The Guide can
  freeze/thaw via the cgroup freezer; teardown thaws before stopping and
  the next console launch cleans up any leftover game units.

There is no root daemon (InputPlumber is a stock system service; the input
engine runs as its own user). Privileged actions go through existing system services
(NetworkManager, BlueZ, logind) using polkit rules scoped to the `mudos` user,
plus narrowly allow-listed system units (`mudos-update.service`, `mudos-helper@<action>`).

## Updates

System › Console › Updates is one flow for everything that updates (`daemon/mudosd/updates.py`).
It checks a few minutes after start, every six hours, and when asked.

- **By themselves, when no game is running** (Downloads jobs): store games
  through each store's own updater (Aurelia `update`, legendary `update`,
  gogdl `update`), ports from their project's releases, the player's Flatpaks
  and runtimes (`flatpak update --user`), and a newer GE-Proton when the
  console already uses GE-Proton. Found during a game, they wait until it ends.
- **When the player asks** (*Update Mudos*): the system, by root, in
  `mudos-update.service` (`system/lib/mudos-update apply`). It takes a Snapper
  snapshot, runs `pacman -Syu`, and installs the newest Mudos release on the
  channel in `/etc/mudos/update.conf`: `main` (full releases, the default) or
  `dev` (pre-releases too; images built from `dev` start there). The release's
  source replaces `/opt/mudos` (keeping `third_party/` and `shell/build/`) and
  its `install.sh` runs, which also brings that release's pinned store tools.
  If `install.sh` fails, the old source goes back. A commit already ahead of
  the release (`compare` says *behind*) is never downgraded. Progress goes to
  `/run/mudos/update.json`. When a kernel, driver or similar package changed,
  the page asks for a restart; when only Mudos changed, a session restart is enough.
- `mudos-update check` (no root) says what an update would bring: the release
  (GitHub Releases API, falling back to `releases.atom` + direct
  `mudos-release.json` on HTTP `403`/`429` rate limits while preserving
  downgrade protection and SSH signature verification) and the packages
  (`checkupdates`). Prebuilt signed `x86_64` bundles allow consoles to apply
  updates without rebuilding unchanged shell/tooling binaries, presented under
  an uninterruptible full-screen `UpdateScreen` overlay.
- **RC channels:** `main` accepts full releases (and `-rc` pre-releases before
  the first stable release or while already on an RC); `dev` accepts `-dev`,
  `-rc` and stable releases, sorted by publication time then numeric version
  (`-dev` < `-rc` < stable).

## Starting up and recovery

One picture from power-on to home. Limine starts its default entry at once
and shows nothing (`timeout: 0`, `quiet: yes`). Plymouth's `mudos` theme draws
the boot splash from the first kernel frame. `mudos-session` stops Plymouth
through `mudos-helper@splash` with `--retain-splash`, just before gamescope
starts. Plymouth's own quit, which would blank the screen, is a `Conflicts=` of
the session. Gamescope puts nothing on screen until the shell's first frame.
That frame is `BootSplash.qml`, the same picture: the logo at 11% of the
screen's height, on `#0b0d12`. The logo is `shell/assets/boot-logo.png`, and
install.sh copies it into the Plymouth theme and rebuilds the initramfs with
`limine-mkinitcpio`. The splash holds while home is built behind it. It lets
go once the network is up and every provider's first pass has finished, with
sign-in checked and library read, and at most after 30 s. Then it fades into
home.

Recovery is a controller menu, `RecoveryMenu.qml`, and does not use the theme.
It shows in four cases:

- **Requested:** System › Power › Restart to recovery writes `recovery-next`.
- **Held:** View + Menu was held for a second at the splash.
- **Unfinished:** the last start never reached home. The session writes
  `~/.local/state/mudos/boot-pending` with the boot id, and the splash removes
  it.
- **Update:** after a kernel update the pacman hook runs
  `mudos-helper arm-trial`. That sets Limine's one-shot entry to the kernel
  that starts normally, and `default_entry` in limine.conf to the other one
  (the standard kernel on a BC-250, the long-term kernel elsewhere; Limine
  ignores `bootctl set-default` where limine.conf names a default). If the new
  kernel reaches home, `trial-ok` puts the default back. If it does not, the
  next start uses the other kernel and shows recovery.

If the session keeps failing, `mudos-recovery.service` runs
`mudos-shell --recovery` straight on KMS (eglfs). If that fails too, tty2
gets a text console.

From the menu, the player can:

- start any kernel or btrfs snapshot Limine lists, once, through its one-shot
  entry
- show Limine's own menu once (keyboard)
- reset the theme
- restart the console
- open the text console on tty2

Root's part is `mudos-helper`, which the console user may start only as
`mudos-helper@<action>.service` (polkit). It knows a fixed set of actions.

## Account preparation and onboarding

Mudos Desktop on Linux is the recommended USB creator. Its `StagingAccounts`
starts a separate `DaemonClient` and desktop-mode daemon with an isolated
home and provider configuration for the stick. This avoids sharing rotating
OAuth refresh tokens with normal Desktop accounts, and avoids consuming the
single-use Ubisoft Connect remember-me token on the staging machine after
export. The Xodus four-item Secret Service keyring is shared at the host
level. The Desktop UI chooses which accounts to stage and generates the PIN;
the shared daemon module `seed_accounts.py` defines the allowed credential
files and implements the bundle format.

The FAT32 `MUDOS-SEED` partition carries `mudos-seed.json` and optionally
`mudos-accounts.enc`. With account seeding, store/social tokens and API keys,
RomM, RetroAchievements and Home Saves credentials travel in the second file,
encrypted using the six-digit PIN (scrypt and AES-256-GCM). Wi-Fi credentials,
time zone and appearance remain readable for unattended setup. The live
installer copies both files privately, and **One-time stick** requests
removal of the encrypted bundle from the USB after copy. The first-boot
applier moves that bundle into the console user's config with mode 0600.
`SeedService` exposes `seed.status`, `seed.unlockAccounts` and
`seed.discardAccounts`; it performs rate-limited decryption and imports
credentials to provider-specific destinations, deleting the bundle after
application. Social sessions are reloaded/refreshed on unlock. Optional
Battle.net and Ubisoft runtime data is stashed until the relevant Wine
prefix can safely be patched.

The shell owns the step sequence and input. `OnboardingPage.qml` asks for the
PIN immediately after Welcome if a bundle is present. A single **Steam** step
follows when Steam is available, explaining both independent Steam Guard
approvals, and `SignInPage.qml` displays the codes consecutively. Code 1 signs
in Aurelia for library access and downloads. Code 2 is a SteamClient-platform
QR session requested by `steam_qr.py` on the daemon, which writes Valve's
Linux client login files and bootstraps the runtime in the background. The
shell can move on after approval, or skip the runtime or Steam entirely.
The remaining Accounts step lets the player connect any missing accounts;
heavy Wine runtime sign-ins are deferred to first play or System › Accounts and saves › Accounts.
See [Desktop USB Creator](../desktop/README.md#usb-stick-creator-and-mudos-seed),
[daemon account handling](../daemon/README.md#account-seeding-and-sign-in) and
[shell onboarding](../shell/README.md#onboarding-and-account-input).

## First setup: the library build

Nothing costly runs during onboarding: the daemon starts with the library
*held* (`Library.hold()`, console mode, `library_built` not set), so a
sign-in only updates the account state, and no catalogue, artwork or
compatibility pass starts. `system.finishOnboarding` starts `library.build()`:
every store's catalogue, then artwork and details, then compatibility, with
`library.setup` progress for **LibrarySetupPage** ("Setting up your library").
While it runs the library is *quiet*: no `library.changed` per batch; the shell
gets one `library.reset` and loads the whole list once. Once the stores are
read, Start leaves the screen (`library.setupContinue`): the artwork carries on
with ordinary notifications. A restart part-way through starts the build again
(and the shell shows the page again); consoles set up before this count as
built.

The shell coalesces bursts anyway: `GameModel` bumps its revision at most twice
a second, and each `GameFilter` signals once per event-loop pass, not once per
row. (A RomM library of 3,234 games once arrived as 3,234 row signals per
shelf, re-running every shelf's bindings each time; the shell reached 12.7 GiB
and was killed.)

## IPC

The shell talks to mudosd over a Unix socket (`$XDG_RUNTIME_DIR/mudos.sock`) using
newline-delimited JSON-RPC 2.0:

* requests: `library.list`, `game.launch`, `job.install`, `provider.signIn`, ...
* notifications (push, never polled): `library.changed`, `job.progress`,
  `game.state`, `provider.state`, `system.state`, ...

One protocol, testable with `socat`, no HTTP bridge and no polling timers.

## Data layout (user `mudos`)

```text
~/Games/
  Inbox/                      drop zone (companion web, USB import)
  roms/<system>/              ROMs, organised by Mudos
  bios/                       emulator firmware
  ports/<recipe>/             installed ports and recompilations
  epic/  gog/  steam/         provider install roots
  prefixes/<provider>-<id>/   Wine prefixes
~/.local/share/mudos/
  library.db                  catalogue, play history, settings
  artwork/                    cached artwork
  themes/<id>/                the player's own themes (see docs/themes/README.md)
~/.config/mudos/providers/<id>/   provider backend config and tokens (0700)
```

## Providers

Every provider implements one interface (`mudosd/providers/base.py`):

| capability   | Steam      | Epic          | GOG            | Emulation          | Ports                 |
|--------------|------------|---------------|----------------|--------------------|-----------------------|
| sign in      | Aurelia QR + Valve runtime QR (DRM) | Legendary auth code | gogdl auth code | n/a       | n/a                   |
| library      | `aurelia list` | `legendary list` | GOG API        | ROM scan + hash ID | recipe catalogue      |
| install      | `aurelia install` | `legendary install` | `gogdl download` | file import | recipe (GitHub/Flathub) |
| launch       | `aurelia play` | legendary + umu | goggame playTask + umu | emulator recipe | recipe |
| artwork      | Steam CDN  | Epic keyImages | GOG API       | libretro thumbnails | recipe              |

Sign-in for Epic and GOG happens in a controller-driven web view inside the
shell (spatial navigation + on-screen keyboard); the shell intercepts the
redirect carrying the authorisation code, so the player never copies anything.
The same flow is offered on a phone via QR code for people who prefer it.

Emulators and ports are described by **recipes** (`recipes/*.toml`): where the
binary comes from (Flathub or a pinned GitHub release), which user files it
needs (with hashes), where to put them, and how to launch it fullscreen with a
controller. Adding a port is adding a recipe, not code.

## Input

* Controllers belong to the input engine, `mudos-inputd` (a Rust system
  service, `inputd/`, design in `docs/input-engine.md`). InputPlumber (with
  Mudos's patches, `builds/common/inputplumber/`) takes every pad and hides its
  raw nodes. The engine reads each one's full state (buttons, sticks, triggers,
  paddles, trackpads, gyro) from InputPlumber's unified gamepad, which only it
  may open.
* Games receive a virtual Xbox 360 pad per player from the engine, never the
  controller itself: no app reads a pad's raw HID (`71-mudos-input.rules`).
* The shell reads the pads from the engine's socket, and tells it the mode:
  **game** while a game is in front with nothing over it, **shell** whenever the
  on-screen keyboard, keyboard-and-mouse mode or a menu is up. In shell mode the
  game's pad sits at rest, so nothing typed on the keyboard reaches a game or
  its launcher. Guide and Quick Access never reach a game.
* Without the engine (not installed, stopped, or the shell is a preview) the
  shell reads gamepads with SDL3 as before, skipping the engine's own pads.
* Guide button: the shell opens the overlay and (by default) freezes the game's
  cgroup, so the game does not also act on overlay navigation; closing the
  overlay thaws it.

## Look

The shell's look is data: themes (`docs/themes/README.md`). `Themes` (C++)
finds them, lays the chosen one over the built-in default and checks every
value; `Theme.qml` turns that into named properties. Screens draw materials
only through `Glass`, `Gel`, `FocusRing`, `Backdrop` and `GameArt`. Artwork
loads through the multi-threaded C++ `ArtProvider` (`image://art/<url>` in
`shell/src/artprovider.{h,cpp}`): dedicated HTTP/2 fetcher with deduplication
and cancel-abort, 4–8 decode/scale worker threads, a 512 MiB pre-scaled
JPEG/WebP disk cache (`art-thumbs/`), 7-day persistent 404 caching, and
SteamGridDB `/thumb/<hash>.jpg` fast-path with `/grid/` fallback.

## Remote files, accounts, and terminal

mudosd serves a companion web app on the LAN (port 8090, RFC1918/link-local/loopback only). Pairing is by a one-time code shown on the TV (also as a QR code). Once paired, the browser can:

- **Send files** to `~/Games/Inbox` with explicit type/system selection for automatic ROM/BIOS/mod sorting.
- **Files (full file manager)** across `/home/mudos` and mounted game/USB drives (`ctx.storage.drives()`), with quick-jump bookmarks, hidden-files toggle, drag-and-drop file/folder upload, copy/move/batch delete, **streaming ZIP64 downloads** (`ZIP_STORED`, `Transfer-Encoding: chunked`, single-use `/api/fs/zip-prepare` → `GET /api/fs/zip?token=...` ticket, zero `/tmp` staging, no 4 GiB cap), zip-slip-safe archive extraction, safe raster image preview, and an atomic 2 MiB UTF-8 text/config editor. Containment is enforced per root (preserving legacy `roms` → `romm` links), and root folders plus `library.db` cannot be deleted, renamed, or moved.
- **Remote access & two-tier user accounts:** `mudos` stays unprivileged and passwordless for games and auto-login (never in `wheel`, no `NOPASSWD` sudo). A separate `admin` user (`wheel,mudos,systemd-journal`, `/home/admin` mode `0700`, `/etc/sudoers.d/10-mudos-admin` with `%wheel ALL=(ALL:ALL) ALL`) is locked by default until the owner sets a password from Companion and approves it on the console TV. SSH (`00-mudos-remote.conf`, `AllowUsers mudos admin`, keys only) and privileged admin actions (`admin-set-password`, `admin-lock`, `admin-sync-keys`) go through `mudos-helper` using strictly validated, `0600` staged files in `/run/user/<uid>/mudos-admin-stage` and state reported via `/var/lib/mudos/admin-state.json`.
- **Terminal:** An offline-vendored `xterm.js` WebSocket terminal (`/api/terminal/ws`) gated by paired cookie, LAN peer, same-origin `Origin`, and Remote Access enabled. Connects as `admin` once an `admin` password is set (or `mudos` otherwise). Each shell runs in its own PTY (`TIOCSCTTY`) inside a transient `mudos-terminal-*.scope` user scope via `systemd-run --user --scope` so `mudos-polkit-caller` never trusts it (failing closed inside `mudosd.service`). Turning Remote Access off or removing the paired device closes the session immediately.

- **Mods (`daemon/mudosd/mods.py`, `fusionfix.py`, `gamebanana.py`, `thunderstore.py`):** Per-game mod overlays mounted with `bwrap --dev-bind / / --overlay-src ... --overlay ...` across store PC games, manually added `local` PC games (`extra["modPath"]`), ports, and emulators, with Fusion Fix (`fusionfix.io`) SHA-256 verified one-click installs and case-insensitive Windows proxy DLL overrides.

## What was dropped from the proof of concept

HTTP bridge between QML and Python, InputPlumber profile switching and drift
correction, separate Guide process with X key grabs, hard-coded user/UID,
web-based setup in a browser window, dufs/Samba/Transmission/NZBGet/Sunshine,
runtime `pacman -S`, hostname-gated release builder, duplicated deploy payload.
