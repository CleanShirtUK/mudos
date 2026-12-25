# UAT RC1 — ASRock BC-250 (factory restore path)

Update an existing BC-250 to the release candidate, bring it back to factory
state from **System › Advanced › Reset**, verify the build again, and test every console feature on it. See
[README.md](README.md) for prerequisites, logs, the bug template and sign-off.

**Build under test:** `v2026.12.25-dev.12` (`9cc8425e` or newer). Build Desktop
and a fresh `mudos-bc250-*.iso` from the same commit; record the actual tag,
commit and image.

**Hardware:** ASRock BC-250 with Mudos already installed from a BC-250 image
(so the on-disk `MUDOS-RECOVERY` partition exists), HDMI display, Ethernet or
Wi-Fi adapter, two or more controllers.

> **Note on factory restore.** Run BC-02 before BC-01 if the console is
> older than the build under test. The RC guards against older recovery
> installers with stale Limine entries by erasing in place. Fresh ISOs
> capture a fixed installer and write `/usr/lib/mudos/recovery-boot-safe`.
> Check which option appears under **System › Advanced › Reset**. If the installer restores
> a different build, repeat BC-02 before testing setup and games.
>
> Stress tests and tuning run the fans at full speed (loud). Suspend is not
> supported on the BC-250 (it can't wake), so there is no sleep test.

---

## A. Restore and update

### BC-01 — Factory restore from System › Advanced › Reset
**Preconditions:** Console reaches Home. Note what's installed (a game, a
save, a sign-in) so you can confirm it's erased. Verify the RC is installed
(BC-02) and back up needed data before confirming. Check for both files in `/usr/lib/mudos/`,
`recovery-installed` and `recovery-boot-safe`. Record which reset option appears.
1. In **System › Advanced › Reset**, choose **Reinstall Mudos** if both files exist. Otherwise, choose **Erase everything**.
   Check the warning about local data and copies online or on a home computer.
   For **Reinstall Mudos**, select **Restart**. For **Erase everything**, wait until step 4 to confirm.
2. Fresh image path: in the on-disk installer press **Cancel**/restart
   once; Mudos must start normally with your data intact.
3. Fresh image path: repeat and confirm the reinstall with the network
   disconnected. Check that Limine's default entry uses the new root UUID
   and that the console starts setup twice.
4. If either file is missing, disconnect the network. Choose **Erase everything**,
   then **Continue** and **Erase everything and restart**. Check that Mudos
   erases data in place, keeps the installed build and restarts setup. Record the installer checks as N/A for this path.

**Pass:** Fresh ISO path cancels safely, reinstalls offline and boots using
the new root UUID. Older ISO path erases in place safely, without booting the
old installer. Both reach onboarding with previous local games, saves,
accounts, Wi-Fi and controller pairings cleared.
**Fail:** Restore needs network, fails verification, uses stale Limine root
UUID, drops into emergency mode, or leaves user data.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-02 — Update Mudos to the RC
**Preconditions:** Console reaches Home or setup; network access; no game running.
1. During setup, get online. At **Steam**, choose **Skip for now**.
   At **Your accounts**, press **Menu** for **Continue**. Finish setup to reach Home.
2. In **System › Console › Updates**, set **Get early versions** to **On**. Choose **Check for updates**.
3. If older than the RC, confirm the offered tag is the build under test;
   choose **Update Mudos**. Look for *Update installed* and choose **Restart now** if asked.
   If already on the RC, verify version/commit and record update as already
   applied.
4. Check **System › Console › About this console › Version**. Match it to the release notes and record the commit.
5. After the update, over SSH: `timedatectl` says *System clock synchronized:
   yes* and *NTP service: active*, on a console that had it off before.

**Pass:** Update installs while the console stays usable; after restart the
version/commit matches the release under test; **Update system** is listed
separately with its own package count.
**Fail:** Wrong tag offered, update fails (*The update did not finish. Try again later.*),
version unchanged after restart.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-03 — Onboarding (full)
**Preconditions:** RC verified after BC-01/BC-02; Steam Guard phone and store
accounts available. Use a signed-out Steam account/runtime for the two-code test.
1. If setup is closed, open **System › Advanced › Reset › Reset settings**. Choose **Continue**, then **Reset and restart**.
2. At **Welcome**, choose **Connect to Wi-Fi** if needed and **Get started**. On **Steam**, check for
   the two approvals. Choose **Scan the codes**. Approve **Code 1 of 2**
   in the Steam app on your phone for the library and downloads.
