# Mudos architecture

Mudos turns a Linux box (reference hardware: ASRock BC250, CachyOS) into a games
console. The console is operated with a game controller only. Our launcher is the
only UI the player ever sees; there is no desktop, no provider launcher, and no
step that needs a keyboard or mouse.

## Product rules

1. **Controller only.** Every flow, including first run, Wi-Fi, account sign-in,
   installing, updating and fixing problems, works with a gamepad. Text entry uses
   the built-in on-screen keyboard. A phone may be offered as a *convenience*
   (scan a QR code), never as a requirement, except where the provider itself
   only offers that (Steam QR sign-in also has a password path).
2. **Providers are equal.** Steam, Epic, GOG, emulated systems and ports are all
   providers implementing the same interface. None gets its own UI; none is
   launched through its own client. Steam Big Picture, the Steam client, the
   Epic Games Launcher and GOG Galaxy are never used.
3. **Credentials once.** A provider is signed in once. Tokens are stored by the
   provider backend and refreshed silently. Failure to refresh surfaces as a
   single "Sign in again" action on that provider.
4. **Games launch from our UI**, directly, with Proton/Wine (via umu) where needed.
5. **The console must not lose the player.** The Guide button always works,
   a game can always be closed, and a broken component degrades instead of
   blocking the session.

## Processes

```text
systemd (system)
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
  input (SDL3, background events enabled so the Guide button works while a game
  has focus), the on-screen keyboard, the Guide overlay (a second window
  tagged `STEAM_OVERLAY`) and gamescope focus (`GAMESCOPECTRL_BASELAYER_APPID`).
  It holds no business logic.
* **mudosd** owns state and side effects. One process, one event loop, one
  SQLite database. It never draws UI.
* **Games** run in a transient systemd scope, so "Quit game" kills the whole
  process tree reliably, and the Guide can freeze/thaw the game via the
  cgroup freezer.

There is no root daemon. Privileged actions go through existing system services
(NetworkManager, BlueZ, logind) using polkit rules scoped to the `mudos` user,
plus narrowly allow-listed system units (`mudos-update.service`, `mudos-helper@<action>`).

## Updates

System › Updates is one flow for everything that updates (`daemon/mudosd/updates.py`).
It checks a few minutes after start, every six hours, and when asked.

- **By themselves, when no game is running** (Downloads jobs): store games
  through each store's own updater (Aurelia `update`, legendary `update`,
  gogdl `update`), ports from their project's releases, the player's Flatpaks
  and runtimes (`flatpak update --user`), and a newer GE-Proton when the
  console already uses GE-Proton. Found during a game, they wait until it ends.
- **When the player asks** (*Update now*): the system, by root, in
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
  (GitHub Releases API) and the packages (`checkupdates`).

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
  `mudos-helper arm-trial`. That sets Limine's default entry to the standard
  kernel and its one-shot entry to the BC250 kernel. If the new kernel reaches
  home, `trial-ok` clears both. If it does not, the next start uses the
  standard kernel and shows recovery.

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
| sign in      | Aurelia QR or password | Legendary auth code | gogdl auth code | n/a       | n/a                   |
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

* The shell reads gamepads with SDL3, so any controller SDL knows works with no
  per-device profile. InputPlumber is not used.
* Games receive the controller directly.
* Guide button: the shell opens the overlay and (by default) freezes the game's
  cgroup, so the game does not also act on overlay navigation; closing the
  overlay thaws it.

## Look

The shell's look is data: themes (`docs/themes/README.md`). `Themes` (C++)
finds them, lays the chosen one over the built-in default and checks every
value; `Theme.qml` turns that into named properties. Screens draw materials
only through `Glass`, `Gel`, `FocusRing`, `Backdrop` and `GameArt`.

## Remote files

mudosd serves a small companion web app on the LAN. Pairing is by a one-time
code shown on the TV (also as a QR code). Once paired, the browser can upload to
`~/Games/Inbox`, browse and download saves/screenshots. Files dropped in the
Inbox are identified (ROM hashes, BIOS hashes, recipe assets) and filed
automatically. A USB stick can be imported from the shell with the controller.

## What was dropped from the proof of concept

HTTP bridge between QML and Python, InputPlumber profile switching and drift
correction, separate Guide process with X key grabs, hard-coded user/UID,
web-based setup in a browser window, dufs/Samba/Transmission/NZBGet/Sunshine,
runtime `pacman -S`, hostname-gated release builder, duplicated deploy payload.
