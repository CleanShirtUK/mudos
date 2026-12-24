# UAT RC1 — ASRock BC-250 (factory restore path)

Update an existing BC-250 to the release candidate, bring it back to factory
state from **System › Reset**, verify the build again, and test every console feature on it. See
[README.md](README.md) for prerequisites, logs, the bug template and sign-off.

**Build under test:** `v2026.12.22-dev.8` (`8918058` or newer). For a bare-metal
reinstall use a fresh `mudos-bc250-*.iso` from `8918058` or newer.

**Hardware:** ASRock BC-250 with Mudos already installed from a BC-250 image
(so the on-disk `MUDOS-RECOVERY` partition exists), HDMI display, Ethernet or
Wi-Fi adapter, two or more controllers.

> **Note on factory restore.** Run BC-02 before BC-01 if the console is
> older than the build under test. The RC guards against older recovery
> installers with stale Limine entries by erasing in place. Fresh ISOs
> capture a fixed installer and write `/usr/lib/mudos/recovery-boot-safe`.
> If the recovery installer restores a different build, repeat BC-02
> before testing onboarding and games.
>
> Stress tests and tuning run the fans at full speed (loud). Suspend is not
> supported on the BC-250 (it can't wake), so there is no sleep test.

---

## A. Restore and update

### BC-01 — Factory restore from System › Reset
**Preconditions:** Console reaches Home. Note what's installed (a game, a
save, a sign-in) so you can confirm it's erased. Verify the RC is installed
(BC-02) and back up needed data before confirming. Check whether
`/usr/lib/mudos/recovery-boot-safe` exists and record which path applies.
1. **System › Reset › Factory restore**; read the warning about local data
   and the cloud/home-server saves. With a fresh recovery image and the
   marker present, confirm **Restart into installer**.
2. Fresh image path: in the on-disk installer press **Cancel**/restart
   once; Mudos must start normally with your data intact.
3. Fresh image path: repeat and confirm the reinstall with the network
   disconnected. Verify after restore that Limine's default entry points
   at the new root UUID and boots into onboarding twice.
4. Older image path (marker absent): disconnect the network and confirm
   factory restore. The first confirmation can erase immediately even if the
   UI offers to restart into the installer. Verify the updated guard erases
   in place and reboots into setup, keeping the existing installed build.
   Record the cancel/reinstall checks as N/A for this path.

**Pass:** Fresh ISO path cancels safely, reinstalls offline and boots using
the new root UUID. Older ISO path erases in place safely, without booting the
old installer. Both reach onboarding with previous local games, saves,
accounts, Wi-Fi and controller pairings cleared.
**Fail:** Restore needs network, fails verification, uses stale Limine root
UUID, drops into emergency mode, or leaves user data.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-02 — Update Mudos to the RC
**Preconditions:** Console reaches Home or setup; network access; no game running.
1. If setup is shown, finish minimal onboarding (network only, skip Steam
   and other accounts) to reach Home.
2. **System › Updates**: **Release channel** → *Following pre-releases (Dev)*;
   **Check for updates**.
3. If older than the RC, confirm the offered tag is the build under test;
   **Update Mudos**; when it says *The update is installed*, **Restart now**.
   If already on the RC, verify version/commit and record update as already
   applied.
4. **System › Updates** again: note the installed commit.
5. After the update, over SSH: `timedatectl` says *System clock synchronized:
   yes* and *NTP service: active*, on a console that had it off before.

**Pass:** Update installs while the console stays usable; after restart the
version/commit matches the release under test; **Update system** is listed
separately with its own package count.
**Fail:** Wrong tag offered, update fails (*The update did not finish*),
version unchanged after restart.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-03 — Onboarding (full)
**Preconditions:** RC verified after BC-01/BC-02; Steam Guard phone and store
accounts available. Use a signed-out Steam account/runtime for the two-code test.
1. **System › Reset › Reset Mudos** (*Settings back to the start, and setup
   again*) to re-run onboarding on the RC, or continue onboarding if still
   shown.
