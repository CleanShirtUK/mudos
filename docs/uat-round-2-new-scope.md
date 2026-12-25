# Round 2 follow-up

## Test order

1. With a fresh Round 2 ISO, use a disposable UEFI VM disk of at least 48 GiB.
   Confirm the 24 GiB recovery partition is separate and absent from the
   installed system's fstab. Use disposable player data. See the
   [on-disk installer](on-disk-recovery.md).
2. In that VM, try Factory Restore. Cancel once in the installer and
   verify the data stays. Disconnect networking and try again. Verify the
   reinstall erases the player data, comes up at setup and leaves the
   recovery partition intact. Import additional clean images and verify
   replacement retains three distinct complete versions once available.
   Try a damaged image and a disk-selection mismatch. Keep the physical
   console out of this test until the VM pass succeeds.
3. Start Portal, Half-Life 2 and Amnesia: The Dark Descent. In Guide ›
   Controls, check the assigned keyboard and mouse profile and the pad
   diagram. Test movement, aim, use, pause and menu navigation. Change
   one binding, then quit and relaunch. Check a different game remains
   unaffected. Switch to native Gamepad and test the two active themes.
4. Verify Google Drive and Dropbox with disposable accounts. See
   [Home Saves](home-saves-cloud.md). Try sign-in, saving, token expiry
   during a sync, and restoring onto another test installation. Use the
   existing Home Saves checklist for SSH.
5. Start with one owned game dump per row below. Use a title known to
   run in the listed emulator. Check install, controller input, saving,
   Guide and Quit from the Mudos UI. The new launch paths are first passes.

## USB Creator

- [ ] In Mudos Desktop, cancel an ISO download and start it again. Check the
  ISO verifies and the USB Creator goes back to its ready state after cancel.
- [ ] With a disposable USB stick, start writing the image and press Cancel
  while it is writing. Wait for Mudos Desktop to report that it has stopped.
  Repeat during verification, then write again without cancelling and boot
  the finished stick. Check that a cancelled write leaves the stick selected
  for retry and that a complete write still handles the seed and eject option.

## Managed game launchers

