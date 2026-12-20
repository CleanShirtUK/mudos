# UAT RC1 — ASRock BC-250 (factory restore path)

Bring an existing BC-250 back to factory state from **System › Reset**, update
it to the release candidate, and test every console feature on it. See
[README.md](README.md) for prerequisites, logs, the bug template and sign-off.

**Hardware:** ASRock BC-250 with Mudos already installed from a BC-250 image
(so the on-disk `MUDOS-RECOVERY` partition exists), HDMI display, Ethernet or
Wi-Fi adapter, two or more controllers.

> **Note on factory restore.** It restores the image captured on the recovery
> partition when Mudos was first installed — usually an **older** build.
> BC-02 updates it to the build under test; until then, don't report bugs
> against the restored version.
>
> Stress tests and tuning run the fans at full speed (loud). Suspend is not
> supported on the BC-250 (it can't wake), so there is no sleep test.

---

## A. Restore and update

### BC-01 — Factory restore from System › Reset
**Preconditions:** Console reaches Home. Note what's installed (a game, a
save, a sign-in) so you can confirm it's erased.
1. **System › Reset › Factory restore**; read the warning (*Everything of
   yours is erased… Saves in Steam Cloud, Epic, GOG, RomM or on your home
   server stay there.*).
2. Confirm. The console restarts into the on-disk installer (**Restart into
   the on-disk installer?**).
3. In the installer press **Cancel**/restart once: Mudos must start normally
   with your data intact.
4. Repeat step 1–2 and complete the restore; unplug the network cable first
   (restore must work offline).

**Pass:** Cancel keeps everything; the restore completes offline, says
*Restart to set up Mudos again*, and the console starts at onboarding with no
previous games, saves or accounts.
**Fail:** Restore needs network, fails verification, or leaves user data.

`[ ] Pass / [ ] Fail / Notes:`

### BC-02 — Update Mudos to the RC
1. Finish the minimal onboarding (network only) or skip to Home.
2. **System › Updates**: **Release channel** → *Following pre-releases (Dev)*;
   **Check for updates**.
3. Confirm the offered tag is the build under test; **Update Mudos**; when it
   says *The update is installed*, **Restart now**.
4. **System › Updates** again: note the installed commit.

**Pass:** Update installs while the console stays usable; after restart the
version/commit matches the release under test; **Update system** is listed
separately with its own package count.
**Fail:** Wrong tag offered, update fails (*The update did not finish*),
version unchanged after restart.

`[ ] Pass / [ ] Fail / Notes:`

### BC-03 — Onboarding (full)
1. **System › Reset › Reset Mudos** (*Settings back to the start, and setup
   again*) to re-run onboarding on the RC, or continue onboarding if still
   shown.
2. Walk through every step: language and region, time zone, Wi-Fi, theme
   (choose **Liquid**), accounts (sign in to Steam via QR), artwork keys,
   controller test, BC-250 **Guided tuning** offer (choose **Not now** here).

**Pass:** Every step is controller-driven, skippable where marked
*Optional*, and ends at Home; time and dates follow the chosen region.
**Fail:** Stuck step, keyboard required, settings not saved.

`[ ] Pass / [ ] Fail / Notes:`

---

## B. BC-250 hardware

### BC-10 — 8-core guided tuning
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

`[ ] Pass / [ ] Fail / Notes:`

### BC-11 — 40 CU graphics and overclock
1. **BC-250 Hardware › Graphics cores**: enable the extra cores (40 CU) and
   restart when asked.
2. **Find a safe overclock** (*Faster speeds, kept only if stable and cool*).
3. Launch a demanding game with the **Performance overlay** (Detailed).

**Pass:** 40 CU reported after restart; overclock search completes and keeps
a stable value; game runs without artefacts; GPU throttles at 83 °C and
recovers by 78 °C.
**Fail:** Artefacts, GPU hang, value kept after a failed test.

`[ ] Pass / [ ] Fail / Notes:`

### BC-12 — Stock reset, fans and sensors
1. **BC-250 Hardware**: read **Processor temperature**, GPU temperature, **Fan**
   speed and **Power draw**.
2. Run a game for 5 minutes; watch fans ramp.
3. **Reset to safe settings** / **Reset to stock performance**; restart.

