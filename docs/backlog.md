# Backlog

One line per item, most important first. The details (what was seen, the
cause, a suggested fix) are in [known-issues.md](known-issues.md), under the
heading given in brackets. Add new findings there, and a line here. How to
work on the code and the test console: [dev-notes.md](dev-notes.md).

Last reviewed: 2026-12-16.

## Where things stand (2026-12-16)

UAT round 1 ran on the BC-250 on 2026-12-14 and 15. Its findings are fixed on
`dev` or listed below. **Round 2** is a full end-to-end pass from fresh images
(checklist: the *Mudos end-to-end UAT, round 2* doc, kept by the user);
**round 3** is expected before a release candidate. The pre-v1 items
below are in scope for the first release.

**Development handed to round 2:** F4/F16, F8, F20, F22, F13/F13b, F18, F12,
F23 and O7 have changes on `dev`. See the fixed table for what ran
on the BC-250 and the [round 2 checklist additions](uat-round-2-additions.md)
for the new checks. Build pc, handheld and bc250 images from `dev` once the
user says go.

The [console UI review](round-2-ux-audit.md) records the next pass across
Liquid, Blades and ten launched games. It includes the updated Blades
overlays, Recently played, Controls and the timing of advanced Game settings,
plus the remaining opportunities and the verification each needs.
The live settings sweep adds RetroArch's display controls, individual core
options and Stella's TV filters. The [sweep results](round-2-ux-audit.md#applying-changes-during-play)
list the settings that still require a restart.

**Round 2 decisions (2026-12-15):** F23 keeps an offline installer on a
separate partition and retains three complete versions as they become
available. A disposable UEFI VM passed the partition, update and offline
restore checks with a minimal target. F13b is in v1
with a controller diagram in the Guide. F18 covers the installed
emulators and first attempts at the missing platforms. Google Drive and
Dropbox are the v1 Home Saves services alongside SSH. A dedicated Mudos
key will sign the BC-250 package repo. See the
[follow-up checklist](uat-round-2-new-scope.md) for dumps and inputs.

**Inputs still needed:** the release signing public key and confirmed
fingerprint, the signed package bundle, game dumps for new platforms, and
approval to build the round 2 images.

**Built, waiting for a person to check (round 2):** B6, B7 (need an ISO),
B9 (a save made just before Quit reaches the Game Pass cloud), B12 (Home
Saves from a seed, end to end), B14 (Mario Kart Wii's full build: loud and
long, the user picks the time), B22 (Bluetooth hiccups gone), F1, B2 (with a
real pad), F2 (the BC-250 test screen on screen), F13 (Super Mario World),
F21 (no windows flashing up), F23 (Reset and Factory restore for real, at the
end of the round), B23, F15, F17's runtime and Proton jobs, and the other
"not yet seen" notes in the fixed table.

**Paused or blocked:** O1 (the gamescope crash when a screencast client
connects during a game: reproducing it means doing exactly that, which can
end the session, so the owner does it in round 2, section 6, and the fix
follows what they see), B3 (fan noise cleared. The remaining guided run on
8 cores can exercise graphics-core and clock changes and needs the owner),
O5 (upstream core).

**Pre-v1 checks still open:** the mod manager (F9). The three managed
launchers (F10) opened their installer windows on the BC-250. Finish setup
and verify account access and game launches in round 2. USB Creator
cancellation (F8) and regional formats and translation support (L2) are ready
for round 2. Translation text can be added after v1.

**After v1:** L1, translation catalogue content, and the case redesign
with better cooling.

## Bugs: something works wrongly