2. Connect Wi-Fi if needed. At Steam's single **Two Steam Guard approvals**
   step, check that it explains upfront why two independent approvals are
   needed for DRM games. Choose **Scan the two codes**; approve **Code 1 of
   2** (Aurelia, library/downloads) using Steam Guard on the phone.
3. Check the direct transition to **Code 2 of 2** (Valve DRM runtime).
   Check **Skip DRM runtime for now** (X) is visible and legible. Use Skip
   once; verify setup advances, then press B to return to Steam. Select
   **Scan code 2 of 2** and check the numbering is retained. Approve
   Code 2 from setup; it should return to
   onboarding immediately while Valve's hidden client bootstraps.
4. Finish remaining steps: time zone if requested, language/region,
   Accounts (sign in to stores; artwork keys via Companion), optional
   frame generation and BC-250 **Guided tuning** (choose **Not now** here).
   Check Ubisoft Connect and Battle.net runtime setup is deferred to first
   play or Accounts.
5. Finish the library build; check Steam's runtime status in Accounts
   and verify DRM launch in BC-24 once it is ready.
6. While going through setup, do the quick presses in
   [uat-steam-deck.md](uat-steam-deck.md) SD-08 (no PIN step here).

**Pass:** Every step is controller-driven, skippable where marked
*Optional*, and ends at Home; time and dates follow the chosen region.
Steam approvals are numbered in one unified step, with seamless transition,
working Skip and immediate advance after Code 2. Valve bootstraps silently
without a visible login window or blocking onboarding; Wine runtime sign-ins
are deferred.
**Fail:** Stuck step, keyboard required, settings lost, extra Steam runtime
step, missing Skip, visible Valve login or heavy runtime sign-in blocks setup.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## B. BC-250 hardware

### BC-10 — 8-core guided tuning
**Preconditions:** Onboarding completed; cooling working and console prepared to restart.
1. **System › BC-250 Hardware › Guided tuning** → **Start (restarts the
   console)**.
2. Let it turn on the spare cores (*Restarting to turn on the spare processor
   cores…*), run its tests and choose the next safe speed (**Press A for the
   next safe speed**).
3. After it finishes, check **Processor** shows 8 cores (16 threads) in
   **System › About this console**.

**Pass:** Console restarts by itself, tests complete (*Five minutes on all 16
threads; kept only if every result is right*), result is kept; if a step
fails it falls back and says so (*From the next full power-off the console
uses 6 cores.*).
**Fail:** Hang, unstable result kept, console won't boot afterwards (recovery
must offer *Try 8 cores again* / *Back to stock*).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-11 — 40 CU graphics and overclock
**Preconditions:** Onboarding completed; cooling working; a demanding game installed.
1. **BC-250 Hardware › Graphics cores**: enable the extra cores (40 CU) and
   restart when asked.
2. **Find a safe overclock** (*Faster speeds, kept only if stable and cool*).
3. Launch a demanding game with the **Performance overlay** (Detailed).

**Pass:** 40 CU reported after restart; overclock search completes and keeps
a stable value; game runs without artefacts; GPU throttles at 83 °C and
recovers by 78 °C.
**Fail:** Artefacts, GPU hang, value kept after a failed test.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-12 — Stock reset, fans and sensors
**Preconditions:** Hardware is tuned and a game is installed.
1. **BC-250 Hardware**: read **Processor temperature**, GPU temperature, **Fan**
   speed and **Power draw**.
2. Run a game for 5 minutes; watch fans ramp.
3. **Reset to safe settings** / **Reset to stock performance**; restart.

**Pass:** Temperatures in °C, plausible and updating; fan speed rises with
load; stock reset returns 6 cores / default graphics settings after the
restart.
**Fail:** Sensors blank or frozen, fans not responding, stock not restored.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## C. Games and stores