3. Check that **Code 2 of 2** appears next. Steam uses this code to start protected games.
   Check that **Skip for now** is clear. Press **X**
   once. Check that setup moves on. Press **B** to return to **Steam**. Choose
   **Scan the second code** and check for **Code 2 of 2**. Approve it.
   Check that setup continues immediately while Steam starts in the background.
4. Finish **Time zone** if shown, then **Dates and numbers** and **Your accounts**.
   Sign in to stores. Press **Y** for **Type on your phone** to enter artwork keys. Press **Menu** for **Continue**.
   (removed: setup has no frame generation step)
   At **BC-250 tuning**, choose **Skip for now**.
   Check that Ubisoft Connect and Battle.net show **Set up on first play**.
   Finish their sign-ins on first play or in **System › Accounts and saves › Accounts**.
5. Select **Start playing** at **Ready to play**. Wait for **All set** or press **A** for **Start playing** when offered.
   Check **For games that check with Steam** in **System › Accounts and saves › Accounts**. Check that a protected game starts in BC-24 once Steam is **Ready**.
6. While going through setup, do the quick presses in
   SD-08 in [uat-steam-deck.md](uat-steam-deck.md) (no PIN step here).

**Pass:** Every step is controller-driven, can be skipped where offered, and ends at Home; time and dates follow the chosen region.
Steam approvals are numbered in one unified step, with seamless transition,
working **Skip for now** and immediate advance after Code 2. Valve bootstraps silently
without a visible login window or blocking onboarding; Wine runtime sign-ins
are deferred.
**Fail:** Stuck step, keyboard required, settings lost, extra Steam runtime
step, missing **Skip for now**, visible Valve login or heavy runtime sign-in blocks setup.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## B. BC-250 hardware

### BC-10 — 8-core guided tuning
**Preconditions:** Onboarding completed; cooling working and console prepared to restart.
1. Open **System › Advanced › BC-250 hardware › Guided tuning**. Choose **Restart and begin** or **Start**, as shown.
2. Let the console restart. Watch the tests for spare processor cores,
   graphics cores and faster speeds. Check the result of each test.
3. Check **System › Advanced › BC-250 hardware** for **8 of 8 cores**.
   Check **Processor** under **System › Console › About this console**. Run `lscpu` over SSH to check all 16 threads.

**Pass:** The console restarts by itself and keeps all eight cores when the tests pass.
Check the five-minute test on all 16 threads. If it fails, check for a warning.
After turning the console off and on, check for six cores.
**Fail:** The console freezes, keeps an unstable setting or fails to start.
In Recovery after a core failure, check for **Try 8 cores again** and **Undo the BC-250 tuning**.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-11 — 40 CU graphics and overclock
**Preconditions:** Onboarding completed; cooling working; a demanding game installed.
1. Open **System › Advanced › BC-250 hardware**. Choose **Unlock spare graphics cores**.
   Check for 40 cores and restart if asked.
2. Choose **Find faster speeds**.
3. Launch a demanding game with the **Performance overlay** (**Detailed**).

**Pass:** 40 CU reported after restart; overclock search completes and keeps
a stable value; game runs without artefacts; GPU throttles at 83 °C and
recovers by 78 °C.
**Fail:** Artefacts, GPU hang, value kept after a failed test.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-12 — Stock reset, fans and sensors
**Preconditions:** Hardware is tuned and a game is installed.
1. Open **System › Advanced › BC-250 hardware**. Under **Right now**, read the temperatures for
   **Processor** and **Power circuits**. Read **Fan**, **Processor power** and **Graphics power**.
2. Run a game for 5 minutes; watch fans ramp.
3. Select **Reset to safe settings**, then **Reset**. Check that the spare processor cores keep their setting.
   If eight cores are on, select **Turn off the spare processor cores**, then **Turn off**. Turn the console off and on.

**Pass:** Temperatures look reasonable and change in °C. The fan speeds up under
load. After the power cycle, check for six cores, normal processor speed and default graphics settings.
**Fail:** Sensors blank or frozen, fans not responding, stock not restored.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## C. Games and stores