| # | Item | Area | Details |
|---|---|---|---|
| B24 | Investigate why the native Burnout 3: Takedown port failed. Identify the build and the stage that failed, then capture the relevant logs on a retry. | Native ports | User report, 2026-12-16; [Burnout 3 native port](known-issues.md#burnout-3-takedown-native-port-failure-b24) |
| B14 | Mario Kart Wii (WiiCompiled port): **built, the full build not yet run.** A recipe (recipes/port-setup) now gives the port its setup and start, as a recomplauncher.json would: install runs `WiiCompiled-Setup install --game <disc> --install-dir <port>/game --progress-json` (its progress shown on the install) and Play starts the built `WiiCompiled`. On the console the disc was accepted and extracted and translation began (stopped there: the build runs every core for a long while, loud). Still to do: one full install (reinstall the port) and a race | Ports | 2026-12-14, console |
| B22 | **Likely fixed, to confirm:** the adapter's USB autosuspend is now off (`options btusb enable_autosuspend=0`, system/modprobe.d; it was `auto` with a 2 s delay, so a pad held still let the adapter sleep and the next press waited for it to wake). Applied on the console by hand (and at next boot). Before that: intermittent Bluetooth "hiccups" with the Xbox Series pad (input stutters or drops for a moment), seen through UAT 2026-12-15; may be hardware. What the console says: the adapter is a Realtek RTL8761BU USB dongle (0bda:8771, `rtl8761bu_fw` 0xdfc6d922) on the xHCI's USB 2 half; no hci0 errors or timeouts in the kernel log this boot; the pad connects over LE (HID over GATT, `hid-microsoft`). Wi-Fi is on 5 GHz (ch 44, RTL8811AU), so 2.4 GHz Wi-Fi interference is unlikely; an Xbox 360 wireless receiver (2.4 GHz) is also plugged in. Next time it happens, note the time: then check `btmon` / `journalctl -k` around it. Candidates: dongle placement in or behind the case (a short USB extension clear of the metal), the 360 receiver, LE connection interval (`/sys/kernel/debug/bluetooth/hci0/conn_{min,max}_interval`, which handhelds lower for pads), USB autosuspend on the dongle | Hardware, system | User, UAT 2026-12-15 |
| B3 | The two spare CPU cores, and guided tuning around them: **built and run on the console; cleared to re-run 2026-12-15**. Works: 8 cores / 16 threads, the core test, recovery on a failed start (Reset to stock performance), the guide's restart-and-resume, the full-screen test view. Left: re-run the guide on 8 cores with the sustained-heat rule (f6f05ea; the last run stopped at Efficient on a one-reading 85 °C spike); see whether home shows before the test screen after the restart (next fresh install); the GPU clock misreport upstream describes | BC-250 | [BC-250 guided tuning: state when paused (2026-12-15)] |
| B9 | Game Pass: cloud saves on Quit. **Changed, to confirm:** the Nexus runtime's xgameruntime uploads each save in the background as the game submits it and drains what is pending only at a clean exit, which Quit's SIGTERM skipped (and it SIGTERMed xodus-cli too). Now Quit asks the game to close as Windows would (taskkill, WM_CLOSE; 2 s), then ends the game's processes but not xodus-cli, which is given 90 s to finish ("Saving to the cloud" on the cover). Seen on the console with Balatro: it ignores WM_CLOSE, so it is ended after 2 s; xodus-cli left alone, exits by itself. Still to see: a save made just before Quit arriving in the cloud | Game Pass | [Smaller findings…] |

## Features and design changes

| # | Item | Area | Details |
|---|---|---|---|
| F2 | BC-250 tests (overclock, core unlock, guided tuning) on a full-screen progress page: real progress bar, B cancels. **Built 2026-12-15** (Bc250TestScreen: stage, progress, temperatures, B stops; guided tuning's steps and results); not yet seen on screen | BC-250 | [Smaller findings…], [BC-250 guided tuning: wants a real progress bar…] |
| F4 | Liquid and Blades use their Guide materials for the listed panels, dialogs and notices. The Blades footer sits below the scrolling list and labels the bumpers. See fixed and round 2. | Themes | User rule, 2026-12-15; [Smaller findings…] |
| F8 | Cancel an ISO download, write or verification in Mudos Desktop. Checked with a stalled download, a file-backed writer fixture and the GTK UI. Try it on a disposable USB stick in round 2. | Desktop | [Round 2 USB check](uat-round-2-new-scope.md#usb-creator) |
| F9 | The per-game Mod store offers category browsing, search, preview images and mod details for GameBanana, Thunderstore and console Steam Workshop. Mudos Desktop opens the game's Workshop in native Steam. Supported mods include cartridge patches, Dolphin, PCSX2, PPSSPP and Mupen64Plus-Next texture packs (including `.htc`, `.hts` and Rice PNG ZIPs), Eden and Azahar content packs, Cemu graphic packs, and ZIP overlays for managed PC installs and ports. Remaining game launches and signed-in Workshop checks are on the round 2 checklist. | Library / mods | [Round 2 mod checks](uat-round-2-additions.md#mods-f9); features_backlog.md "F6" |
| F10 | Battle.net (`BattleNetProvider`) and Ubisoft Connect (`UbisoftProvider`, backed by pinned `optima-cli v0.4.0`) are now first-class Mudos accounts with active Xbox Game Pass link verification, guided auto-verifying linking, one-time runtime sign-in detection (`UnifiedAuth` / `ConnectSecureStorage.dat`), headless background installs inside Mudos's Downloads queue targeting Mudos's chosen drive with live byte progress and rate, direct game launches with the publisher client hidden behind Mudos's launch cover, and Mudos-owned Uninstall. EA app remains on managed launchers pending Phase 3 (Maxima). Console UAT on BC-250 needed for Ubisoft Connect Phase 2 and Battle.net sign-up flow. | Library / launchers | [Round 2 launcher check](uat-round-2-new-scope.md#managed-game-launchers) |
| F12 | Google Drive selected for v1 alongside SSH, with Mudos's built-in TV OAuth client; live sign-in verified on the console. Dropbox deferred past v1 (no OAuth device flow). Finish save upload/restore and conflict checks in round 2. | Saves | User request, UAT 2026-12-14 / 2026-12-18 |
| F13 | Match the names or positions in System › Controllers. RetroArch's Nintendo systems and Eden read SDL button labels per pad. GameCube and Wii run the Dolphin core and PSP runs the PPSSPP core. PlayStation keeps its symbol layout. Mixed real pads and Switch still need a round 2 check. | Controllers | User request, UAT 2026-12-14 |
| F13b | Original presets for Portal, Half-Life 2 and Amnesia. Guide › Controls shows the selected mode on a pad diagram and edits or saves a game's mapping. First hardware pass still due. | Controllers | User request, UAT 2026-12-14 |
| F20 | Toasts take an optional achievement badge, game art or friend's avatar. Both themes need a round 2 check with real notifications. | Shell / Themes | User request, UAT 2026-12-15 |
| F22 | About this game plays muted Steam trailers when available. Long labels fit before eliding, with wrapping where the surface has room. Facts keep the middle dot with the next word. Check the game page and longest labels on the TV. | Shell, metadata | User, UAT 2026-12-15 |
| F23 | Fresh images keep an offline installer on a separate recovery partition, with three complete versions once available. A disposable UEFI VM passed offline reinstall and retention checks. A full install and reinstall from the new images still need a pass. | System / Recovery | [On-disk installer](on-disk-recovery.md) |
| F24 | Hosted Fluxer sign-in, friends, presence and text DMs are implemented. Verify account approval, message delivery, notifications, reconnect and sign-out on the console. | Social | [Fluxer integration](fluxer.md) |
| F16 | Home and in-game toasts and full notices use the active Guide material in Liquid and Blades. See round 2. | Themes | User request, UAT 2026-12-14 |
| F18 | Game settings for installed RetroArch cores, Stella, PCSX2, RPCS3, Eden and Kyty PS5, plus options on the new emulators. Added first-pass Wii U, Xbox, Xbox 360, PS4, Switch 2, Vita, 3DS, Sega 32X, SuperGrafx and PC Engine CD recipes. Game compatibility and controller checks remain. | Emulation / Guide | [Round 2 game dumps](uat-round-2-new-scope.md#game-dumps-to-prepare) |
| L2 | Regional date, time, number and unit formats, chosen in setup or System settings. The shell loads Qt translation catalogues and offers installed languages. Deployed to the BC-250. | Onboarding, shell | Round 2 controller check; catalogue content after v1 |

## Polish and performance

| # | Item | Area | Details |
|---|---|---|---|
| P8 | Show a loading/waiting state (matching Store/Available) in async settings and status menus instead of flashing stale/default values before the initial daemon RPC resolves (e.g., Home Saves briefly showing "Not set up" / SSH instructions before cloud status arrives). Sweep all `SubPage` / async menus (`HomeSavesPage`, `RemoteAccessPage`, `CompanionPage`, `FrameGenPage`, `MetadataPage`, `RetroAchievementsPage`, `StreamingMenu`, `UpdatesPage`, `StoragePage`, `NetworkPage`, `RunnersPage`, `PerfOverlayPage`, `GameLaunchOptionsPage`, `Bc250GuidePage`, `Bc250TuningPage`) and handle initial load failure + focus restore cleanly across Liquid and Blades. | Shell / UX | User, UAT 2026-12-18 (round 2 polish) |

## From the overnight board and the earlier backlogs

Still open in `~/mudos-overnight/BOARD.md`, the Antigravity
`features_backlog.md` and `UX_REDESIGN_PROPOSALS.md` (2026-12-13). Everything
else there is done: all 40 polish items, UX P1–P8, features F0–F5.

| # | Item | Kind | Source |
|---|---|---|---|
| O1 | gamescope crashes (Vulkan paint thread in `libvulkan_radeon`) when a PipeWire screencast client connects *while a game runs*; the session dies. Mudos doesn't connect to that stream, but Steam recording / Remote Play do, and **Streaming (Sunshine) should be checked during a game** on the BC-250 | Bug / risk | BOARD, Claude 04:10 |
| O5 | 3 Genesis ROMs crash `genesis_plus_gx` (upstream core) | Upstream | BOARD, Deck stress |
| O7 | Deck harness now requires the game in front and a scanout frame. It flags compositor and shell core dumps from the journal. It already used kmsgrab. Local guards tested, Deck run pending. | Test tooling | BOARD, Claude 04:10 |

(The earlier backlog's F6–F8 are numbered F8–F10 here, after this list's F1–F7.)

## After v1

Bigger ideas, deliberately not for the first release.

| # | Idea | Area | Notes |
|---|---|---|---|
| L1 | **Shared settings that are known to work.** An online service players opt in to (off by default, asked once, revocable) that anonymously reports a game's settings profile (F18) with the frame rate it achieved (average, 1 % lows, stutter) and the hardware and software it ran on (CPU, GPU, RAM, driver, Mesa/Proton/emulator versions; no account, name or IP kept). Results pooled per game and configuration into known-good profiles, published as a public, read-only feed Mudos fetches: a new game starts from the best profile for this hardware, shown as *Recommended for your Steam Deck* and easy to undo. Needs: a privacy notice and data-retention policy, rate-limiting and outlier rejection, signed feed, works offline with a cached copy. **First target: the Steam Deck**: one fixed configuration with no CPU-core or CU unlocks to vary (the BC-250's unlocks and overclocks multiply its configurations), and the most reports. **Seed it once from ProtonDB**: a one-off job over ProtonDB's public report dumps (Deck reports, with their launch options, Proton versions and tweaks) to give baseline profiles for a wide range of games before any Mudos player reports anything; check the dumps' licence (ODbL: attribution, share-alike on the derived data) | Online / Emulation | User request, UAT 2026-12-14; builds on F18 |
| L2 | Populate the shell's translation catalogues. | Shell | Regional formats and catalogue support are pre-v1 |

## Fixed on `dev`, not yet in an image

These need the next build. The BC-250 UAT console has some of them by hand
(see below).

| Fix | Commit |
|---|---|
| F10 / Ubisoft Game Pass activation check (2026-12-20) Updated `XBOX_LINK_URLS[UBISOFT]` to `https://gamepass.ubisoft.com` and added a read-only `msgamepass/api/user/ownership/{1803,3539,635}` check inside `UbisoftProvider._fetch_xbox_link_rest()` (never calling Ubisoft's irreversible `/delivery` endpoint). BC-250 live check confirmed `account.ubisoft.com` linked `cleanshirtuk2` to `LostBass3165` (`CFQ7TTC0KGQ8` recognized by `/validation`), but `/ownership` returned `false` and `optima-cli list-games` / Connect's `ownership/*.vdat` were empty until activated on `gamepass.ubisoft.com`. Mudos now reports `linked: false` (preserving the linked gamertag), opens `gamepass.ubisoft.com` with clear activation instructions, recognizes `"Your access is already granted"` DOM text, clears `_catalogue_cache` once activated, and points install errors to `gamepass.ubisoft.com`. Python checks, ruff, and all 565 daemon tests pass. | d1787d4 |
| F10 / Global Guide+X on-screen keyboard & client sign-in auto-open (2026-12-20) Added a global `Guide + X` chord (`Gamepad::guideKeyboardRequested`) that works everywhere: over games/launchers (new Gamescope overlay `OnScreenKeyboard` wired to shift-aware XTest `Gamescope::fakeText()` / `fakeTapKey()`), inside `GameLinkPage` / `SignInPage` / `WebSignIn` / `FormSignIn` (`toggleKeyboard()`), and as a fallback overlay on Home. Extended `EVIOCGRAB` in `Gamepad::updatePointerTimer()` whenever any `OnScreenKeyboard` is visible so controller input never leaks to Wine or games. Added `tab` signal (`View`/`Select`) on `OnScreenKeyboard.qml` for switching form fields, widened `managedLauncherRunning` to include `system:*-client`, and auto-opened the overlay keyboard when one-time runtime sign-in screens (`system:*-client`, e.g. Ubisoft Connect / Battle.net) first settle. `mudos-shell` built cleanly and all 564 daemon tests pass. | 9850e0c |
| F10 / Game Pass full PC + EA Play catalog (2026-12-20) Switched `XodusProvider.catalogue()` to Microsoft's full PC Game Pass + EA Play SIGL (`609d944c-d395-4c0a-9ea4-e9f39b52c1ad`, falling back to `fdd9e2a7-0fee-49f6-ad69-4354098401ff`), removed the `MAX_GAMEPASS_ITEMS = 120` truncation cap (which cut off the catalog at `Diablo® IV PC` and made `"A Game About Digging A Hole™ Together"` sort last under `"G"`), and added concurrent `DISPLAY_CATALOG` batching (`CATALOG_CONCURRENCY = 8`, batch size 20, order-preserving). Live probe on GB market returned 613/613 products in ~5.7 s (580 exposed: 371 GDK/MSIXVC, 89 EA Play, 77 GDK Bundles, 29 Ubisoft Connect, 14 Battle.net). Added tests covering >120 items, SIGL fallback, and EA Play PC tagging; Python checks and all 564 daemon tests pass. | e6f270e |
| F10 / Ubisoft Connect Phase 2 & GE-Proton updater fix (2026-12-20) Promoted Ubisoft Connect to a first-class Mudos account (`UbisoftProvider`, `needs_account = True`, `supports_native_install = True`) backed by pinned `optima-cli v0.4.0` (`install.sh`, SHA-256 verified): captures `PRODloginData` in Mudos's web view on `connect.ubisoft.com` (with `persistSso` enabled and `LoadFailedStatus` guarded when `captureScript` is active), merges `auth.toml` (`0600`), verifies Xbox link status via UbiServices `/v3/profiles?userId=...` (`platformType == "xbl"`, 401 refresh retry + DOM fallback), manages one-time Connect runtime sign-in (`optima-cli connect setup` + `connect signin`, `ConnectSecureStorage.dat`), streams headless `optima-cli install` byte progress/rate into `JobQueue`, deduplicates `xodus:*` Game Pass listings (`is_installed or is_native` + `client_signed_in` guard in `library.py`), propagates per-game Proton overrides to `OPTIMA_PROTON`/`OPTIMA_CONNECT_PROTON`, and launches directly with `quiet_windows` and auto-reveal if sign-in is missing or stalls. Added `"battlenet"` and `"ubisoft"` to `FREE_ART_PROVIDERS` and `WINDOWS_STORES`. Also fixed the GE-Proton auto-updater (`runners.py`, `updates.py`) to match GitHub release tags against `-x86_64`/`-amd64` folder names via `_release_installed()`, skip re-downloading already-installed builds, and extract into a sibling staging dir without clobbering active `wineserver` binaries (`ETXTBSY`). Python checks, `bash -n install.sh`, shell build, and all 562 daemon tests pass. | 5e3c5ef |
| F10 / Battle.net silent installs & direct game launch (2026-12-20) Upgraded `BattleNetProvider` to `supports_native_install = True` with silent background installs inside Mudos's Downloads queue: runs Blizzard's signed `Battle.net.exe --install --game=<uid> --webinstall` on an invisible `Xvfb` display (`1280x960`), writes Mudos's chosen install drive into `Battle.net.config` (`Client.Install.DefaultInstallPath`), auto-confirms the `<Game> Installation` dialog, and streams real-time byte progress and download rate from Battle.net's session log into `JobQueue`. Added `LaunchSpec.quiet_windows` and `LaunchSpec.background_task` in `base.py`/`launcher.py` so Battle.net game launches keep Battle.net hidden behind Mudos's launch cover (`r"^Battle\.net"`), set `GameLaunchWindowBehavior="1"` / `RestoreWindowOnGameEnd="false"`, trigger immediate game launch via Battle.net IPC (`--exec=launch <code>`) once Battle.net is ready, reveal Battle.net if sign-in expired, and send `--exec=shutdown` automatically when the game exits. Verified live on BC-250 (`Xvfb :99` with Diablo install + Crash Bandicoot 4 IPC launch/minimize/shutdown); Python checks, shell build, and all 554 daemon tests pass. | 16a8437 |
| F10 / Battle.net Xbox link status (2026-12-19) Updated `BattleNetProvider._log_xbox_connection()` to recognize Battle.net's post-login `Feature changed: external_license_game_pass*=true` lines and stopped pre-login `hasActiveXboxConnection=false` lines from overwriting an already-verified `xboxLinked: true` state. Verified live on BC-250 that `dev.10` completed Battle.net Xbox SSO, trusted `localbattle.net` in NSS, auto-dismissed the browser, persisted `UnifiedAuth`, and detected active Game Pass PC entitlements. Python checks and all 552 daemon tests pass. | 1320b96 |
| F10 / Battle.net Xbox SSO callback & evdev grab (2026-12-19) Kept `EVIOCGRAB` held in `shell/src/gamepad.cpp` for the entire KB/M session (`grab = m_mouseMode`) so opening `GameLinkPage` / `OnScreenKeyboard` never releases the physical controller to Wine's `winedevice.exe` (which let `B` presses cancel Battle.net's `LoginPopupWindow`). Added `BattleNetProvider.sync_local_callback_cert()` (invoked before opening Battle.net OAuth links in `launcher.py`) to strictly validate (`CN=Blizzard Battle.net Local Cert`, SAN exactly `DNS:localbattle.net`) and import Battle.net's loopback peer certificate (`-t "P,,"`, never a CA) into `~/.pki/nssdb` so Chromium's subresource `fetch()`/`XHR` callback to `https://localbattle.net:<port>/login-callback/` succeeds instead of failing with `net_error -202`. Shell build, Python checks, and all 552 daemon tests pass. | a04dd1f |
| F10 / Battle.net Xbox SSO (2026-12-19) Set `PROTON_USE_XALIA=0` for managed launcher setup, runtime sign-in, and guided install sessions so GE-Proton's Xalia accessibility service cannot read controller input behind `GameLinkPage` / `OnScreenKeyboard` and send `Escape` to cancel Battle.net's `LoginPopupWindow` (`ExternalAuth`). Also accepted Battle.net's loopback `localbattle.net` / `127.0.0.1` callback certificates when `observeBattleNetCallback` is active in `WebSignIn.qml`. Shell build, Python checks, and all 551 daemon tests pass. | 6b95e3f |
| F10 / Battle.net desktop SSO (2026-12-19) Switched `GameLinkPage.qml` to an ephemeral WebEngine profile for Battle.net desktop OAuth sessions (`persistSso: !page.battleNetSession`) so existing `account.battle.net` cookies in `mudos-sso` do not trigger Blizzard's `/login/signin/` HTTP 404. Replaced Chromium's raw `$1` placeholder in `WebSignIn.qml` load errors with the sanitized URL path, and cleared stale `SavedAccountNames` in `Battle.net.config` on `client_sign_in()` when no `UnifiedAuth` token exists. Shell build, Python checks, and all 551 daemon tests pass. | bc654dc |
| F10 / Battle.net runtime launch (2026-12-19) Overrode `BattleNetProvider.exe` to prefer `Battle.net.exe` directly over the `Battle.net Launcher.exe` wrapper stub (which exited immediately with code 1 during `system:battlenet-client` sign-in on BC-250) and enabled `retry_quick_exit=True` for Battle.net runtime sign-in and guided install sessions. Python checks and all 551 daemon tests pass. | 79a345f |
| F10 / Game Pass Battle.net fix (2026-12-19) Replaced direct `Agent.exe` HTTP install calls (which Blizzard's `Agent.9922` rejects with `HTTP 401` caller signature verification) with Blizzard's own signed `Battle.net.exe --install --game=<uid> --webinstall --gamepath=<dir>` guided install flow (auto-closing Battle.net and refreshing the library once `product.db` marks the game installed). Added the official 13-title Microsoft Store ID → Battle.net UID map, fixed `client_signed_in()` to verify Wine's `UnifiedAuth` registry token instead of stale `SavedAccountNames`, cleaned up DOM fallback UI text leaking into `xboxGamertag`, and made Battle.net uninstall remove game files directly without calling `Agent.exe`. Shell build, Python checks, and all 551 daemon tests pass. | 3a12c94 |
| F10 / Game Pass Phase 1 (2026-12-19) Promoted Battle.net to a first-class Mudos store account (`BattleNetProvider`) in System › Accounts with real Xbox Game Pass link verification (via `account.battle.net/connections` same-origin capture and Battle.net log check), guided auto-verifying `Link Xbox to Battle.net` flow, one-time Battle.net runtime sign-in (`library.clientSignIn`), and headless `Agent.exe` loopback HTTP installs, updates, and uninstalls owned directly by Mudos's Downloads queue. Also fixed `xodus.py` `mudos-sso` sign-out cleanup for Qt's org-scoped storage path and mocked `procutil.run_helper` in `test_ps5_zar.py` and `test_kyty_ps5.py` so local test runs never trigger desktop Polkit prompts. Shell build, Python checks, and all 551 daemon tests pass. | 3c86a08 |
| On-screen keyboard / WebSignIn (2026-12-19) Neutralized Chromium's Web Gamepad API (`navigator.getGamepads()` and `gamepadconnected`/`gamepaddisconnected`) at `DocumentCreation` across all frames so Microsoft's `login.live.com` Xbox SSO page can no longer read the physical controller directly and submit forms mid-typing. Resized `WebEngineView` cleanly above/below the keyboard (slimmer 332 px `OnScreenKeyboard`), auto-focused the first visible text input on `Y`, preferred short `placeholder` labels, and dispatched real `Enter` key events on submit. Shell build and all 545 daemon tests pass. | 5fc9219 |
| On-screen keyboard (2026-12-19) Registered `OnScreenKeyboard` globally with C++ `Gamepad` so opening any keyboard takes modal priority over `pointerItem`, touchpads, interceptors and underlying views (stopping stick/scroll/button leaks into web views and pages). Reduced global keyboard height from 610 px to 396 px with responsive key sizing, and added a live typed-text preview bar, auto-scroll, and automatic/LB-RB top-or-bottom docking in `WebSignIn`. Shell build and all 545 daemon tests pass. | ad4d50d |
| F10 / Game Pass (2026-12-19) Hardened Battle.net SSO callback detection (broadened `battle.net`/`blizzard.com` origins, `GET`/`POST`, `no-cors` opaque `fetch`, `sendBeacon`, subframes, resource/navigation callbacks) and added Battle.net `UAuth: status changed: ReceivedToken` log confirmation for reliable browser auto-dismissal. Streamlined Game Pass partner installs with direct in-context setup & Xbox account linking (no Accounts detour), shared `mudos-sso` browser session (cleared on Xbox sign-out), unattended Ubisoft Connect (`/S`) and EA app (`/passive`) setup, game-specific deep links (`battlenet://`, `uplay://install/`, `origin2://game/download`), and trailing-`PC` title deduplication. All 545 daemon tests, Python checks and shell build pass. | 0040d38 |
| F10 (2026-12-19) Battle.net Steam SSO reached the web success page but the browser returned too early to a logged-out launcher. The browser now waits for the publisher callback response before automatically returning. Mock XHR fallback and a delayed Chromium loopback response passed, along with all 540 daemon tests and the shell build. | b2eed35 |
| System Updates (2026-12-18) The release list returned dev.9 before dev.10, which prevented the console offering the newer commit. The updater now selects by publication time and numeric version components. The one-time dev.95 upgrade tag is visible to the old updater. All 538 daemon tests pass. | df4945d |
| F10 (2026-12-18) Publisher SSO and native HTTP(S) links use the onboarding web view. The console registers a default browser, prepares managed Wine prefixes and leaves the launcher running during web approval. The native opener, private URL spool, registry repair and 535 daemon tests passed locally. | abd1672 |
| F10 / Game Pass (2026-12-18) Recognized EA app, Ubisoft Connect and Battle.net partner listings stay in Available, offer Accounts setup or publisher installation, rescan on exit and link unambiguous installed games under their existing publisher IDs. All 528 daemon tests and the shell build pass. | 155de2e |
| F10 (2026-12-18) Dismissing the Guide reasserts the running launcher base layer after thaw, retains its KB/M profile and keeps the closing cover off transient publisher-window changes. | 89f5926 |
| F10 (2026-12-18) Managed launcher setup sessions announce the desktop KB/M profile before starting and preserve it through Guide freeze/thaw. Installed games use their own Controls profile. | 5d468fc |
| Security (2026-12-18) Storage mount and format reject system and recovery disks, unsafe mountpoints and symlinks. Game drives use nosuid, nodev and noatime with executable support. Library creation runs as mudos. | bf6e01b |
| Security (2026-12-18) Polkit restricts direct system helper and update starts to the console services and verified console PAM sessions. Game, Flatpak and ordinary login scopes are denied. | 2f46a50 |
| Security (2026-12-18) SSH accepts mudos public-key authentication only. Companion keys wait up to 120 seconds for fingerprint review on the console. Pending, approved, rejected and expired states are visible to the requesting device. | 4c405d8 |
| Reliability (2026-12-18) Storage scans keep SQLite reads and writes on the daemon's event loop. The watcher logs failures and restarts with bounded backoff. Real-database hot-plug and auto-mount tests passed. | b3ff4eb |
| Security (2026-12-18) Seed staging uses a private runtime directory and a restricted temporary file. The target user's config directories have the correct owner and failed daemon applications are retried. | c353453 |
| Reliability (2026-12-18) Helper failures include recent unit journal output. The installer handles doc-stripped archives and upgrades Galaxy and Xodus whenever their archive pins change. | 1ef8c55 |
| F24 (2026-12-18) Hosted Fluxer device-code sign-in, friend presence, text DMs, Guide notices and sign-out are implemented and locally verified. Real-account console UAT is in [Fluxer integration](fluxer.md). | ad4c496 |
| F9 (2026-12-18) Browse per-source mod categories, real descriptions and image previews, with full detail galleries and install/update/removal actions. GameBanana reuses cached profiles, Thunderstore rebuilds its versioned catalogue index and Workshop uses Aurelia tags and detail metadata. All 524 daemon tests and the shell build pass. Console UAT in Liquid and Blades remains due. See [Mod Store coverage](mod-store.md). | 2517124, f441252 |
| F9 (2026-12-18) Stream and cache Thunderstore catalogues on disk; Lethal Company (52,519 packages) and Valheim (15,512) loaded locally within 93.3 MiB peak process RSS. Loader-specific enablement needs the checks in [Mod Store coverage](mod-store.md). | c16a08c |
| Round 2 UX (2026-12-18) Settings and utility asides remove repeated values and help; Downloads reserves a separate stage/progress line and setup is more concise. | b5c5475 |
| Round 2 UX (2026-12-18) Store and Available load shelves progressively and show source retries; About media reflows, artwork previews have labels, and Game links can retry. | 356ed53 |
| B24 (2026-12-18) Burnout 3 Native v1.5.2 now selects b3launcher in its multi-program archive; port errors identify the project, release and stage. Retry with the SLUS-21050 disc on the console. | 60a492a |
| System Updates (2026-12-16) reports failed package checks and installs fakeroot. The BC-250 checker found 66 pending packages after the dependency was restored. | c30fdca |
| F9 (2026-12-17) Console Mod Store uses platform-specific GameBanana IDs, offers more browse and search results from each source, and identifies incompatible files and unavailable providers. Thunderstore adds Windows Cult of the Lamb alongside Inscryption. See [Mod Store coverage](mod-store.md). Signed-in Workshop and console update installation are still due on hardware. | 0fa2602 |
| F9 (2026-12-16) Mudos Desktop opens the game’s Workshop in native Steam. The GTK action and Steam URI passed local checks. RetroArch opened Rice PNG and `.hts` packs in Save Test and restored its default options after disabling them. An IPS launch changed the homebrew ROM’s reported name and disabling the patch restored it. Round 2 covers the remaining game launches and Steam subscriptions. | c8f504e |
| F10 (2026-12-16) Managed launcher setup opened the Battle.net, EA app and Ubisoft Connect installer windows on the BC-250. Test accounts and real game launches are on the round 2 checklist. | 506e051 |
| F8 (2026-12-16) USB Creator cancellation passed stalled-download and writer fixtures and a GTK smoke test. A physical USB retry is on the round 2 checklist. | 6ee8ab4 |
| L2 (2026-12-16) Regional formats in Setup and System. Checked the selector and examples in Blades and Liquid on the BC-250 and deployed the shell there. A test catalogue verified switching the shell language independently and restoring both choices on restart. | 523a39c |
| F18 (2026-12-16) RetroArch display scaling, supported core options and Stella TV filters apply on resume. Verified in the normal BC-250 launch flow, including GameCube and Wii at 2× using Vulkan. The console build keeps the shader compiler symbols private. Game profiles stay in the same format. | 186d02f |
| F18 (2026-12-16) Game settings record the values used at launch and explain whether changes apply on resume or after a restart. An isolated Burnout 3 process on the BC-250 confirmed 16:9 and a round trip from native resolution to 2× and back. Deployed to the BC-250 main session alongside the resolution labels. | 3bd4a8f |
| F4/F16 (2026-12-15) Liquid glass and Blades metal for panels, dialogs and notices. Blades Guide hints and scrolling separated. The shell built and booted on the BC-250. Saw Quick Settings in both themes in screenshots. The other surfaces still need the TV check. | 4d0d11b, 3fb75b8 |
| F20 (2026-12-15) Optional toast badges, game art and avatars. Deployed to the BC-250. Real notifications still to check. | 432324c |
| F22 (2026-12-15) Short muted Steam clips in About. Portal metadata and clip retrieval worked through the console daemon. A Portal 2 clip played and looped in Qt on the BC-250 test display. Get To Work played full-screen from About on the installed shell. Long labels still to check on the TV. | 085659c, 3fb75b8 |
| F13 (2026-12-15) SDL labels for Nintendo games, including GameCube, Wii and Eden. The BC-250 read Xbox labels. Nintendo and mixed pads tested with simulated SDL bindings, real pads still to check. | 3ce7fe3 |
| F18 (2026-12-15) Game settings and Home Saves profiles. Crazy Taxi changed to 1280×960 and reset to 640×480 with the Blades guide and two launches. Two local rclone clients tested profile transfer, reset and conflict. | e56caa6, 2f2533d |
| F13b (2026-12-16) The shell with the controller diagram built and booted on the BC-250. The daemon resolved Portal to its Source keyboard preset. Pad input and the diagram still need the in-game pass. | 7a251e9 |
| F18 (2026-12-16) Game settings for the new emulators and Kyty. The BC-250 daemon returned the PS5 output choice for an existing RomM title. The new platforms need owned games for the first launch pass. | 7a251e9, 9f0e7e6 |
| F23 (2026-12-16) UEFI VM captured a clean installer, rejected a corrupt update and another disk, and kept three verified versions after a fourth import. UEFI BootNext started the on-disk installer and it restored fixture data offline. The full image reinstall and physical firmware pass remain. | c0977a4 |
| BC-250 package trust (2026-12-16) A disposable key and real pacman-key verified activation and mismatched-fingerprint rejection. Production activation awaits the release assets and public key. | c0977a4 |
| F12 (2026-12-15) Optional cloud sign-in and isolated backups. Simulated approvals tested. The BC-250 kept its active SSH destination with no cloud apps configured. | 5f225e0 |
| O7 (2026-12-15) Deck foreground, frame and journal guards. Verified locally with simulated failures. No Deck run yet. | 5d3fbef |
| B9 (changed, to check): Quit asks a Game Pass game to close (taskkill, 2 s), then ends its processes but leaves xodus-cli up to 90 s ("Saving to the cloud"). See B9 above for what is known about where the upload happens | 7ed5e18 |
| F13 (first part): Buttons: Match the names (default) / Match the positions, in System › Controllers; RetroArch's Nintendo systems get the by-name layer | 889b33a |
| B14 (part): ports can take their setup from a local recipe (`recipes/port-setup/*.json`) with JSON progress; Mario Kart Wii's recipe | 7a9b45a |
| B22 (likely fix): btusb autosuspend off (`system/modprobe.d/mudos-btusb.conf`) | 80d45c1 |
| Themes archived for v1 testing (user, 2026-12-15): only Liquid (default) and Blades are offered (Appearance, Mudos Desktop's USB creator). Aqua, Crossbar, Metalheart and Teletext are kept in the tree with `"archived": true` and their layouts stay compiled; aqua-glass still underlies every theme's tokens. A console set to an archived theme falls back to Liquid. Theming work (F4, F16, F20) covers Liquid and Blades only | c6210e9 |
| F21: window switches are covered. Gamescope now reports when the window in front has stayed the same for 1.2 s (at most 6 s while windows keep changing): the launch screen holds until then, so launchers and splash windows that come and go first are never seen, and a change of the game's window mid-session goes black until the new one settles; both fade out over 0.45 s. Logged as "cover: launch/switch". Seen on the console with Braid (its launcher window first): the launch screen held 12 s and lifted once the game's window had settled | 0e055ad |
| O6: checked, nothing to change: Mudos Desktop's onboarding calls the IGDB and SteamGridDB keys optional and recommended, skippable, as the console does, and its Available filter uses the same plain compatibility answers (Runs great, Runs well, Won't run) from compat.VERDICTS | (verified) |
| B6: the live installer joins the seeded Wi-Fi as soon as it starts (in the background, rescanning for it for up to about two minutes while the radio comes up), not when its Wi-Fi screen is reached; the screen then shows it connected. Needs the next ISO (round 2) | 1417caa |
| B7: Restart (or Power off) after installing no longer waits 90 s: the live system's stop timeout is 8 s, the installer service's 5 s, and the installer stops its gamepad thread and queues the restart (`--no-block`) before closing. Needs the next ISO (round 2) | 1417caa |
| F17 (and B13): what games share is fetched before any game needs it, in Downloads: Steam Linux Runtime 1.0/2.0/3.0 (Steam signed in), GE-Proton with umu's runtime, and the DirectX June 2010, VC++ 2015-2022 and d3dcompiler_47 redistributables into winetricks's cache (installed once into a scratch prefix through umu, which is then removed), queued after the library build and at each start for anything missing. Seen on the console: with d3dcompiler_47 moved aside, the job fetched it again in about a minute, byte for byte the same; the runtime and Proton jobs not yet seen (all were there). The splash still names any that a game installs itself (817d365) | 34b717c |
| P1: Amnesia (port) quits at once: its recipe ends it frozen (`quit = "at_once"`; it ignores SIGTERM and the close request, and saves at checkpoints). Timed on the console: Quit to closed in 0.1 s | 6cb8890 |
| B12: Home Saves from the seed needs no password (to check in round 2). When Mudos Desktop writes a seed (flash or save) and its own Home Saves is on, it makes the console a new key and adds it to the server with its own access (`restrict`, comment `mudos-console <date>`); the seed carries the key and the server's host key; the console installs them and turns Home Saves on once the server answers (retries 20 min; otherwise the one-password prompt, as before). Unit-tested; not yet run end to end (round 2) | 31705e4 |
| F1: quick pointer in a game: hold Guide and move the right stick; the right stick moves the pointer, A/RT click, B/LT right-click, until Guide is let go (then neither the guide nor the power menu opens; Guide held still is the power menu as before). The pads are grabbed meanwhile, so the game sees none of it. Seen on the console over Apotris with the virtual pad; onboarding's tips list it | 67ceba8 |
| B2: keyboard-and-mouse mode over a game grabs the pads (EVIOCGRAB) so the game no longer reads them; the shell reads the grabbed node itself through SDL's own mapping. Released when the guide opens or the mode changes. Seen on the console over Apotris: another reader of the pad saw 0 events while grabbed, 4 after; X/Y arrived as SDL's West/North. A pad SDL reads through hidraw (none on the BC-250) is not grabbed | ffb881d |
| B21: every theme's guide always has Frame generation while a game runs: its multiplier when on (A cycles it, live), "Off" otherwise; A then turns it on for that game, closes it and starts it again (framegen.turnOnAndRestart; it is set up at launch). Restart seen on the console over Apotris (about 1 s, back with it active) | 07a0eed |
| B18: Quit from the guide puts the Closing… cover up at once and keeps the controller in the shell while the game closes; the game is no longer shown or driven during its close grace | 07a0eed |
| F23 (built): System › Reset (Advanced) and the recovery menu offer Reset Mudos (settings and preferences cleared, games/saves/sign-ins/downloads kept, BC-250 to stock, setup again) and Factory restore (the console user's home, Wi-Fi, pairings, remote access, time zone and tuning erased; setup again); each asked twice, both restart. One root script, mudos-reset settings|factory, through mudos-helper, so recovery works without the console service | 7ecb28f |
| B17: Guide › Achievements shows whole rows only: the list starts at a row, ends at the last row that fits whole (the selected row opened to its description included), and moves a row at a time. Driven on the console over Apotris (opened, scrolled, X through the filters, no errors); not seen, as the guide's plane is left out of screenshots (O7) | c0f9e68 |
| B16: Library's filter chips no longer run under the LT/RT hints (in Liquid, which skips the fade, the chip row was not clipped); more room beside the hints; the Library's "installed · ready to play" count is gone. Seen in Blades; Liquid to check | 8fbb532 |
| F22 (most): the game page shows text whole (title set smaller when long, facts wrap, the description ends at a full stop); About this game has the full description and screenshots (store.media: Steam's or GOG's own, else IGDB's, else Steam's for the title), LB/RB to browse, A full screen; the store page and the Blades, Liquid and Home previews no longer cut titles. Seen on screen in Blades | 6943072 |
| B23: time zone in onboarding (after welcome; skipped when a seed set it) and System › Time zone: regions, then places with their offset now; set through mudos-helper (timezone:<Zone>, tzdata zones only). Suggested from a seed's zone (Mudos Desktop's seed carries its own), else the Wi-Fi regulatory country from `iw reg get` (iw added to the image; nothing sent out). Not yet seen on screen | 20da78b |
| B19: Available has no shelf for a system with nothing left to install, signed-in sources included (RomM's PS5 with GTA VI installed); it comes back with a new game. One rule (Sources.available) for every layout | 4c6e51b |
| B15 (notice): a failed install's notice goes when a later install of the same game succeeds, showing or queued (NoticeDialog.withdraw); it had stayed up, and was still there behind the launch screen | df044cd |
| F11 (resume): a RomM game of several files (or a folder of one) comes a file at a time (`?file_ids=`): a pause keeps the files done and the one in progress carries on from its .part; RomM's playlist is written as its zip had it. Over 500 files, or a server that answers with the zip, it is still one zip. Run on the console: Crash Bandicoot 2 paused at 40.9 MB and carried on from 40.9 MB | 10bfcaf |
| B20: Guide (Blades) showed two sets of disagreeing hints | d4bdfe7 |
| Bluetooth automatic pairing: controllers pair (a pairing agent for the controller being paired; BlueZ refused the Xbox Wireless Controller without one), the search keeps going until the screen closes, and Home takes the pad at once (it needed B). Retested by the user on the console, 2026-12-15 | 5306d67, 60dd20b, f687b9a |
| GTA VI (Kyty): the game comes to the front (window app id), Guide opens only the console's menu; GPU throttle 83/78 °C | a358067, 569ee7b, d9ea069 |
| The seed is applied once, not at every boot | e306d00 |
| F3: the 24-core step stays, labelled a stability check at stock (decided 2026-12-14) | 599ac32 |
| O2: GOG games get the redistributables their manifest lists (PhysX, Visual C++, DirectX…) installed in their prefix once, before the first start; Mirror's Edge now runs (seen on the console) | 2a3aede |
| P7: not a fault. Proton's script copies contrib/amdxcffx64.dll with `optional=True` ("redist versions may not have the contrib dir"); GE/nexus builds don't ship AMD's proprietary loader, so it logs the miss. Only games using AMD's own frame generation via that loader would care; Mudos's frame generation is Lossless Scaling | (none) |
| O3 (source only, closed 2026-12-15): RomM held a truncated Super Mario Odyssey NSP. The console detects it before downloading and explains why it cannot install. No Mudos fix outstanding. | e237070 |
| B8: a PS5 title that fails to load: Kyty started directly exits instead of showing its window, and the player is told why from its log (seen with a placeholder: "not a decrypted PS5 dump") | f2dee01 |
| F19: the native versions (recomps/ports) shelf in Available starts with View All like the store shelves (Y: See all); it opens a grid of all 318 (seen on the console) | 9301be1 |
| B1: processor speeds: stock is no config; steps are Stock / 3,500 efficient / 3,500 performance (undervolts, the only range the tool takes below per-board tuning); the helper fails loudly; trial rollback is stock. The console's stale 3,000 config was removed and the boot failure is gone; no speed applied or tested on the hardware | c8edf67 |
| P3: artwork for a big library ~4x faster (IGDB searches 10 per call, IGDB and SteamGridDB side by side, overlapping SteamGridDB calls at 10/s, slowing down on 429): 1.0 → 0.26 s a game on the console | 070f3b3 |
| F7: RomM sign-in takes an optional address at home, used whenever it answers (checked every 5 min in the background), the public one otherwise; adding it keeps the token | 51a24d5 |
| F11 (small first): a RomM or port download of 512 MB or less starts beside a big one in its store instead of waiting (Mario Kart DS finished while a 12 GB download ran, on the console) | f99b27d |
| O4: PSX multi-disc. A disc list with no discs on RomM (Valkyrie Profile) is marked unplayable with the reason (4a057ce); one naming discs the server lacks (Legend of Dragoon: 2 of 4) starts from those there, same save name (seen booting on the console) | 8b699a1 |
| F15: a RetroAchievements unlock is shown the moment RetroArch awards it (its log, at info, followed while the game runs); 75 s looks stay as fallback and for Steam/Epic/GOG. Follower seen attaching and ending on the console; an actual award not yet earned live | 466f861 |
| F14: Guide › Achievements (every theme) opens the running game's list: all / unlocked / locked, full description, rarity. Driven on the console in Apotris; its look over a game not seen (gamescope screenshots leave the overlay out); themed styling is F4 | 7c7ab07 |
| P5 (and likely P6): Aurelia configured and restarted once at start-up instead of once per request (five, under the catalogue read). Unit-tested (reproduces the five on the old code); not yet deployed (waits for a daemon restart) | 93dbdbf |
| F6: game cards show their store, or their system for emulated games (GBA, PS2…), left out where the page already says it. Checked on the console | bbe1210 |
| Steam games with both builds ask (numbered B14 in round 1; B14 is now Mario Kart Wii) *Install which version?* (Linux recommended, or Windows through Proton); the pick is kept per game; the game page says which version is installed. Sheet checked on the console (Alien: Isolation); the game-page line not yet seen on screen | 382487b |
| B5: onboarding's frame generation step asks Steam whether Lossless Scaling is owned while the library is held (the database is empty then). Unit-tested; Steam's list checked on the console; not yet seen in a fresh onboarding | c0c780e |
| P1 (most): Quit ends Wine services and runtime keepers once the game itself has closed, instead of waiting out the 6 s stop: Yooka-Laylee 2.1 s → 0.3 s, cloud save still synced | 6441359 |
| F11 (most): Downloads page: X pauses/resumes (what arrived is kept, across restarts too), Menu › Order: Download next (the running one pauses and goes after it), Move to front / back. Downloads that can't resume say so and aren't interrupted. Checked on the console with the virtual pad | be16105 |
| P4: art that fails to load (404) is remembered for the session and not asked for again; the next kind of art is used instead (cards, Home's hero, Liquid's backdrop). Builds and runs; a live 404 not reproduced in the check | 02dba8b |
| B11: Steam's own sign-in says "Opening Steam… Sign in on Steam's window", not "Starting Steam Linux Runtime…" (not tried live: it needs Steam signed out) | b4b7311 |
| P2: no "0 of 0" while a look-up starts (System › Lookups and the Metadata page say *Looking up…* until the count is known; the setup screen already did) | 4d7d5ea |
| F5: a Downloads tile in Quick Settings ("40% · 4 downloads"); A lists every download with its stage, percentage and speed, live; at Home, *Open Downloads* goes to the full page (over a game, only the list: a game never shows full Home) | 8d29cbd |
| B10: the shell quits cleanly on SIGTERM (0.2 s; SDL3 had taken the signal as a quit event the shell ignored) | 0b76261 |
| B4: guided tuning's 36-core step is really 36 (`0x1f,0x1f,0x0f,0x0f`; was 0x17 x4 = 32); a test checks every step's label against its mask. Not yet run on the hardware | 058960a |
| B15: `mudosd` stops in 0.5 s, not 90 s: stopping no longer waits on worker threads stuck on a download (asyncio.run joined the executor; a RomM download on a slow server never returned); the unit's stop is bounded at 15 s too | b0298be, 36660ea |
| First setup: the "Setting up your library" screen shows and the library builds after onboarding | 7290532 |
| The Steam client's sign-in window comes to the front | 9c2d889 |
| Menus with live data (BC-250 Hardware) no longer jump | a482757 |
| Downloads page no longer jumps; the selection follows its download | e69355e |
| RomM downloads cut short resume instead of starting over; no TypeError retry in installs | e237070 |
| Home Saves: "Finish setting up" asks for the password once; a failed retry shows its error (part 2 of B12) | 30e9cea |
| Steam DRM race: games start only once Valve's client has *signed in* (the old check passed ~20 s early); the quick-exit retry waits too | 0635cd1 |
| Steam installs the native Linux build when a game has one (Aurelia alone picked Windows for every game); a per-game platform set in Aurelia wins; Windows when there are no Linux depots | fa544ef |

### State of the BC-250 UAT console (2026-12-15)

The console was installed from v2026.12.13 and has been updated by hand from
`dev` since, so it is **not** what round 2 tests. Round 2 starts from fresh
images.

- **Shell:** built on the console from `dev` at 1f33524 (all shell changes
  up to the archived themes); theme Blades.
- **Daemon:** `dev`'s files at 1f33524 copied into `/usr/lib/mudos/daemon`
  (where the service runs from) and running.
- **By hand, not from an image:** btusb autosuspend off (also in
  `/etc/modprobe.d` now); RomM pointed at the server's LAN address; 8 CPU
  cores, 40 graphics cores, 3,500 MHz with an undervolt (guided tuning,
  paused: known-issues, *BC-250 guided tuning: state when paused*).
- **Leftovers to clean up:** `/root/ux` (the virtual pad, stopped), test
  scripts and screenshots in `/tmp`, `~mudos/.local/share/WiiCompiled` (a 2.6 GB
  partial Mario Kart Wii workspace from B14's test).