### BC-20 — Kyty PS5
**Preconditions:** PS5 dump available and sufficient free disk space.
1. **BC-250 Hardware › PS5 emulator › Install the PS5 emulator** (or **Get
   ready for PS5 games**); restart when it says *Ready for PS5 games after a
   restart*.
2. Add a PS5 game dump through Library setup; launch it.

**Pass:** Emulator installs (progress in **Downloads**), the game starts with
controller input, and quits from the Guide.
**Fail:** Install fails; game crash on start (attach the game's journal).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-21 — Game Pass
**Preconditions:** Xbox test account entitled to a PC Game Pass game with cloud saves.
1. **Accounts › Xbox**: fresh sign-in (scan code on phone).
   With a passkey-enabled Microsoft account, exercise embedded sign-in and
   select password, code or Authenticator.
2. Browse Game Pass games: titles show a **Game Pass** badge; install one.
3. Downloads run silently in **Downloads** (no pop-up windows); launch it
   directly from its page; play to a save point; **Quit game** from the Guide.
4. Relaunch: the cloud save is there (uploaded on quit, B9).
5. Disconnect the network, restart Mudos (power menu › Restart) and open
   the Library; reconnect.

**Pass:** Sign-in, badge, silent download, direct launch, save persisted
after quit + relaunch. Embedded sign-in offers an available non-passkey
method. Offline, the Game Pass games are still listed.
**Fail:** Forced passkey prompt, store window appears, launch goes through
a launcher UI, save lost.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-22 — EA, Ubisoft and Battle.net
**Preconditions:** EA, Ubisoft and Battle.net test accounts; a Connect runtime with
an expired/consumed saved login for the re-sign-in check. Record per-store results.
1. For each: fresh store sign-in from **System › Accounts**. Verify runtime
   setup for Ubisoft and Battle.net happens here or on first play, after
   onboarding (BC-03).
2. In Battle.net runtime sign-in, check the OSK opens automatically. Type
   with pad buttons, sticks and touchpad (where present); check that neither
   gamepad passthrough nor Wine hidraw input operates the launcher underneath.
   Press B to close only the keyboard, use Guide + X to reopen, and finish
   sign-in.
3. Use a Ubisoft runtime with a consumed/stale
   `ConnectSecureStorage.dat` (e.g. a transferred remember-me token
   already used on another machine). In **System › Accounts**, choose the
   runtime **Sign in to … again** row. Wait through splash/updater to the
   login form; the OSK should open once email has been clicked (Guide + X
   also opens it).
4. Type email with the OSK, press its **Tab** and type password. Verify
   the password field is clicked and takes the characters, then complete
   sign-in.
5. Install a game from each store, launch directly, quit. Find an EA Javelin
   title (e.g. *skate.* or *Battlefield*) in Available.

**Pass:** Sign-ins complete; downloads show in **Downloads** without launcher
windows; games start. Battle.net receives typed text only while the OSK is
up, with no underlying pad interactions. Stale Connect sign-in opens a
working login form; email and password take text and Tab clicks the next
field. The Javelin title shows an **Unsupported** badge with
the anti-cheat explanation (or offers a community client — BC-23).
**Fail:** Launcher UI blocks play; OSK leaks pad input; Connect exits after
two seconds with *reinstalling it may help* or email/password do not accept
OSK text; Javelin game offered as playable.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-23 — Community clients
**Preconditions:** Steam account owns the required titles and has sufficient disk space.
1. Open *skate.* (Steam). Its page offers **ReSkate** (*Offline play, Steam
   lobbies and community servers, with mods*). Install; first start signs in to
   Steam (QR) and downloads ~14 GB; launch.
2. Open *Titanfall 2*; install **Northstar**; launch and join a community
   server.

**Pass:** Both clients install and launch from Mudos; controller drives the
ReSkate pointer.
**Fail:** Client fails to install or start.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-24 — Steam, Epic, GOG basics
**Preconditions:** BC-03 Steam approvals completed; Epic and GOG signed in; native,
Proton and DRM Steam titles available.
1. Install and launch one native Linux and one Proton game from Steam, one
   Epic and one GOG game.
2. After BC-03 Code 2 approval and background runtime warm-up, launch an
   owned Steam DRM game. Quit via Guide and launch a different title right
   away; repeat with a fast-opening port/Flatpak if available.
3. Uninstall one of them from its page.

**Pass:** All launch and quit; Steam DRM works with the saved Valve login
without another prompt. Only one game runs at a time and the launch cover
lifts when the game's window appears. Uninstall frees the space
(**System › Storage**).
**Fail:** Any launch failure, visible Valve login, leftover game, or stuck
launch cover.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-25 — Multi-controller
**Preconditions:** Two or more pads connected (one Bluetooth).
1. Eden (Switch) *Mario Kart 8 Deluxe*: start with both pads, enter 2-player;
   both drive. Alt-Tab-like focus check: open and close the Guide, then a
   modal (Quick settings) — the game keeps input focus afterwards.
2. *Burnout 3* (native PC port / Xbox via emulation as installed): two players.
3. RetroArch (any 2-player system) and Dolphin (GameCube 2-player game).
4. A local co-op PC game from Steam.
5. **System › Controllers**: **Controller assignment** — swap players, then
   check **Button matching** (*Match the names* / *Match the positions*) on a
   Nintendo-layout game.
6. In a game using keyboard and mouse mode on a pad, hold a direction or
   button and unplug that pad (or turn it off).

**Pass:** Each player has their own pad in every emulator and PC game; after
the Guide or a modal closes the game keeps focus (no frozen input); unused
player slots don't grab input. An unplugged pad leaves no key or button
held down.
**Fail:** Pads duplicated or missing; focus lost after closing a modal; a
key stays held after unplugging.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-26 — Native ports and emulation
**Preconditions:** A supported native port and legally owned ROM files available.
1. Install one native port from **Ports** and launch it.
2. Add ROMs for two systems via Library setup / Companion upload; launch each.

**Pass:** Ports install and run; ROMs appear with artwork; save states/saves
persist after quitting.
**Fail:** Port fails, ROMs not scanned.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-27 — Your games (games you bring)
**Preconditions:** Companion paired from a computer (BC-32); a Linux game
folder, a Windows game as a `.zip` (with an `unins000.exe` beside the game's
exe if possible), a Windows installer `.exe`, a USB drive with a game folder,
and a Lutris script for a game you own (plus one containing an `execute:` step).
1. In the Companion page on the computer, under **Upload**, add the Linux
   folder (**Choose a folder**), then the `.zip` (**Choose a file**).
2. Add the installer `.exe`; in **Your games** press **Run installer** and
   finish it on the console.
3. Plug the USB drive into the console; use **From a USB drive on the
   console** to add its game.
4. Under **Lutris install script (optional)** paste the script and press
   **Install with this script**; then try the script with `execute:`.
5. Launch each game from the console's Library (source **Your games**); use
   **Edit** once to change the program that starts a game; quit from the Guide.
6. **Remove** one game.

**Pass:** Each game appears in the Library under **Your games**; Linux games
run natively and Windows games through Proton; the zip's game exe is picked,
not the uninstaller. The installer runs on screen and its program is found
afterwards. The `execute:` script is refused with a message. Remove deletes
only that game's folder.
**Fail:** Upload stalls or fails; wrong program picked; a Windows game won't
start; the `execute:` script is accepted; Remove leaves files or touches
other games.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-28 — Safety guards: quitting early, moving, uninstalling
**Preconditions:** Home Saves on (BC-34) or a Proton game with local saves;
a second drive or partition for game storage if available.
1. Launch a Proton game and, while it is still starting (before its window
   appears), open the Guide and **Quit game**. Launch it again.
2. Move an installed game to the other drive from its page; then try the same
   on a game whose install has not finished yet.
3. Play a Proton game, quit while offline (so its saves aren't uploaded),
   then uninstall it.

**Pass:** The early quit returns to Home and the next launch starts normally
(no lasting *Closing…* cover, no *A game is already starting.*). The finished
game moves and still launches; the unfinished one offers no Move until its
install path is known. Uninstall keeps the save data (the prefix stays, or a
copy appears under `Games/saves/snapshots`).
**Fail:** Console stuck until restart; a move deletes files outside the
game's folder; saves lost on uninstall.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## D. Shell features

### BC-30 — Themes, Guide overlays and Controls
**Preconditions:** Home reached; a game installed.
1. **System › Appearance**: switch **Liquid** → **Blades** → **Liquid**.
2. In a game, open the Guide: **Back to game**, Quick settings (**Performance
   overlay**, **Frame generation**, **Downloads**), **Controls** overlay
   (button map for the game), **Quit game**.

**Pass:** Themes apply without restart and survive a reboot; Guide opens over
every game in < 1 s, overlays readable, **Back to game** returns focus.
**Fail:** Guide fails to show over a game; theme reverts.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-31 — Available `Y: Search` and Native versions
**Preconditions:** Library built and at least one title has multiple available versions.
1. **Available**: press **Y**; search across all stores and systems.
2. Open a game that has several versions (e.g. emulated + native port); use
   **See All** on its native versions list.

3. Type a search with the on-screen keyboard and press **Done**.

**Pass:** Search covers everything uninstalled; **See All** lists every
version and each opens its page. **Done** closes the keyboard and nothing
else (no tile opens, no stray *A*).
**Fail:** Missing results; See All empty; the keyboard types into itself or
presses a tile.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-32 — Companion (phone QR + computer code)
**Preconditions:** Phone and computer on the console's network; test files available.
1. **Companion**: scan the QR with a phone; send a ROM or image (**Received …**).
2. On a computer: open the address, enter the 6-character **Pairing code**,
   send a file.
3. **Paired devices**: remove the phone (*It will need to scan a new code to
   send files again.*).

**Pass:** Both pair and transfer; removal revokes the phone.
**Fail:** Transfer fails; removed device still works.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-33 — Mods (F9)
**Preconditions:** Supported game and a compatible mod available.
1. On a supported game: **Manage mods › Mod store** (GameBanana/Thunderstore);
   search, **Install**, **Enable**, reorder (**Move up/down**), **Disable**,
   **Remove**.
2. **Import from Inbox** a mod sent via Companion.

**Pass:** Mods apply only when enabled; incompatible downloads are labelled;
removal cleans up.
**Fail:** Disabled mods still active; game broken after removal.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-34 — Home Saves (Google Drive and SSH)
**Preconditions:** Google account, test SSH server and a game with local saves available.
1. **System › Saves › Home Saves**: connect Google Drive; play a game with
   local saves only; quit; check the backup appears in Drive.
2. **Change server** → **Set up SSH server**: server, user name, password
   once (*Needs your password once*); check the **Server's key** fingerprint;
   switch (*Switched to … and copied saves from …*).
3. Delete the local save, reinstall the game: the save is pulled back.
4. Back out, then reopen **Home Saves**, then **Updates**, **Storage**,
   **Network** and **Remote access** (P8). Each shows waiting dots with only
   the Back hint until it loads, then its real state. None flashes *Not set
   up*, the SSH instructions or other placeholder values first. Once loaded,
   the list has focus and A works.

**Pass:** Backups appear on both services; switching copies saves; restore on
reinstall works; settings pages show dots, never placeholder values, while
loading.
**Fail:** Backup missing, password asked repeatedly, restore fails; a page
briefly shows *Not set up* or defaults, or no item has focus after loading.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-35 — Fluxer social and DMs
**Preconditions:** Fluxer account and a friend who can exchange test DMs are available.
1. **Accounts › Fluxer**: sign in (*Requesting a sign-in code from Fluxer…*).
2. **Friends**: see friends' presence; send and receive a DM; get a toast
   while in a game.

**Pass:** Sign-in, presence, DMs both ways, in-game toast.
**Fail:** DMs not delivered or no toast.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-36 — Sunshine streaming during gameplay
**Preconditions:** Moonlight device on the same network and a game installed.
1. **System › Streaming**: turn on; **Pair a device** — Moonlight shows a PIN;
   enter it (*Moonlight shows a PIN; enter it here*).
2. Start a game on the console; connect from Moonlight and play for 5 minutes.

**Pass:** Moonlight finds the console, streams video+audio with controller
input; the console's own display keeps working.
**Fail:** Stream black, input not forwarded, game crashes on connect.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## E. Updates, snapshots, housekeeping

### BC-40 — Decoupled Mudos vs System updates
**Preconditions:** Internet access; an available update or record the up-to-date
state when no update is offered.
1. **System › Updates**: **Update system** (*Operating system, drivers and
   system apps*); keep using the console while it runs.
2. Start a game during **Update Mudos**: it shows **Update after you quit**
   and waits.

**Pass:** The two update independently; Mudos waits for the game; both end
**Up to date**.
**Fail:** Update interrupts a running game.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-41 — Booted-snapshot permanent restore
**Preconditions:** An earlier bootable system snapshot exists; back up needed data.
1. After a system update, restart via **Reset › Show the boot menu on the next
   start**; boot an older snapshot.
2. **System › Updates**: *Running from Snapshot #N* → **Restore this snapshot
   permanently** → **Yes, restore and restart**.

**Pass:** The snapshot becomes the main system and the console restarts into
it; next normal boot uses it.
**Fail:** Restore fails or the console boots the old main system.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-42 — Housekeeping timers
**Preconditions:** Remote access enabled and an SSH client available.
1. Over SSH (enable **System › Remote access**) run:
   ```sh
   systemctl list-timers snapper-cleanup.timer paccache.timer
   cat /etc/systemd/system/paccache.service.d/mudos.conf
   ```

**Pass:** Both timers are enabled with a next run time; paccache keeps two
versions (`-rk2`).
**Fail:** Either timer inactive.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-43 — Final factory restore (clean-up)
**Preconditions:** Earlier cases recorded; test data backed up if needed.
1. Verify the build and recovery boot-safe marker as in BC-01. Repeat the
   applicable restore path to leave the console clean, or keep it for
   regression and mark this case N/A.

**Pass:** As BC-01; fresh recovery reinstall boots with the new Limine root
UUID, older install erases in place safely.
**Fail:** As BC-01; console fails to reach onboarding or retains local data.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-44 — Firewall and service recovery (SSH)
**Preconditions:** **System › Remote access** on; SSH from a computer on the
home network. Run before BC-43.
1. `sudo ufw status verbose`. Also `cat /usr/lib/mudos/release-signers`:
   it ends with the release key, fingerprint
   `SHA256:bGUVcXUIaRX7Dm+NqYb9H0/9XlBPfD9W0pm1cf2KpmA`
   (`grep -o 'ssh-ed25519 .*' /usr/lib/mudos/release-signers | ssh-keygen -lf -`
   shows it).
2. With a game closed, run `systemctl --user kill -s KILL mudosd` five times,
   a few seconds apart, and watch the console.

**Pass:** the release key is installed; ufw is active, denies incoming by default, and allows the
companion (8090), Sunshine, mDNS and SSH only from private (home network)
addresses. After each kill the console reconnects by itself within about
30 seconds; it never stays on a spinner, and if the service stays down for a
minute the recovery menu offers **Restart the console**.
**Fail:** no release key; ufw inactive or open to any address; the console stays
disconnected after the kills.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`
