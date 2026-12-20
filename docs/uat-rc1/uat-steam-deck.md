# UAT RC1 — Steam Deck / Handheld (full USB install)

Install Mudos on a Steam Deck from a USB stick made by Mudos Desktop, erasing
the internal drive, then test the handheld experience end to end. See
[README.md](README.md) for prerequisites, logs, the bug template and sign-off.

**Hardware:** Steam Deck LCD or OLED (note which), charger, USB-C hub or
adapter with the USB stick (and Ethernet if available), one external
Bluetooth controller.

> **This erases the Deck's internal drive** (SteamOS and its games). Back up
> anything you need first.

---

## A. Install

### SD-01 — USB stick from Mudos Desktop
1. In Mudos Desktop's USB Stick Creator choose **Handheld Build (Steam Deck)**
   (*Steam Deck LCD/OLED · InputPlumber · Touch UI · TDP Controls*), **Use
   latest GitHub Release ISO**, **Dev (Pre-release)**.
2. Seed: Wi-Fi SSID + passphrase, **Liquid (Default)** theme, SteamGridDB,
   IGDB, RomM URL + token, RetroAchievements, Home Saves (SFTP host, user,
   folder).
3. **Create Bootable USB**.

**Pass:** **USB Stick Ready**; stick verified.
**Fail:** See [uat-desktop.md](uat-desktop.md) DSK-24 and DSK-25.

`[ ] Pass / [ ] Fail / Notes:`

### SD-02 — Boot the stick
1. Deck off. Hold **Volume Down** and press **Power** to open the Boot
   Manager; choose the USB stick (EFI).
2. Wait for the installer.

**Pass:** Installer appears in **landscape**, full screen (1280×800), with
**Handheld Edition**; touch, the built-in controls and the Steam/… buttons
navigate.
**Fail:** Portrait or sideways picture, no input, black screen.

`[ ] Pass / [ ] Fail / Notes:`

### SD-03 — Wi-Fi with the on-screen keyboard
1. **Begin Installation**. If the seeded Wi-Fi joins by itself, note how long
   it took. If you have a second network, use it for step 2 so the manual
   path is tested too.
2. Choose a secured network, type the password on the OSK with the D-pad and
   **A**; **X** deletes, **Y** shows/hides, **Menu** connects; **B** cancels.
3. Try typing on the OSK by touch.

**Pass:** Seeded Wi-Fi connects within ~60 s; manual connect works by pad and
by touch.
**Fail:** Can't type or connect.

`[ ] Pass / [ ] Fail / Notes:`

### SD-04 — Drive and Installation Mode
1. On **Choose Installation Drive**, select the internal NVMe (the stick is
   hidden).
2. On **Installation Mode** (SteamOS partitions are detected), choose **Erase
   disk and install Mudos**.
3. Read the confirmation; it must say **ALL DATA on … will be permanently
   erased**; the button reads **Erase Drive & Install Mudos OS**.

**Pass:** Mode screen lists the existing partitions; the alongside option
explains why it can't be used here or is offered (either is fine — this
script tests erase); erase confirmation is unambiguous; **B**/Cancel returns
to Installation Mode.
**Fail:** Stick listed as a target; no confirmation.

`[ ] Pass / [ ] Fail / Notes:`

### SD-05 — Full install, seed and recovery capture
1. Confirm. Watch: *Partitioning & formatting drive…*, packages, *Installing
   Mudos Console & hardware profile…*, **Keeping a clean installer on
   disk…** (*Creating the offline recovery image*), *Applying pre-seeded USB
   configuration…*, *Installation complete!*
2. Copy `/tmp/mudos-install.log` off if anything looks wrong.

**Pass:** Install completes; log shows `MUDOS-ESP` (4 GiB), `MUDOS-ROOT`,
`MUDOS-RECOVERY` (24 GiB) created and the recovery image captured; the seed
copied (*Copied MUDOS-SEED/mudos-seed.json*).
**Fail:** Any failure; recovery capture skipped on a full-disk install.

`[ ] Pass / [ ] Fail / Notes:`

### SD-06 — First boot and seed auto-apply
1. **Restart Now**; remove the stick.
2. Watch the splash and onboarding.

**Pass:** Mudos boots to onboarding in landscape; Wi-Fi already connected;
theme, artwork keys, RomM, RetroAchievements and Home Saves pre-filled from
the seed (no re-entry); Steam/Epic/GOG sign-ins are *not* pre-filled (by
design, they stay on the device that created them).
**Fail:** Seed values missing; wrong orientation.

`[ ] Pass / [ ] Fail / Notes:`

### SD-07 — Onboarding
1. Complete onboarding with the built-in controls only; then repeat a step
   using touch.

**Pass:** Every step works by controls and touch; ends at Home.
**Fail:** A step needs a keyboard.

`[ ] Pass / [ ] Fail / Notes:`

---

## B. Handheld hardware

### SD-10 — InputPlumber controls, touch and Guide
1. On Home, use sticks, D-pad, triggers, back grips (L4/L5/R4/R5), trackpads.
2. Press the **Steam** button: the Guide opens; **…** (Quick Access) opens
   Quick settings.
3. In a game, Steam button opens the Guide over the game; **Back to game**.
4. Tap and swipe on the touch screen on Home and in a menu.

**Pass:** All inputs register (**System › Controllers** shows the built-in
pad as player 1); Steam button → Guide everywhere; touch scrolls and selects.
**Fail:** Dead buttons, Guide not opening, touch offset or rotated.

