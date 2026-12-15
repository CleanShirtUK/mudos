# Backlog

One line per item, most important first. The details (what was seen, the
cause, a suggested fix) are in [known-issues.md](known-issues.md), under the
heading given in brackets. Add new findings there, and a line here.

Last reviewed: 2026-12-14, after the BC-250 UAT run.

## Bugs: something works wrongly

| # | Item | Area | Details |
|---|---|---|---|
| B14 | Mario Kart WiiCompiled (port) never starts: Mudos runs its *setup* AppImage bare (it prints usage, exit 1). The tool builds the game from the disc (`install --game <rvz> --install-dir <dir> --skip-retro-wfc-payload --progress-json`; the console has clang, cmake, ninja) and then plays it with `launch-base`. Port recipes need a one-time setup step and run arguments for this | Ports | 2026-12-14, console |
| B15 | A failed download's error dialog ("Grand Theft Auto VI was not installed… stopped early") stays up after the retry succeeds, and shows again over the launch screen when the game is started. Seen 2026-12-15 with GTA VI (romm:3582). | Shell | The dialog should go when a later job for the same game succeeds. |
| B16 | Library's store filter row: the LT/RT hints sit on the end chips (RT covers the last one, "W…" read as "WRT"; LT presses against All). Give the hints their own space or scroll the chips between them. Also remove the summary text on the right ("1 installed · ready to play"). [Screenshot](uat-screens/b16-library-filter-hints.png) | Shell | User, UAT 2026-12-15 |
| B17 | Guide › Achievements: rows at the top and bottom of the list are cut off part-way. Show only whole rows: size the visible list to a whole number of rows (taking the expanded, selected row into account) and scroll a row at a time, so nothing is ever clipped. Seen in Apotris. No screenshot: gamescope's screenshot and kmsgrab both leave out the overlay plane the guide is drawn on (O7) | Shell | User, UAT 2026-12-15 |
| B18 | Quit from the Guide thaws the game for its close grace (up to 6 s) while the Guide is still drawn: the game plays on and reads the pad, so Guide navigation moves the game too. Seen 2026-12-15 in Skate 3 (RPCS3 hangs in its shutdown; fixed for PS3 with `quit = "at_once"`, ended frozen). Seen again in Amnesia (port): Quit showed the game for a few seconds before Home. For every other game: on Quit, hide the Guide at once and show a full-screen *Closing…* cover, and keep pad input from reaching the game during the grace (grab the pads, or hide them from the game's SDL) | Shell, daemon | User, UAT 2026-12-15 |
| B19 | Available: a platform whose games are all installed (PS5: GTA VI is its only game) still shows, as an empty or all-installed group. Hide a platform from Available entirely once nothing in it is left to install, in every layout (Blades, Tabs, Dashboard); it comes back when a new game appears on it | Shell | User, UAT 2026-12-15 |
| B20 | Guide (Blades) shows two sets of button hints that disagree: its own in the blade's foot ("Back to the game") and GuideMenu's shared bar ("Back to game", "Hold: Power"), because BladesGuide never set `hasHints`. Seen 2026-12-15 over Oddworld: Soulstorm. Other layouts checked: Dashboard, Tabs and XMB set it; Aqua, Liquid and Teletext draw none of their own. **Fix in dev, not yet on the console** | Shell | User, UAT 2026-12-15 |
| B21 | Guide: no Frame generation entry when the game started without it (Soulstorm, console setting off), so it can't be found or turned on from the guide. It is applied at launch (LSFGVK_PROFILE, and WoW64 for 32-bit Proton games), so it can't start mid-game. Show it always: "Frame generation: Off" › *Turn on and restart the game* (sets this game's mode to on, quits, relaunches), and the multiplier cycle when it's on. In every layout's guide (Blades and Tabs only show it when active; check the rest) | Shell, daemon | User, UAT 2026-12-15 |
| B22 | **Investigate:** intermittent Bluetooth "hiccups" with the Xbox Series pad (input stutters or drops for a moment), seen through UAT 2026-12-15; may be hardware. What the console says: the adapter is a Realtek RTL8761BU USB dongle (0bda:8771, `rtl8761bu_fw` 0xdfc6d922) on the xHCI's USB 2 half; no hci0 errors or timeouts in the kernel log this boot; the pad connects over LE (HID over GATT, `hid-microsoft`). Wi-Fi is on 5 GHz (ch 44, RTL8811AU), so 2.4 GHz Wi-Fi interference is unlikely; an Xbox 360 wireless receiver (2.4 GHz) is also plugged in. Next time it happens, note the time: then check `btmon` / `journalctl -k` around it. Candidates: dongle placement in or behind the case (a short USB extension clear of the metal), the 360 receiver, LE connection interval (`/sys/kernel/debug/bluetooth/hci0/conn_{min,max}_interval`, which handhelds lower for pads), USB autosuspend on the dongle | Hardware, system | User, UAT 2026-12-15 |
| B23 | **Time zone in onboarding (v1).** Installed systems had no `/etc/localtime` at all (the installer's comment said it set one; it didn't), which made FEZ's Mono crash at start (`TimeZoneNotFoundException`; fixed: UTC is now set at install and by `install.sh` on update when missing). Today nothing asks, so the clock shows UTC. Add a time zone step to onboarding (welcome, after Wi-Fi, before stores), preselecting the zone the network suggests without sending anything out, and the same choice in System › Date & time to change it later; applied with `timedatectl set-timezone` through mudos-helper. Seeds (Mudos Desktop) can carry the desktop's zone so a seeded install skips the step | Onboarding, system, shell | User, UAT 2026-12-15 |
| B2 | Keyboard-and-mouse mode still sends the controller to the game (menus and game move together) | Controllers | [Keyboard-and-mouse mode still sends the controller…] |
| B3 | The two spare CPU cores: **built, not yet run on the hardware.** BC-250 Hardware › Spare processor cores: mudos-coreunlock.efi (first in BootOrder) turns them on at every start, on trial until a 5-minute all-thread test with verified results passes; a failed eight-core start falls back to six and opens recovery (Reset to stock performance / Try 8 cores again). **Run on the console 2026-12-15:** 8 cores / 16 threads, entry first in BootOrder, start confirmed, the 5-minute test passed (CPU peak 81 °C, no machine-check errors). Now part 1 of guided tuning (restart, then the daemon runs the whole guide on the test screen). Left: the recovery path on purpose; the GPU clock misreport upstream describes after the unlock | BC-250 | [BC-250: the two spare CPU cores…] |
| B6 | Live installer: seeded Wi-Fi doesn't connect until the Wi-Fi screen | Installer | [Smaller findings…] |
| B7 | Live installer: restarting after install waits 90 s on a stop job | Installer | [Live installer: restart after installing…] |
| B9 | Game Pass: cloud-save upload after a Guide Quit may not run (unconfirmed; the user's test looked fine) | Game Pass | [Smaller findings…] |
| B12 | Home Saves from the seed: the console now says it is unfinished (4618014); still to do: Mudos Desktop puts a console key in the seed so no password is needed. Games without store cloud saves are not backed up until then | Saves | [Home Saves from the seed is only half set up…] |
| B13 | A game's first-run setup: the splash now names Steam runtime installs and ProtonFixes' redistributable downloads with MB so far (817d365; redistributables not yet seen live). Better still, fetch them beforehand (F17) | Launcher / Proton | [A game's first-run setup looks hung…] |

## Features and design changes

| # | Item | Area | Details |
|---|---|---|---|
| F1 | Quick pointer in games: hold Guide + right stick (Guide-hold alone stays the power menu) | Controllers | [In-game quick pointer…] |
| F2 | BC-250 tests (overclock, core unlock, guided tuning) on a full-screen progress page: real progress bar, B cancels. **Built 2026-12-15** (Bc250TestScreen: stage, progress, temperatures, B stops; guided tuning's steps and results); not yet seen on screen | BC-250 | [Smaller findings…], [BC-250 guided tuning: wants a real progress bar…] |
| F4 | **Rule: every surface Mudos draws follows the active theme's materials and conventions, in every theme.** Not only coloured by the theme: the same surface textures, backings and shapes as that theme's own guide menu (Blades' blade backing, Aqua's glass, Teletext's blocks…). Covers the guide's panels (Quick Settings, Friends, Achievements: in Blades the Achievements panel has no blade backing, UAT 2026-12-15), dialogs and sheets, notifications and toasts (F16), the no-controller and launch screens, Downloads, settings sub-pages, keyboards. To do: an audit of every Mudos-owned surface in each of the six themes, fixes, and a check that keeps it so (a test or lint that flags a surface not built from the theme's material components) **Blades guide (UAT 2026-12-15):** feels messy. The LB/RB hints should say what they do (switch between the guide and the Power blade), not stand bare; the glass backing of the foot band overlaps the whole menu instead of sitting under the hints. Clean up with the rest of this item. | Themes | User rule, 2026-12-15; [Smaller findings…] |
| F11 | Downloads: a RomM multi-file game (zipped on request, no ETag) can't resume after a pause; it starts over, and Pause says so. Hit in UAT 2026-12-15 on Mario Kart 8 Deluxe (3 files: base, update, DLC; 12 GB). **Fix:** fetch a multi-file game file by file, `GET /api/roms/{id}/content/{file_name}?file_ids={file_id}` into each file's sub-folder (`file_path` under the game's folder). Checked on RomM 5.4.1: a single file answers a Range with 206, a strong ETag and Last-Modified, so each file resumes; no zip to build or unpack either. Progress over the files' summed size. Pause, resume, move, Download next and small-beside-big are done (see the fixed table) | Downloads | [Smaller findings…] |
| F12 | Home Saves to common cloud services (Google Drive, Dropbox, OneDrive, any WebDAV) as well as an SSH server: sign in on the phone by QR, like Discord. rclone could carry it (it handles all of these); it would sit beside the SSH target in `homesaves.py`, with the same per-game folders, snapshots and before/after-play sync | Saves | User request, UAT 2026-12-14 |
| F13 | Controller face buttons: **by name by default** (the game's A is the pad's A, whatever the pad: Xbox, PlayStation, Nintendo), with a setting *Buttons: Match the names / Match the positions* (positions: a Nintendo game's A is the right-hand button, so on an Xbox pad it's B). Today RetroArch is mapped **by position** (`_retropad_binds`: SDL's bottom button → RetroPad B), so a SNES game's A is the Xbox pad's B, and a Nintendo pad depends on SDL's label handling. Needs in-depth testing across every runner (RetroArch, standalone emulators, Proton/Steam Input, Kyty, ports) and pad (Xbox, DualSense, Switch Pro, 8BitDo); per game override too | Controllers | User request, UAT 2026-12-14 |
| F13b | Per-game controller layouts for games with little or no pad support (Steam Input's job, which Mudos's Aurelia launches don't get): the pad mapped to keyboard and mouse for that game only, right stick as mouse with gyro-free aim tuning, menus usable. Start from Valve's official templates and community layouts where licensed; ship layouts for the common native Source / older games (Portal, Half-Life 2, Amnesia…); chosen automatically by game, editable from the guide; same name/position face-button rule as F13. UAT: Portal native runs well, but only its basic joystick option exists | Controllers | User request, UAT 2026-12-14 |
| F20 | Toasts can carry an image: the achievement's badge on an unlock (RetroAchievements and Steam give one), a game's art for downloads and installs, a friend's avatar. Optional per toast, drawn per theme. **After F4** (all surfaces themed), with F16 | Shell / Themes | User request, UAT 2026-12-15 |
| F21 | Window switches get a transition. A game's window appears instantly, and short-lived windows (launchers, setup and helper windows, Proton/Steam splash windows) flash on screen for a moment before the game's. Whenever gamescope's focused window is about to change (Home → game, game → game window, game → Home), cover it with a fade to black, about 2 s, held until the new window has drawn its first frames, then fade in; windows that come and go under the cover are never seen. Drawn by the shell on the overlay plane (it already sits above the game), driven by the launcher's focus changes; works with QUIET_WINDOWS (those never lift the cover). Theme-aware per F4 (black by default) | Shell, launcher | User, UAT 2026-12-15 |
| F22 | **Game details page needs work.** Text is truncated in many places. Rule: no text is ever cut mid-sentence; when a description is very long, end it after its last full sentence that fits (at a full stop), never with an ellipsis mid-word. The same for the facts (release date, genre, developer, publisher, players…): show them whole, wrapping or reflowing rather than eliding. Add the game's screenshots, or short trailers (micro-trailers, muted, looping) where the store has them (Steam, Epic, GOG, IGDB via RomM), browsable with the controller. Themed per F4 | Shell, metadata | User, UAT 2026-12-15 |
| F16 | Notifications drawn by each theme: in-game toasts, home toasts, the full notices and achievement unlocks styled like that theme's guide menu and panels (see F4), not one shared style | Themes | User request, UAT 2026-12-14 |
| F17 | First run of the console (beside the artwork fetch) installs what games share, so no game's first launch waits on it: the Steam Linux Runtimes (1.0 scout, 2.0 soldier, 3.0 sniper: Portal waited ~6 min on two of them, B13), the Proton / umu runtime in use, and the common redistributables cached once for every prefix (DirectX Jun2010 incl. XACT and d3dx9, VC++ 2015–2022, .NET where needed) so a game's ProtonFixes copy them locally instead of downloading at 41 KB/s. In the background with progress in Downloads, after the store lists; resumable; skipped for stores not signed in; new runtime versions refreshed by Updates | Setup / Launcher | User request, UAT 2026-12-14 |
| F18 | **Emulator settings in the guide, saved per game.** A *Game settings* panel in the guide (themed, F4) with each emulator's key settings: internal resolution, renderer, frame skip / speed hacks, shader cache, CPU timing, aspect ratio, controller type, memory cards, and the like, chosen per emulator (Flycast, PCSX2, Dolphin, RPCS3, Cemu, Ryujinx/Eden, PPSSPP, Kyty, RetroArch cores; Proton options for Windows games). Changes apply live where the emulator allows (RetroArch core options do; others restart the game, said so first), and save as a **profile for that game**, falling back to a per-system default, then Mudos's. Reset to defaults; profiles kept with the game's saves (Home Saves) so they follow the player. Built on the per-core options file Mudos now writes (`CORE_OPTIONS` in `emulation.py`, f92ab01), extended to standalone emulators' config files. Most needed for the demanding systems (PS3, Switch, Wii U, PS2) | Emulation / Guide | User request, UAT 2026-12-14 |

## Polish and performance

| # | Item | Area | Details |
|---|---|---|---|
| P1 | The Amnesia Redux port ignores SIGTERM *and* the window's close request (checked on the console): only its own menu quits it cleanly, so Quit ends it after 6 s. Wine/runtime leftovers are fixed (see the fixed table) | Launcher | [Smaller findings…] |

## From the overnight board and the earlier backlogs

Still open in `~/mudos-overnight/BOARD.md`, the Antigravity
`features_backlog.md` and `UX_REDESIGN_PROPOSALS.md` (2026-12-13). Everything
else there is done: all 40 polish items, UX P1–P8, features F0–F5.

| # | Item | Kind | Source |
|---|---|---|---|
| O1 | gamescope crashes (Vulkan paint thread in `libvulkan_radeon`) when a PipeWire screencast client connects *while a game runs*; the session dies. Mudos doesn't connect to that stream, but Steam recording / Remote Play do, and **Streaming (Sunshine) should be checked during a game** on the BC-250 | Bug / risk | BOARD, Claude 04:10 |
| O5 | 3 Genesis ROMs crash `genesis_plus_gx` (upstream core) | Upstream | BOARD, Deck stress |
| O6 | Mudos Desktop onboarding copy for P4 (optional IGDB/SteamGridDB keys) and P2 (plain compatibility labels), to match Console OS | Verify | BOARD, P2/P4 note |
| O7 | `deck_stress.py`: port the BC-250 harness's guards (fail a game with no captured frame; fail on gamescope / shell core dumps); kmsgrab instead of PipeWire capture during games | Test tooling | BOARD, Claude 04:10 |
| F8 | Mudos Desktop USB Creator: a Cancel button for the ISO download and the write | Feature (post-v1.0) | features_backlog.md |
| F9 | Built-in Mod Manager and per-game Mod Store (Thunderstore, Nexus, GameBanana / mod.io, Workshop) | Feature (post-v1.0) | features_backlog.md "F6" |
| F10 | Managed external launchers (Battle.net, EA App, Ubisoft Connect) in their own prefixes, games found and listed | Feature (post-v1.0) | features_backlog.md "F7" |

(The earlier backlog's F6–F8 are numbered F8–F10 here, after this list's F1–F7.)

## After v1

Bigger ideas, deliberately not for the first release.

| # | Idea | Area | Notes |
|---|---|---|---|
| L1 | **Shared settings that are known to work.** An online service players opt in to (off by default, asked once, revocable) that anonymously reports a game's settings profile (F18) with the frame rate it achieved (average, 1 % lows, stutter) and the hardware and software it ran on (CPU, GPU, RAM, driver, Mesa/Proton/emulator versions; no account, name or IP kept). Results pooled per game and configuration into known-good profiles, published as a public, read-only feed Mudos fetches: a new game starts from the best profile for this hardware, shown as *Recommended for your Steam Deck* and easy to undo. Needs: a privacy notice and data-retention policy, rate-limiting and outlier rejection, signed feed, works offline with a cached copy. **First target: the Steam Deck**: one fixed configuration with no CPU-core or CU unlocks to vary (the BC-250's unlocks and overclocks multiply its configurations), and the most reports. **Seed it once from ProtonDB**: a one-off job over ProtonDB's public report dumps (Deck reports, with their launch options, Proton versions and tweaks) to give baseline profiles for a wide range of games before any Mudos player reports anything; check the dumps' licence (ODbL: attribution, share-alike on the derived data) | Online / Emulation | User request, UAT 2026-12-14; builds on F18 |
| L2 | **Locale and translations.** Region formats (dates, numbers, units) from a locale picked in onboarding beside the time zone (B23), and the shell translated (Qt's qsTr/lupdate, one catalogue per language), with the language chosen there too. Today everything is en_US and English | Onboarding, shell, system | User, UAT 2026-12-15: post-v1 |

## Fixed on `dev`, not yet in an image

These need the next build. The BC-250 UAT console has some of them by hand
(see below).

| Fix | Commit |
|---|---|
| Bluetooth automatic pairing: controllers pair (a pairing agent for the controller being paired; BlueZ refused the Xbox Wireless Controller without one), the search keeps going until the screen closes, and Home takes the pad at once (it needed B). Retested by the user on the console, 2026-12-15 | 5306d67, 60dd20b, f687b9a |
| GTA VI (Kyty): the game comes to the front (window app id), Guide opens only the console's menu; GPU throttle 83/78 °C | a358067, 569ee7b, d9ea069 |
| The seed is applied once, not at every boot | e306d00 |
| F3: the 24-core step stays, labelled a stability check at stock (decided 2026-12-14) | 599ac32 |
| O2: GOG games get the redistributables their manifest lists (PhysX, Visual C++, DirectX…) installed in their prefix once, before the first start; Mirror's Edge now runs (seen on the console) | 2a3aede |
| P7: not a fault. Proton's script copies contrib/amdxcffx64.dll with `optional=True` ("redist versions may not have the contrib dir"); GE/nexus builds don't ship AMD's proprietary loader, so it logs the miss. Only games using AMD's own frame generation via that loader would care; Mudos's frame generation is Lossless Scaling | (none) |
| O3: re-tested. RomM's own *Super Mario Odyssey* NSP on margaret is truncated (its PFS0 table needs 5,611,009,601 bytes; the file has 1,274,019,840): the console had downloaded all of it. Install is now refused before downloading, saying RomM's copy is incomplete (5.6 GB expected, 1.3 GB there). **Replace the file on margaret.** | e237070 |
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
| B14: Steam games with both builds ask *Install which version?* (Linux recommended, or Windows through Proton); the pick is kept per game; the game page says which version is installed. Sheet checked on the console (Alien: Isolation); the game-page line not yet seen on screen | 382487b |
| B5: onboarding's frame generation step asks Steam whether Lossless Scaling is owned while the library is held (the database is empty then). Unit-tested; Steam's list checked on the console; not yet seen in a fresh onboarding | c0c780e |
| P1 (most): Quit ends Wine services and runtime keepers once the game itself has closed, instead of waiting out the 6 s stop: Yooka-Laylee 2.1 s → 0.3 s, cloud save still synced | 6441359 |
| F11 (most): Downloads page: X pauses/resumes (what arrived is kept, across restarts too), Menu › Order: Download next (the running one pauses and goes after it), Move to front / back. Downloads that can't resume say so and aren't interrupted. Checked on the console with the virtual pad | be16105 |
| P4: art that fails to load (404) is remembered for the session and not asked for again; the next kind of art is used instead (cards, Home's hero, Liquid's backdrop). Builds and runs; a live 404 not reproduced in the check | 02dba8b |
| B11: Steam's own sign-in says "Opening Steam… Sign in on Steam's window", not "Starting Steam Linux Runtime…" (not tried live: it needs Steam signed out) | b4b7311 |
| P2: no "0 of 0" while a look-up starts (System › Lookups and the Metadata page say *Looking up…* until the count is known; the setup screen already did) | 4d7d5ea |
| F5: a Downloads tile in Quick Settings ("40% · 4 downloads"); A lists every download with its stage, percentage and speed, live; at Home, *Open Downloads* goes to the full page (over a game, only the list: a game never shows full Home) | 8d29cbd |
| B10: the shell quits cleanly on SIGTERM (0.2 s; SDL3 had taken the signal as a quit event the shell ignored) | 0b76261 |
| B4: guided tuning's 36-core step is really 36 (`0x1f,0x1f,0x0f,0x0f`; was 0x17 x4 = 32); a test checks every step's label against its mask. Not yet run on the hardware | 058960a |
| B15: `mudosd` stops in 0.5 s, not 90 s: stopping no longer waits on worker threads stuck on a download (asyncio.run joined the executor; a RomM download on a slow server never returned) | b0298be |
| First setup: the "Setting up your library" screen shows and the library builds after onboarding | 7290532 |
| The Steam client's sign-in window comes to the front | 9c2d889 |
| Menus with live data (BC-250 Hardware) no longer jump | a482757 |
| Downloads page no longer jumps; the selection follows its download | e69355e |
| RomM downloads cut short resume instead of starting over; no TypeError retry in installs | e237070 |
| Home Saves: "Finish setting up" asks for the password once; a failed retry shows its error (part 2 of B12) | 30e9cea |
| Steam DRM race: games start only once Valve's client has *signed in* (the old check passed ~20 s early); the quick-exit retry waits too | 0635cd1 |
| Steam installs the native Linux build when a game has one (Aurelia alone picked Windows for every game); a per-game platform set in Aurelia wins; Windows when there are no Linux depots | fa544ef |

### State of the BC-250 UAT console (2026-12-14)

- **Shell:** built on the console from `dev` (includes 9c2d889, a482757,
  e69355e, 30e9cea); the previous binary is `/usr/bin/mudos-shell.before-menufix`.
- **Daemon:** today's files are copied into `/usr/lib/mudos/daemon` (where
  the service actually runs from; not `/opt/mudos`), but they only take
  effect when `mudosd` restarts. Restart it between downloads.
- **RomM address:** changed by hand to `http://192.168.0.197:8090`.
- **Processor speed:** `/etc/bc250-smu-oc.conf` holds 3,000 MHz, so
  `bc250-smu-oc.service` fails at boot (B1). Harmless.