### BC-20 — Kyty PS5
**Preconditions:** PS5 dump available and sufficient free disk space.
1. In **System › Advanced › BC-250 hardware**, select **Install the PS5 emulator**.
   Choose **Get ready for PS5 games**. Restart after *Ready for PS5 games after a restart*.
2. Send a PS5 game via **System › Files and downloads › Files from phone or computer**. Install it from **Ready to install** and launch it.

**Pass:** Emulator installs (progress in **System › Files and downloads › Downloads**), the game starts with
controller input, and quits from the Guide.
**Fail:** Install fails; game crash on start (attach the game's journal).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-21 — Game Pass
**Preconditions:** Xbox test account entitled to a PC Game Pass game with cloud saves.
1. **System › Accounts and saves › Accounts › Xbox / Game Pass (Xodus)**: fresh sign-in (scan code on phone).
   With a passkey-enabled Microsoft account, exercise embedded sign-in and
   select password, code or Authenticator.
2. Browse Game Pass games: titles show a **Game Pass** badge; install one.
3. Downloads run in **System › Files and downloads › Downloads** (with no
   pop-up store windows; in Blades, check the header indicator for progress or
   `…` and a count of extra jobs). Launch the game directly from its page. If
   a Game Pass title such as *Balatro* stalls on a black screen, check for
   **Nexus - Cloud saves › Which save do you want to keep?** and review each
   conflict. On BC-250, Shift+Tab twice, then Enter confirmed the focused
   choice; record whether D-pad and A work. Play to a save point and
   **Quit game** from the Guide.
4. Relaunch and verify the save on another device before marking cloud upload
   (B9) passed.
5. Disconnect the network, restart Mudos (**Power › Restart**) and open
   the Library; reconnect.

**Pass:** Sign-in, badge, silent download (with Blades header progress
indicator), direct launch, and any **Nexus - Cloud saves** conflict dialog
recorded with controller navigation notes; cloud save verified on another
device. Embedded sign-in offers an available non-passkey
method. Offline, the Game Pass games are still listed.
**Fail:** Forced passkey prompt, store window appears, launch goes through
a launcher UI, save lost or not synced to another device.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-22 — EA, Ubisoft and Battle.net
**Preconditions:** EA, Ubisoft and Battle.net test accounts; a Connect runtime with
an expired/consumed saved login for the re-sign-in check. Record per-store results.
1. For each: fresh store sign-in from **System › Accounts and saves › Accounts**. Verify runtime
   setup for Ubisoft and Battle.net happens here or on first play, after
   onboarding (BC-03).
2. In Battle.net runtime sign-in, check the OSK opens automatically. Type
   with pad buttons, sticks and touchpad (where present); check that neither
   gamepad passthrough nor Wine hidraw input operates the launcher underneath.
   Press B to close only the keyboard, use Guide + X to reopen, and finish
   sign-in.
3. Use a Ubisoft runtime with a consumed/stale
   `ConnectSecureStorage.dat` (e.g. a transferred remember-me token
   already used on another machine). In **System › Accounts and saves › Accounts**, choose the
   runtime **Sign in to the Ubisoft Connect runtime again** row. Wait through splash/updater to the
   login form; the OSK should open once email has been clicked (Guide + X
   also opens it).
4. Type email with the OSK, press its **Tab** and type password. Verify
   the password field is clicked and takes the characters, then complete
   sign-in.
5. Install a game from each store and quit after checking launch. Launch the
   EA game once manually. If you see *Three starts in 20 minutes. EA may block
   this game. Wait or press Play again.*, wait before retrying. If EA says
   *EA has paused access to this game. Try again later.*, stop and retry later.
   Keep automated EA launches on hold pending approval. Find an EA Javelin
   title (e.g. *skate.* or *Battlefield*) in **Ready to install**.

**Pass:** Sign-ins complete; downloads show in **System › Files and downloads › Downloads** (and the Blades header indicator during download or setup) without launcher
windows; games start, and any EA rate-limit or pause message matches the
safeguard wording above. Battle.net receives typed text only while the OSK is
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
1. Open *skate.* (Steam). Select **Other versions › Install ReSkate**.
   Sign in to Steam with the QR code on first play. Check the download
   is about 14 GB. Launch it and check offline play, Steam lobbies and community servers with mods.
2. Open *Titanfall 2*. Choose **Other versions › Install Northstar**. Launch it and join a community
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
(**System › Console › Storage**).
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
5. Open **System › Console › Controllers**. Check each controller's player number.
   (removed: the console cannot swap player numbers)
   Press **A** on each row to identify the controller by vibration. Under
   **A and B in Nintendo games**, test **By letter** and **By position**.
   Restart the Nintendo game after each change.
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
1. Open **Ready to install › Remade classics**. Install a native version and launch it.
2. Send game files for two systems via **System › Files and downloads › Files from phone or computer**. Install each from **Ready to install** and play it.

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
**Preconditions:** Backups in **Saves** turned on (BC-34) or a Proton game with local saves;
a second drive or partition for game storage if available.
1. Launch a Proton game and, while it is still starting (before its window
   on a game whose install has not finished yet.
2. On the game's page choose **More… › Move to another drive**. Try again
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
1. **System › Appearance and display › Appearance**: switch **Liquid** → **Blades** → **Liquid**.
   In **Blades**, open a game from Library and check that the Library blade and
   colour persist. During a download or setup, check the header for a
   percentage or `…` and a count of extra jobs (a move or uninstall alone shows
   no indicator). Check that toasts sit at bottom centre and **Language and
   region** fits at 1280×800.
2. In both **Liquid** and **Blades**, open **Achievements** and **More… ›
   Change artwork** for a game. Check that the headings read **Achievements**
   and **Artwork**, with the game title underneath (on a title-only layout,
   expect **Achievements, [game]** and **Artwork, [game]**).
3. In a game, open the Guide. Check **Resume**, **Quick settings** (**Performance overlay**, **Frame generation** and **Downloads**), **Controls**
   (button map for the game), **Quit game**.

**Pass:** Themes apply without restart and survive a reboot; Blades keeps the
parent blade/colour, shows the header job indicator only for queued or running
jobs, and places toasts at bottom centre; **Achievements** and **Artwork**
headings match the layout; **Language and region** fits at 1280×800; Guide
opens over every game in < 1 s, overlays readable, **Resume** returns focus.
**Fail:** Guide fails to show over a game; theme reverts.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-31 — Ready to install search and native versions
**Preconditions:** Library built and at least one title has multiple available versions.
1. Open **Ready to install**. Press **Y** for **Search**. Search across all stores and systems.
2. Open a game with both an emulated and a native version. Select **Other versions**. Check each one. Return to **Ready to install** and press **Y** again.
3. Type a search with the on-screen keyboard and press **Done**.

**Pass:** Search covers all uninstalled games. **Other versions** lists every native
version and each opens its page. **Done** closes the keyboard and nothing
else (no tile opens, no stray *A*).
**Fail:** Missing results; **Other versions** empty; the keyboard types into itself or
presses a tile.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-32 — Pair a phone and a computer
**Preconditions:** Phone and computer on the console's network; test files available.
1. After upgrading, send a file from a previously paired browser without
   pairing again (if none exists, pair a phone first via **System › Files and
   downloads › Files from phone or computer** and scan the code; check for
   **Received** followed by the file name).
2. On a second device (e.g. a computer): open the address, enter the
   6-character **Pairing code**, and send a file.
3. Verify both stored token values in `companion.devices` have the `sha256:`
   prefix and 64 hex digits.
4. Under **Paired devices**, select one device and choose **Remove**. Confirm
   only that device must pair again before it can send files.

**Pass:** Previously paired browser keeps working after upgrade; both devices
pair and transfer; stored tokens use `sha256:` plus 64 hex digits; removal
revokes only the removed device.
**Fail:** Upgrade breaks an existing browser cookie; plaintext tokens remain
stored; transfer fails; removed device still works or the other device is
revoked.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-33 — Mods (F9)
**Preconditions:** Supported game and a compatible mod available.
1. Open **Mods › Search mods** on a supported game. Find a mod and choose **Install**.
   In **Manage installed mods**, use **Turn on** if needed. Try **Move up** or
   **Move down**, then **Turn off** and **Remove**.
2. Send a mod from your phone. In **Manage installed mods**, select the file under **Files you added** and choose **Install**.

**Pass:** Mods apply only when enabled; incompatible downloads are labelled;
removal cleans up.
**Fail:** Disabled mods still active; game broken after removal.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-34 — Saves (Google Drive and SSH)
**Preconditions:** Google account, test SSH server and a game with local saves available.
1. Open **System › Accounts and saves › Saves**. Choose **Use Google Drive**.
   Play a game with local saves only. Quit and check for the backup in Drive.
2. Choose **Use a computer at home**. Fill in **Computer's name or address**,
   **User name there**, **Password there** and **Folder for the saves**.
   Select **Connect**. Check that it asks for the password only once.
   Connect to the console over SSH as `mudos`. Run `ssh-keygen -lf ~/.config/mudos/home-saves/known_hosts`.
   Compare the fingerprint with the SSH host key fingerprint on the test computer.
   Check for *Saves are now copied to* and the names of both locations.
   Check that the saves reached the computer.
3. Delete the local save. Reinstall and start the game. Check that the save returns.
4. Go back to **System**. Reopen **Accounts and saves › Saves**, then
   **Console › Updates**, **Console › Storage**, **Console › Network & Wi-Fi**
   and **Advanced › Remote access** (P8). Check for dots and only the Back
   hint during loading. Check that no page briefly shows guessed values or
   setup instructions. Once loaded, check that A acts on the selected row.

**Pass:** Backups appear on both services; switching copies saves; restore on
reinstall works; settings pages show dots, never placeholder values, while
loading.
**Fail:** Backup missing, password asked repeatedly, restore fails; a page
briefly shows *Not set up* or defaults, or no item has focus after loading.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-35 — Fluxer social and DMs
**Preconditions:** Fluxer account and a friend available for test messages.
1. Select **System › Accounts and saves › Accounts › Fluxer**. Check for *Getting a code from Fluxer…* and sign in.
2. **Friends**: see friends' presence; send and receive a DM; get a toast
   while in a game.

**Pass:** Sign-in, presence, DMs both ways, in-game toast.
**Fail:** DMs not delivered or no toast.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-36 — Sunshine streaming during gameplay
**Preconditions:** Moonlight device on the same network and a game installed.
1. Open **System › Accounts and saves › Streaming**. Turn **Streaming** on.
   Choose **Pair a device**. Enter the four-digit PIN shown by Moonlight.
2. Start a game on the console; connect from Moonlight and play for 5 minutes.

**Pass:** Moonlight finds the console, streams video+audio with controller
input; the console's own display keeps working.
**Fail:** Stream black, input not forwarded, game crashes on connect.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## E. Updates, snapshots, housekeeping

### BC-40 — Decoupled Mudos vs System updates
**Preconditions:** Internet access. Have an update ready or record the current
status when no update is offered.
1. Choose **System › Console › Updates › Update system**. Check for
   *Drivers and the software under Mudos*. Keep using the console while it runs.
2. Start a game during **Update Mudos**. Check that the game does not start, and that
   the console says it is updating.
3. Start a game first, then open **Updates**. Check that **Update Mudos** asks you to
   quit the game first.
   If a game update is waiting, check for **Update after you quit** beside **Games**.

**Pass:** The updates run separately. No game starts during an update, and no update starts during a game. Both show **Up to date**.
**Fail:** Update interrupts a running game.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-41 — Booted-snapshot permanent restore
**Preconditions:** An earlier bootable system snapshot exists; back up needed data.
1. After a system update, open **System › Advanced › Reset › Restart to recovery**.
   Choose **Restart**, then **Restart and show the start menu** and **Yes, restart**.
   Press a key while the screen is black and start an earlier snapshot.
2. Open **System › Console › Updates**. Check for **Earlier version running**.
   Select **Keep this version**, then **Keep and restart**. In Recovery, the confirmation is **Yes, keep it and restart**.

**Pass:** The snapshot becomes the main system and the console restarts into
it; next normal boot uses it.
**Fail:** Restore fails or the console boots the old main system.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-42 — Housekeeping timers
**Preconditions:** Remote access enabled and an SSH client available.
1. Over SSH (enable **System › Advanced › Remote access**) run:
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
1. Verify the build and both files as in BC-01. Repeat the
   applicable restore path to leave the console clean, or keep it for
   regression and mark this case N/A.

**Pass:** As BC-01; fresh recovery reinstall boots with the new Limine root
UUID, older install erases in place safely.
**Fail:** As BC-01; console fails to reach onboarding or retains local data.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### BC-44 — Firewall and service recovery (SSH)
**Preconditions:** **System › Advanced › Remote access** on; SSH from a computer on the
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
minute the recovery menu offers **Restart**.
**Fail:** no release key; ufw inactive or open to any address; the console stays
disconnected after the kills.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`