**Pass:** Temperatures in °C, plausible and updating; fan speed rises with
load; stock reset returns 6 cores / default graphics settings after the
restart.
**Fail:** Sensors blank or frozen, fans not responding, stock not restored.

`[ ] Pass / [ ] Fail / Notes:`

---

## C. Games and stores

### BC-20 — Kyty PS5
1. **BC-250 Hardware › PS5 emulator › Install the PS5 emulator** (or **Get
   ready for PS5 games**); restart when it says *Ready for PS5 games after a
   restart*.
2. Add a PS5 game dump through Library setup; launch it.

**Pass:** Emulator installs (progress in **Downloads**), the game starts with
controller input, and quits from the Guide.
**Fail:** Install fails; game crash on start (attach the game's journal).

`[ ] Pass / [ ] Fail / N/A / Notes:`

### BC-21 — Game Pass
1. **Accounts › Xbox**: fresh sign-in (scan code on phone).
2. Browse Game Pass games: titles show a **Game Pass** badge; install one.
3. Downloads run silently in **Downloads** (no pop-up windows); launch it
   directly from its page; play to a save point; **Quit game** from the Guide.
4. Relaunch: the cloud save is there (uploaded on quit, B9).

**Pass:** Sign-in, badge, silent download, direct launch, save persisted
after quit + relaunch.
**Fail:** Store window appears, launch goes through a launcher UI, save lost.

`[ ] Pass / [ ] Fail / Notes:`

### BC-22 — EA, Ubisoft and Battle.net
1. For each: fresh sign-in from **Accounts**, install a game, launch directly,
   quit.
2. Find an EA Javelin title (e.g. *skate.* or *Battlefield*) in Available.

**Pass:** Sign-ins complete; downloads show in **Downloads** without launcher
windows; games start; the Javelin title shows an **Unsupported** badge with
the anti-cheat explanation (or offers a community client — BC-23).
**Fail:** Launcher UI blocks play; Javelin game offered as playable.

`[ ] Pass / [ ] Fail / N/A per store / Notes:`

### BC-23 — Community clients
1. Open *skate.* (Steam). Its page offers **ReSkate** (*Offline play, Steam
   lobbies and community servers, with mods*). Install; first start signs in to
   Steam (QR) and downloads ~14 GB; launch.
2. Open *Titanfall 2*; install **Northstar**; launch and join a community
   server.

**Pass:** Both clients install and launch from Mudos; controller drives the
ReSkate pointer.
**Fail:** Client fails to install or start.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### BC-24 — Steam, Epic, GOG basics
1. Install and launch one native Linux and one Proton game from Steam, one
   Epic and one GOG game.
2. Uninstall one of them from its page.

**Pass:** All launch and quit; uninstall frees the space (**System ›
Storage**).
**Fail:** Any launch failure.

`[ ] Pass / [ ] Fail / Notes:`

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

**Pass:** Each player has their own pad in every emulator and PC game; after
the Guide or a modal closes the game keeps focus (no frozen input); unused
player slots don't grab input.
**Fail:** Pads duplicated or missing; focus lost after closing a modal.

`[ ] Pass / [ ] Fail / Notes:`

### BC-26 — Native ports and emulation
1. Install one native port from **Ports** and launch it.
2. Add ROMs for two systems via Library setup / Companion upload; launch each.

**Pass:** Ports install and run; ROMs appear with artwork; save states/saves
persist after quitting.
**Fail:** Port fails, ROMs not scanned.

`[ ] Pass / [ ] Fail / Notes:`

---

## D. Shell features

### BC-30 — Themes, Guide overlays and Controls
1. **System › Appearance**: switch **Liquid** → **Blades** → **Liquid**.
2. In a game, open the Guide: **Back to game**, Quick settings (**Performance
   overlay**, **Frame generation**, **Downloads**), **Controls** overlay
   (button map for the game), **Quit game**.

**Pass:** Themes apply without restart and survive a reboot; Guide opens over
every game in < 1 s, overlays readable, **Back to game** returns focus.
**Fail:** Guide fails to show over a game; theme reverts.

`[ ] Pass / [ ] Fail / Notes:`

### BC-31 — Available `Y: Search` and Native versions
1. **Available**: press **Y**; search across all stores and systems.
2. Open a game that has several versions (e.g. emulated + native port); use
   **See All** on its native versions list.

**Pass:** Search covers everything uninstalled; **See All** lists every
version and each opens its page.
**Fail:** Missing results; See All empty.

`[ ] Pass / [ ] Fail / Notes:`

### BC-32 — Companion (phone QR + computer code)
1. **Companion**: scan the QR with a phone; send a ROM or image (**Received …**).
2. On a computer: open the address, enter the 6-character **Pairing code**,
   send a file.
3. **Paired devices**: remove the phone (*It will need to scan a new code to
   send files again.*).

**Pass:** Both pair and transfer; removal revokes the phone.
**Fail:** Transfer fails; removed device still works.

`[ ] Pass / [ ] Fail / Notes:`

### BC-33 — Mods (F9)
1. On a supported game: **Manage mods › Mod store** (GameBanana/Thunderstore);
   search, **Install**, **Enable**, reorder (**Move up/down**), **Disable**,
   **Remove**.
2. **Import from Inbox** a mod sent via Companion.

**Pass:** Mods apply only when enabled; incompatible downloads are labelled;
removal cleans up.
**Fail:** Disabled mods still active; game broken after removal.

`[ ] Pass / [ ] Fail / Notes:`

### BC-34 — Home Saves (Google Drive and SSH)
1. **System › Saves › Home Saves**: connect Google Drive; play a game with
   local saves only; quit; check the backup appears in Drive.
2. **Change server** → **Set up SSH server**: server, user name, password
   once (*Needs your password once*); check the **Server's key** fingerprint;
   switch (*Switched to … and copied saves from …*).
3. Delete the local save, reinstall the game: the save is pulled back.

**Pass:** Backups appear on both services; switching copies saves; restore on
reinstall works.
**Fail:** Backup missing, password asked repeatedly, restore fails.

`[ ] Pass / [ ] Fail / Notes:`

### BC-35 — Fluxer social and DMs
1. **Accounts › Fluxer**: sign in (*Requesting a sign-in code from Fluxer…*).
2. **Friends**: see friends' presence; send and receive a DM; get a toast
   while in a game.

**Pass:** Sign-in, presence, DMs both ways, in-game toast.
**Fail:** DMs not delivered or no toast.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### BC-36 — Sunshine streaming during gameplay
1. **System › Streaming**: turn on; **Pair a device** — Moonlight shows a PIN;
   enter it (*Moonlight shows a PIN; enter it here*).
2. Start a game on the console; connect from Moonlight and play for 5 minutes.

**Pass:** Moonlight finds the console, streams video+audio with controller
input; the console's own display keeps working.
**Fail:** Stream black, input not forwarded, game crashes on connect.

`[ ] Pass / [ ] Fail / Notes:`

---

## E. Updates, snapshots, housekeeping

### BC-40 — Decoupled Mudos vs System updates
1. **System › Updates**: **Update system** (*Operating system, drivers and
   system apps*); keep using the console while it runs.
2. Start a game during **Update Mudos**: it shows **Update after you quit**
   and waits.

**Pass:** The two update independently; Mudos waits for the game; both end
**Up to date**.
**Fail:** Update interrupts a running game.

`[ ] Pass / [ ] Fail / Notes:`

### BC-41 — Booted-snapshot permanent restore
1. After a system update, restart via **Reset › Show the boot menu on the next
   start**; boot an older snapshot.
2. **System › Updates**: *Running from Snapshot #N* → **Restore this snapshot
   permanently** → **Yes, restore and restart**.

**Pass:** The snapshot becomes the main system and the console restarts into
it; next normal boot uses it.
**Fail:** Restore fails or the console boots the old main system.

`[ ] Pass / [ ] Fail / Notes:`

### BC-42 — Housekeeping timers
1. Over SSH (enable **System › Remote access**) run:
   ```sh
   systemctl list-timers snapper-cleanup.timer paccache.timer
   cat /etc/systemd/system/paccache.service.d/mudos.conf
   ```

**Pass:** Both timers are enabled with a next run time; paccache keeps two
versions (`-rk2`).
**Fail:** Either timer inactive.

`[ ] Pass / [ ] Fail / Notes:`

### BC-43 — Final factory restore (clean-up)
1. Repeat BC-01 to leave the console clean, or keep it for regression.

**Pass:** As BC-01.

`[ ] Pass / [ ] Fail / N/A / Notes:`
