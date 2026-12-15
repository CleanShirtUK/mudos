# Backlog

One line per item, most important first. The details (what was seen, the
cause, a suggested fix) are in [known-issues.md](known-issues.md), under the
heading given in brackets. Add new findings there, and a line here.

Last reviewed: 2026-12-15, guided tuning paused (B3).

## Bugs: something works wrongly

| # | Item | Area | Details |
|---|---|---|---|
| B14 | Mario Kart Wii (WiiCompiled port): **built, the full build not yet run.** A recipe (recipes/port-setup) now gives the port its setup and start, as a recomplauncher.json would: install runs `WiiCompiled-Setup install --game <disc> --install-dir <port>/game --progress-json` (its progress shown on the install) and Play starts the built `WiiCompiled`. On the console the disc was accepted and extracted and translation began (stopped there: the build runs every core for a long while, loud). Still to do: one full install (reinstall the port) and a race | Ports | 2026-12-14, console |
| B22 | **Likely fixed, to confirm:** the adapter's USB autosuspend is now off (`options btusb enable_autosuspend=0`, system/modprobe.d; it was `auto` with a 2 s delay, so a pad held still let the adapter sleep and the next press waited for it to wake). Applied on the console by hand (and at next boot). Before that: intermittent Bluetooth "hiccups" with the Xbox Series pad (input stutters or drops for a moment), seen through UAT 2026-12-15; may be hardware. What the console says: the adapter is a Realtek RTL8761BU USB dongle (0bda:8771, `rtl8761bu_fw` 0xdfc6d922) on the xHCI's USB 2 half; no hci0 errors or timeouts in the kernel log this boot; the pad connects over LE (HID over GATT, `hid-microsoft`). Wi-Fi is on 5 GHz (ch 44, RTL8811AU), so 2.4 GHz Wi-Fi interference is unlikely; an Xbox 360 wireless receiver (2.4 GHz) is also plugged in. Next time it happens, note the time: then check `btmon` / `journalctl -k` around it. Candidates: dongle placement in or behind the case (a short USB extension clear of the metal), the 360 receiver, LE connection interval (`/sys/kernel/debug/bluetooth/hci0/conn_{min,max}_interval`, which handhelds lower for pads), USB autosuspend on the dongle | Hardware, system | User, UAT 2026-12-15 |
| B3 | The two spare CPU cores, and guided tuning around them: **built and run on the console; paused 2026-12-15** (fan noise during the user's calls). Works: 8 cores / 16 threads, the core test, recovery on a failed start (Reset to stock performance), the guide's restart-and-resume, the full-screen test view. Left: re-run the guide on 8 cores with the sustained-heat rule (f6f05ea; the last run stopped at Efficient on a one-reading 85 °C spike); see whether home shows before the test screen after the restart (next fresh install); the GPU clock misreport upstream describes | BC-250 | [BC-250 guided tuning: state when paused (2026-12-15)] |
| B9 | Game Pass: cloud-save upload after a Guide Quit may not run (unconfirmed; the user's test looked fine) | Game Pass | [Smaller findings…] |

## Features and design changes

| # | Item | Area | Details |
|---|---|---|---|
| F2 | BC-250 tests (overclock, core unlock, guided tuning) on a full-screen progress page: real progress bar, B cancels. **Built 2026-12-15** (Bc250TestScreen: stage, progress, temperatures, B stops; guided tuning's steps and results); not yet seen on screen | BC-250 | [Smaller findings…], [BC-250 guided tuning: wants a real progress bar…] |
| F4 | **Rule: every surface Mudos draws follows the active theme's materials and conventions, in every theme.** Not only coloured by the theme: the same surface textures, backings and shapes as that theme's own guide menu (Blades' blade backing, Aqua's glass, Teletext's blocks…). Covers the guide's panels (Quick Settings, Friends, Achievements: in Blades the Achievements panel has no blade backing, UAT 2026-12-15), dialogs and sheets, notifications and toasts (F16), the no-controller and launch screens, Downloads, settings sub-pages, keyboards. To do: an audit of every Mudos-owned surface in each of the six themes, fixes, and a check that keeps it so (a test or lint that flags a surface not built from the theme's material components) **Blades guide (UAT 2026-12-15):** feels messy. The LB/RB hints should say what they do (switch between the guide and the Power blade), not stand bare; the glass backing of the foot band overlaps the whole menu instead of sitting under the hints. Clean up with the rest of this item. | Themes | User rule, 2026-12-15; [Smaller findings…] |
| F12 | Home Saves to common cloud services (Google Drive, Dropbox, OneDrive, any WebDAV) as well as an SSH server: sign in on the phone by QR, like Discord. rclone could carry it (it handles all of these); it would sit beside the SSH target in `homesaves.py`, with the same per-game folders, snapshots and before/after-play sync | Saves | User request, UAT 2026-12-14 |
| F13 | Controller face buttons: **by name by default** (the game's A is the pad's A, whatever the pad: Xbox, PlayStation, Nintendo), with a setting *Buttons: Match the names / Match the positions* (positions: a Nintendo game's A is the right-hand button, so on an Xbox pad it's B). Today RetroArch is mapped **by position** (`_retropad_binds`: SDL's bottom button → RetroPad B), so a SNES game's A is the Xbox pad's B, and a Nintendo pad depends on SDL's label handling. Needs in-depth testing across every runner (RetroArch, standalone emulators, Proton/Steam Input, Kyty, ports) and pad (Xbox, DualSense, Switch Pro, 8BitDo); per game override too | Controllers | User request, UAT 2026-12-14 |
| F13b | Per-game controller layouts for games with little or no pad support (Steam Input's job, which Mudos's Aurelia launches don't get): the pad mapped to keyboard and mouse for that game only, right stick as mouse with gyro-free aim tuning, menus usable. Start from Valve's official templates and community layouts where licensed; ship layouts for the common native Source / older games (Portal, Half-Life 2, Amnesia…); chosen automatically by game, editable from the guide; same name/position face-button rule as F13. UAT: Portal native runs well, but only its basic joystick option exists | Controllers | User request, UAT 2026-12-14 |
| F20 | Toasts can carry an image: the achievement's badge on an unlock (RetroAchievements and Steam give one), a game's art for downloads and installs, a friend's avatar. Optional per toast, drawn per theme. **After F4** (all surfaces themed), with F16 | Shell / Themes | User request, UAT 2026-12-15 |
| F21 | Window switches get a transition. A game's window appears instantly, and short-lived windows (launchers, setup and helper windows, Proton/Steam splash windows) flash on screen for a moment before the game's. Whenever gamescope's focused window is about to change (Home → game, game → game window, game → Home), cover it with a fade to black, about 2 s, held until the new window has drawn its first frames, then fade in; windows that come and go under the cover are never seen. Drawn by the shell on the overlay plane (it already sits above the game), driven by the launcher's focus changes; works with QUIET_WINDOWS (those never lift the cover). Theme-aware per F4 (black by default) | Shell, launcher | User, UAT 2026-12-15 |
| F22 | **Game details page: the rest.** Done (see fixed): whole text on the game page, the store page and the home previews; About this game with screenshots. Left: (1) short trailers: Steam's movies, muted and looping, need QtMultimedia (qt6-multimedia is not on the image; add it, then a Video in GameAboutPage); (2) about 45 other texts across the shell still elide (list rows, cards, chips): go through them, wrapping or setting smaller where a reader loses words; (3) the facts line can end a line on its "·" separator | Shell, metadata | User, UAT 2026-12-15 |
| F23 | **Reset and Factory restore: run for real.** Built (see fixed), walked to the last confirmation on the console and cancelled; neither has run on hardware. Also decide: Factory restore today erases everything of the player's and starts at setup on the installed system; a console has no installer on its disk (no snapper baseline either), so going back to the installer itself would need the installer kept on the disk or a USB stick | System / Recovery | User request, UAT 2026-12-15 |
| F16 | Notifications drawn by each theme: in-game toasts, home toasts, the full notices and achievement unlocks styled like that theme's guide menu and panels (see F4), not one shared style | Themes | User request, UAT 2026-12-14 |
| F18 | **Emulator settings in the guide, saved per game.** A *Game settings* panel in the guide (themed, F4) with each emulator's key settings: internal resolution, renderer, frame skip / speed hacks, shader cache, CPU timing, aspect ratio, controller type, memory cards, and the like, chosen per emulator (Flycast, PCSX2, Dolphin, RPCS3, Cemu, Ryujinx/Eden, PPSSPP, Kyty, RetroArch cores; Proton options for Windows games). Changes apply live where the emulator allows (RetroArch core options do; others restart the game, said so first), and save as a **profile for that game**, falling back to a per-system default, then Mudos's. Reset to defaults; profiles kept with the game's saves (Home Saves) so they follow the player. Built on the per-core options file Mudos now writes (`CORE_OPTIONS` in `emulation.py`, f92ab01), extended to standalone emulators' config files. Most needed for the demanding systems (PS3, Switch, Wii U, PS2) | Emulation / Guide | User request, UAT 2026-12-14 |

## Polish and performance

| # | Item | Area | Details |
|---|---|---|---|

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
| B6: the live installer joins the seeded Wi-Fi as soon as it starts (in the background, rescanning for it for up to about two minutes while the radio comes up), not when its Wi-Fi screen is reached; the screen then shows it connected. Needs the next ISO (round 2) | B6/B7 commit |
| B7: Restart (or Power off) after installing no longer waits 90 s: the live system's stop timeout is 8 s, the installer service's 5 s, and the installer stops its gamepad thread and queues the restart (`--no-block`) before closing. Needs the next ISO (round 2) | B6/B7 commit |
| F17 (and B13): what games share is fetched before any game needs it, in Downloads: Steam Linux Runtime 1.0/2.0/3.0 (Steam signed in), GE-Proton with umu's runtime, and the DirectX June 2010, VC++ 2015-2022 and d3dcompiler_47 redistributables into winetricks's cache (installed once into a scratch prefix through umu, which is then removed), queued after the library build and at each start for anything missing. Seen on the console: with d3dcompiler_47 moved aside, the job fetched it again in about a minute, byte for byte the same; the runtime and Proton jobs not yet seen (all were there). The splash still names any that a game installs itself (817d365) | 34b717c |
| P1: Amnesia (port) quits at once: its recipe ends it frozen (`quit = "at_once"`; it ignores SIGTERM and the close request, and saves at checkpoints). Timed on the console: Quit to closed in 0.1 s | 6cb8890 |
| B12: Home Saves from the seed needs no password. When Mudos Desktop writes a seed (flash or save) and its own Home Saves is on, it makes the console a new key and adds it to the server with its own access (`restrict`, comment `mudos-console <date>`); the seed carries the key and the server's host key; the console installs them and turns Home Saves on once the server answers (retries 20 min; otherwise the one-password prompt, as before). Unit-tested; not yet run end to end (round 2) | 31705e4 |
| F1: quick pointer in a game: hold Guide and move the right stick; the right stick moves the pointer, A/RT click, B/LT right-click, until Guide is let go (then neither the guide nor the power menu opens; Guide held still is the power menu as before). The pads are grabbed meanwhile, so the game sees none of it. Seen on the console over Apotris with the virtual pad; onboarding's tips list it | 67ceba8 |
| B2: keyboard-and-mouse mode over a game grabs the pads (EVIOCGRAB) so the game no longer reads them; the shell reads the grabbed node itself through SDL's own mapping. Released when the guide opens or the mode changes. Seen on the console over Apotris: another reader of the pad saw 0 events while grabbed, 4 after; X/Y arrived as SDL's West/North. A pad SDL reads through hidraw (none on the BC-250) is not grabbed | ffb881d |
| B21: every theme's guide always has Frame generation while a game runs: its multiplier when on (A cycles it, live), "Off" otherwise; A then turns it on for that game, closes it and starts it again (framegen.turnOnAndRestart; it is set up at launch). Restart seen on the console over Apotris (about 1 s, back with it active) | 07a0eed |
| B18: Quit from the guide puts the Closing… cover up at once and keeps the controller in the shell while the game closes; the game is no longer shown or driven during its close grace | 07a0eed |
| F23 (built): System › Reset (Advanced) and the recovery menu offer Reset Mudos (settings and preferences cleared, games/saves/sign-ins/downloads kept, BC-250 to stock, setup again) and Factory restore (the console user's home, Wi-Fi, pairings, remote access, time zone and tuning erased; setup again); each asked twice, both restart. One root script, mudos-reset settings|factory, through mudos-helper, so recovery works without the console service | (this commit) |
| B17: Guide › Achievements shows whole rows only: the list starts at a row, ends at the last row that fits whole (the selected row opened to its description included), and moves a row at a time. Driven on the console over Apotris (opened, scrolled, X through the filters, no errors); not seen, as the guide's plane is left out of screenshots (O7) | (this commit) |
| B16: Library's filter chips no longer run under the LT/RT hints (in Liquid, which skips the fade, the chip row was not clipped); more room beside the hints; the Library's "installed · ready to play" count is gone. Seen in Blades; Liquid to check | (this commit) |
| F22 (most): the game page shows text whole (title set smaller when long, facts wrap, the description ends at a full stop); About this game has the full description and screenshots (store.media: Steam's or GOG's own, else IGDB's, else Steam's for the title), LB/RB to browse, A full screen; the store page and the Blades, Liquid and Home previews no longer cut titles. Seen on screen in Blades | (this commit) |
| B23: time zone in onboarding (after welcome; skipped when a seed set it) and System › Time zone: regions, then places with their offset now; set through mudos-helper (timezone:<Zone>, tzdata zones only). Suggested from a seed's zone (Mudos Desktop's seed carries its own), else the Wi-Fi regulatory country from `iw reg get` (iw added to the image; nothing sent out). Not yet seen on screen | (this commit) |
| B19: Available has no shelf for a system with nothing left to install, signed-in sources included (RomM's PS5 with GTA VI installed); it comes back with a new game. One rule (Sources.available) for every layout | (this commit) |
| B15 (notice): a failed install's notice goes when a later install of the same game succeeds, showing or queued (NoticeDialog.withdraw); it had stayed up, and was still there behind the launch screen | (this commit) |
| F11 (resume): a RomM game of several files (or a folder of one) comes a file at a time (`?file_ids=`): a pause keeps the files done and the one in progress carries on from its .part; RomM's playlist is written as its zip had it. Over 500 files, or a server that answers with the zip, it is still one zip. Run on the console: Crash Bandicoot 2 paused at 40.9 MB and carried on from 40.9 MB | (this commit) |
| B20: Guide (Blades) showed two sets of disagreeing hints | d4bdfe7 |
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