`[ ] Pass / [ ] Fail / Notes:`

### SD-11 — Sleep and wake
1. Short-press Power on Home → sleep. Wake with Power.
2. Repeat during a game and during a download.

**Pass:** Sleeps within a few seconds (screen and fans off); wakes to where
you were; controller, Wi-Fi and audio work after wake; the game resumes;
the download continues.
**Fail:** Doesn't sleep, black screen on wake, lost input or Wi-Fi.

`[ ] Pass / [ ] Fail / Notes:`

### SD-12 — TDP, refresh rate, brightness
1. Guide › Quick settings: **Power limit** — set low (e.g. 5 W) then high
   (15 W) while a game shows the **Performance overlay**.
2. **Refresh rate**: 40 Hz, then 60 Hz (OLED: 90 Hz).
3. **Brightness** slider and the hardware brightness keys.

**Pass:** FPS and power draw follow the limit within seconds; refresh rate
changes immediately and the overlay's target follows; brightness changes
smoothly and persists after sleep and reboot.
**Fail:** No effect; settings lost after wake/restart.

`[ ] Pass / [ ] Fail / Notes:`

### SD-13 — Screen orientation and external display
1. Confirm landscape orientation in: boot splash, onboarding, Home, a Proton
   game, an emulator, the on-disk recovery menu (SD-41).
2. Connect a USB-C display/dock if available.

**Pass:** Always landscape on the internal panel; external display shows the
console at its own resolution.
**Fail:** Any portrait/rotated screen.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### SD-14 — Audio and battery
1. Speakers, headphone jack, Bluetooth headset; volume keys.
2. Quick settings › **Battery** percentage and charging state.

**Pass:** Audio switches outputs; volume OSD; battery value matches charging.
**Fail:** No audio on a path.

`[ ] Pass / [ ] Fail / Notes:`

---

## C. Games

### SD-20 — Store sign-ins and installs
1. Sign in to Steam (QR), Epic, GOG; install one small game each; launch;
   quit via Guide.
2. Game Pass / EA / Ubisoft / Battle.net: one sign-in and one launch if you
   have accounts (smoke).

**Pass:** Installs appear in **Downloads**; games launch with the built-in
controls and quit cleanly.
**Fail:** Any store fails.

`[ ] Pass / [ ] Fail / N/A per store / Notes:`

### SD-21 — Emulators and native ports
1. Upload ROMs via Companion; launch one each in RetroArch, Dolphin, Eden,
   PCSX2 (if owned).
2. Install and run one native port.
3. Check **Controls** overlay for an emulated game.

**Pass:** Each runs at full speed for its class; Controls overlay shows the
mapping; save files persist.
**Fail:** Crash, wrong mapping.

`[ ] Pass / [ ] Fail / Notes:`

### SD-22 — External controller with built-in controls
1. Pair a Bluetooth controller (**Quick settings › Bluetooth › Scan for
   devices**).
2. Start a 2-player game: built-in = P1, external = P2.

**Pass:** Both players work; **Controller assignment** can swap them.
**Fail:** External pad replaces the built-in.

`[ ] Pass / [ ] Fail / Notes:`

### SD-23 — Guide, Controls, themes (smoke)
1. Switch **Liquid** ↔ **Blades**.
2. Guide: Quick settings, Performance overlay, Frame generation, Controls,
   Quit game.

**Pass:** Theme applies; overlays readable at 1280×800.
**Fail:** Clipped or unreadable overlays.

`[ ] Pass / [ ] Fail / Notes:`

---

## D. Companion, updates, recovery

### SD-30 — Companion pairing
1. Phone QR pairing + file upload; computer 6-character code pairing + upload.

**Pass:** Both work.

`[ ] Pass / [ ] Fail / Notes:`

### SD-31 — Decoupled updates
1. **System › Updates**: Dev channel; **Check for updates**; **Update Mudos**,
   then **Update system**; restart when told.

**Pass:** Each updates independently; console boots after both.
**Fail:** Boot failure after **Update system** (try a snapshot: SD-32).

`[ ] Pass / [ ] Fail / Notes:`

### SD-32 — Snapshots
1. **Reset › Show the boot menu on the next start**; boot an earlier
   snapshot; **Return to main system**.

**Pass:** Snapshot boots; return works.

`[ ] Pass / [ ] Fail / Notes:`

### SD-40 — F23 on-disk recovery: cancel once
1. Note an installed game and a save.
2. **System › Reset › Factory restore** → confirm → the Deck restarts into
   the on-disk installer.
3. Cancel there (or restart) **without** confirming.

**Pass:** Mudos starts normally with the game and save intact.
**Fail:** Data lost without confirming.

`[ ] Pass / [ ] Fail / Notes:`

### SD-41 — F23 offline factory restore
1. Turn Wi-Fi off (airplane mode / remove Ethernet).
2. **System › Reset › Factory restore** → confirm → in the on-disk installer
   confirm the reinstall (*Erase this installation and reinstall Mudos?*).
3. Also test the boot-failure path: hold **View + Menu** while powering on →
   the recovery menu (*You held View and Menu while the console started.*) →
   **Reinstall Mudos from the recovery partition**, then cancel.

**Pass:** Restore completes offline; the recovery partition stays; the Deck
boots to onboarding with nothing of yours left; the recovery menu is
landscape and controller-driven.
**Fail:** Restore needs network; recovery image fails verification.

`[ ] Pass / [ ] Fail / Notes:`