Open each launcher in System › Accounts and saves › Accounts or Mudos Desktop › Settings › Game
Launchers. Battle.net downloads and verifies its installer via
`ManagedLauncher.download_installer()` (validating both cached and freshly
downloaded files before execution); EA and Ubisoft Connect use separate
providers (Maxima and Optima). Use an owned or otherwise available title and
keep the default install directory for this first check. Keep account details
out of the test notes. Official downloads:
[Battle.net](https://download.battle.net/en-us/desktop),
[EA app](https://www.ea.com/ea-app), and
[Ubisoft Connect](https://www.ubisoft.com/en-us/ubisoft-connect).

- [ ] Battle.net (Mudos-owned Phase 1). Sign into Battle.net from System ›
  Accounts and saves › Accounts (uses Mudos's web view on `account.battle.net/connections`, reads
  your BattleTag and checks Xbox Game Pass link status automatically). If Xbox
  shows `Not linked`, select `Link Xbox to Battle.net`, connect Xbox Network,
  and verify Mudos detects the link and returns automatically. Complete the
  one-time `Finish Battle.net sign-in` runtime prompt (verified via Wine's
  `UnifiedAuth` registry token). Then pick a Game Pass Battle.net title (such
  as Crash Bandicoot 4 or Diablo) in Ready to install and click Install: verify
  Mudos queues and downloads it silently in Downloads with live progress and
  speed (no visible Battle.net install UI), installs into Mudos's chosen drive,
  shows one deduplicated entry in Library, launches directly into the game with
  Play (keeping Battle.net hidden and closing it automatically when you exit
  the game), and uninstalls cleanly from Mudos.
- [ ] EA app (Mudos-owned Phase 3). Sign into EA app from System › Accounts and saves › Accounts
  (uses Mudos's web view for EA's PKCE OAuth flow via `maxima-cli`, persists
  credentials in `~/.local/share/maxima/auth.toml`, and checks Xbox linking via
  EA Identity personas with Connections-page fallback). No separate EA app
  runtime sign-in is required. If Xbox shows `Not linked`, select
  `Link Xbox to EA app`, connect Xbox on `myaccount.ea.com/cp-ui/connectaccounts/index`,
  and verify Mudos detects the link and returns automatically. Pick an EA Play
  Game Pass title (without EA Javelin Anticheat) in Ready to install and click Install:
  verify Mudos downloads it headlessly in Downloads via `maxima-cli install --json`,
  registers it in Maxima's prefix, shows one deduplicated entry in Library,
  launches directly via `maxima-cli launch <slug>` + `mudos-maxima-bootstrap`,
  and uninstalls cleanly from Mudos.
- [ ] Ubisoft Connect (Mudos-owned Phase 2). Sign into Ubisoft Connect from
  System › Accounts and saves › Accounts (uses Mudos's web view on `connect.ubisoft.com`, reads
  `PRODloginData` automatically, stores the session via `optima-cli`, and
  checks both Xbox linking via `platformType == "xbl"` and PC Game Pass
  activation via Ubisoft's read-only `msgamepass/api/user/ownership` endpoint).
  If Xbox shows `Not linked`, select `Link Xbox to Ubisoft Connect`, complete
  activation on `gamepass.ubisoft.com`, and verify Mudos detects activation and
  returns automatically. Complete the one-time `Finish Ubisoft Connect sign-in`
  runtime prompt (`optima-cli connect setup` + `connect signin`, verified via
  `ConnectSecureStorage.dat`). Pick a Game Pass Ubisoft title in Ready to install and
  click Install: verify Mudos downloads it headlessly in Downloads via
  `optima-cli` with live byte progress and speed, installs into Mudos's chosen
  drive, shows one deduplicated entry in Library, launches directly through
  Ubisoft Connect with Play (keeping Connect hidden unless sign-in is needed),
  and uninstalls cleanly from Mudos.
- [ ] On console, the left stick moves the pointer, A clicks, the right stick
  scrolls, and the keyboard-navigation bindings work in setup and sign-in.
  Open the Guide and dismiss it repeatedly (Guide and B), including while
  switching between launcher dialogs. Check the launcher returns to the
  foreground and pointer input resumes. Repeat with the Guide power menu.
  Use the controller normally once a game launches, then verify a saved
  per-game Controls profile.
- [ ] In Battle.net, choose Xbox sign-in and Steam sign-in using SSO. For
  each, check the controller-driven web page opens over the launcher and the
  on-screen keyboard works. On the completion page (or as soon as Battle.net
  logs `UAuth: status changed: ReceivedToken`), check the browser automatically
  returns to the signed-in launcher. Check that signing in with Xbox reuses the
  shared SSO web session across publisher flows (and clears on Xbox sign-out).
  Check B can cancel an unfinished sign-in and restores the KB/M
  pointer. Repeat with an internal or external web link from EA app and
  Ubisoft Connect. Check a native application opening an HTTP(S) URL reaches
  the same browser. Keep account URLs and tokens out of UAT notes.
- [ ] With Xbox / Game Pass signed in, find one title for each of EA app,
  Ubisoft Connect and Battle.net in Ready to install. Click Install directly from the
  title page (without going to System › Accounts and saves › Accounts first). Verify the one-time
  setup sheet explains Xbox account linking and offers both direct install and
  "Link Xbox account first" (returning straight into setup/install on B). Test
  Battle.net setup with a valid installer, an invalid cached installer and an
  unsigned replacement; expect the invalid cache to be discarded and the
  unsigned download to fail publisher verification before execution. Test EA
  through Maxima and Ubisoft Connect through Optima separately. After installing
  a game and closing the launcher, verify the installed library shows one
  deduplicated entry (even when the Game Pass title ends in `PC` / `(PC)`) with
  Game Pass and publisher attribution, then Play it. Uninstall in the publisher
  window and check the Game Pass title returns to Ready to install on the next
  close.

## Game dumps to prepare

| Platform | First test format and other inputs |
|---|---|
| Wii U | Cemu. A WUA dump is the simplest starting point. |
| Original Xbox | xemu. An [XISO disc dump](https://xemu.app/docs/disc-images/), usually named `.iso`, plus a compatible BIOS, MCPX boot ROM and a starter HDD image. Use the Xbox folder in Inbox. |
| Xbox 360 | Xenia Canary Linux. An extracted game folder containing `default.xex`. |
| PlayStation 4 | shadPS4. An extracted game folder with `eboot.bin` and `sce_sys`. |
| Switch 2 | Lichii. A Switch 2 game matched to its compatibility list, with the required system files from your own console. Keep these separate from the Switch library. |
| Nintendo 3DS | Azahar. A playable decrypted CCI dump from your own console. |
| PlayStation Vita | Vita3K. A supported VPK from your own console and the Vita firmware and fonts PUPs. |
| Sega 32X | A `.32x` dump. |
| PC Engine SuperGrafx | A `.sgx` dump. |
| PC Engine CD | A disc image with its CUE or a CHD, and System Card v3. |

Use RomM or the named system folder in Inbox. Keep extracted games in their
own subfolders so each game has its executable and data together. Keep
dumps, firmware and keys private. Use the platform's folder for generic
extensions such as ISO and for Switch 2, which shares extensions with
Switch. Mudos does not include those files.

For platforms already installed, use one existing game each on PS2, PS3,
PS5 on BC-250, Dreamcast, Switch, and the configured RetroArch cores.
RetroArch covers Mudos's early Nintendo, Sega, Sony and NEC systems and
arcade games. It also runs GameCube, Wii and PSP here. Platform coverage
depends on the installed core and the game's compatibility.

BC-250 package signing is ready to exercise with a test key. See the
[signing steps](bc250-package-signing.md) for the release owner. The live
repository switches once the production public key and signed package
bundle are available.
