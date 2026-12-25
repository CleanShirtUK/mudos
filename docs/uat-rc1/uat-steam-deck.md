# UAT RC1 — Steam Deck / Handheld (full USB install)

Install Mudos on a Steam Deck from a USB stick made by Mudos Desktop, erasing
the internal drive, then test the handheld experience end to end. See
[README.md](README.md) for prerequisites, logs, the bug template and sign-off.

**Build under test:** `v2026.12.25-dev.12` (`9cc8425e` or newer). Build Desktop
and a fresh `mudos-handheld-*.iso` from the same commit; record the actual tag,
commit and image.

**Hardware:** Steam Deck LCD or OLED (note which), charger, USB-C hub or
adapter with the USB stick (and Ethernet if available), one external
Bluetooth controller.

> **This erases the Deck's internal drive** (SteamOS and its games). Back up
> anything you need first.

---

## A. Install

### SD-01 — USB stick from Mudos Desktop
**Preconditions:** Mudos Desktop at the RC; fresh handheld image, disposable stick
and test accounts available.
1. In Mudos Desktop's USB Stick Creator choose **Handheld Build (Steam Deck)**
   (*Steam Deck LCD/OLED, InputPlumber, Touch UI, TDP Controls*), **Use
   latest GitHub Release ISO**, **Dev (Pre-release)**.
2. Seed: Wi-Fi SSID + passphrase, **Liquid (Default)** theme, SteamGridDB,
   IGDB, RomM URL + token, RetroAchievements, Home Saves (SFTP host, user,
   folder).
3. Enable **Pre-seed my accounts**; sign in to Epic, GOG, EA, Ubisoft,
   Battle.net, Xbox / Game Pass, Discord and Fluxer as in DSK-25. Leave
   optional Wine runtime sign-ins off for the Deck to test deferral.
4. Enable **One-time stick**; **Create Bootable USB**. Keep the displayed
   six-digit Console PIN privately until SD-06.

**Pass:** **USB Stick Ready**; fresh handheld image verified; PIN displayed;
`MUDOS-SEED` contains `mudos-seed.json` and `mudos-accounts.enc`, with
`accountsOneTime: true` and no plaintext store/social tokens in the JSON.
**Fail:** See [uat-desktop.md](uat-desktop.md) DSK-24 and DSK-25.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-02 — Boot the stick
**Preconditions:** SD-01 stick ready; Deck connected to power.
1. Deck off. Hold **Volume Down** and press **Power** to open the Boot
   Manager; choose the USB stick (EFI).
2. Wait for the installer.

**Pass:** Installer appears in **landscape**, full screen (1280×800), with
**Handheld Edition**; touch, the built-in controls and the Steam/… buttons
navigate.
**Fail:** Portrait or sideways picture, no input, black screen.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-03 — Wi-Fi with the on-screen keyboard
**Preconditions:** Live installer at Welcome; Wi-Fi passphrase available.
1. **Begin Installation**. If the seeded Wi-Fi joins by itself, note how long
   it took. If you have a second network, use it for step 2 so the manual
   path is tested too.
2. Choose a secured network, type the password on the OSK with the D-pad and
   **A**; **X** deletes, **Y** shows/hides, **Menu** connects; **B** cancels.
3. Try typing on the OSK by touch.

**Pass:** Seeded Wi-Fi connects within ~60 s; manual connect works by pad and
by touch.
**Fail:** Can't type or connect.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-04 — Drive and Installation Mode
**Preconditions:** Backup complete and the intended internal drive identified.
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

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-05 — Full install, seed and recovery capture
**Preconditions:** SD-04 erase confirmation ready; backup complete and seeded stick
inserted, its image built from `8f786cff` or newer (B38).
1. Confirm. Watch: *Preparing the drive…*, *Downloading and installing the
   system…*, *Installing Mudos…*, **Keeping an installer on the drive…**,
   *Copying your settings…*, *Mudos is installed*
2. Copy `/tmp/mudos-install.log` off before restarting. Check the log for
   *Copied MUDOS-SEED/mudos-seed.json*, *Copied MUDOS-SEED/mudos-accounts.enc*
   and *Removed the accounts from the USB stick (one-time).*
3. After install, remount the seed partition and check that
   `mudos-accounts.enc` was removed and `mudos-seed.json` is still present.

**Pass:** Install completes; log shows `MUDOS-ESP` (4 GiB), `MUDOS-ROOT`,
`MUDOS-RECOVERY` (24 GiB) created and the recovery image captured; the seed
files copied and the one-time account bundle removed from the USB. The
installed system has the recovery boot-safe marker
(`/usr/lib/mudos/recovery-boot-safe`).
**Fail:** Any failure; missing seed copy or requested removal; recovery
capture or marker missing on a fresh full-disk install.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-06 — First boot and seed auto-apply
**Preconditions:** SD-05 completed; the Console PIN from SD-01 is available.
1. **Restart Now**; remove the stick.
2. At **Welcome**, choose **Get started**. Go to **Unlock your accounts**. Check **From your USB stick**. At
   1280×800 inspect the six PIN slots, keypad, account count/names and hint
   bar. Use D-pad/A to enter one incorrect six-digit PIN (use X to delete
   a digit before completing it).
3. Check the wrong-PIN error appears beside the keypad. Tap the digits by
   touch to enter the correct PIN; the sixth digit submits automatically.
4. When the unlock finishes, continue in SD-07. At **Your accounts** confirm
   all pre-seeded accounts (Epic, GOG, EA, Ubisoft, Battle.net, Xbox / Game
   Pass, Discord and Fluxer) are already signed in, and check the artwork
   keys, RomM, RetroAchievements and **System › Accounts and saves › Saves**. After reaching Home,
   confirm the bundle has been consumed and the PIN is required only once.
5. Put the stick back in and restart the console.

**Pass:** Mudos boots to onboarding in landscape; Wi-Fi already connected;
theme and time zone auto-applied. The keypad and error fit at 1280×800
without overlapping hints, digits are masked, pad and touch work, wrong PIN
is refused. Correct PIN unlocks seeded accounts and secret settings without
manual typing or restart; social statuses refresh immediately. Steam still
uses its own two QR approvals (SD-07).
**Fail:** Seed values missing, incorrect orientation or touch alignment,
clipped PIN UI, wrong PIN accepted, correct PIN rejected, account or secret
settings missing after unlock, or Fluxer requires a restart; the seed is
read again (or the PIN asked for) when the stick is inserted on a later
boot.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-07 — Onboarding
**Preconditions:** PIN unlocked in SD-06; Steam account and Steam Guard phone
available; Valve runtime not yet signed in.
1. Continue from SD-06. Check that **Steam** explains both approvals on one
   setup page. Choose **Scan the codes**.
2. Scan **Code 1 of 2** with Steam Guard on the phone (Aurelia, library and
   downloads). Approve; watch the same flow transition to **Code 2 of 2**
   (Valve's background runtime). Check **Skip for now** (**X**) is
   visible and legible. Press **X** once and verify setup advances, then press B
   to return to Steam. Select **Scan the second code**. Check that it still says
   **Code 2 of 2**.
3. Approve the second code. Check that setup moves on immediately.
   Use the built-in controls through **Dates and numbers**, **Your accounts**
   and **Ready to play**. Try one step by touch. Check that Ubisoft Connect
   and Battle.net show **Set up on first play**. Their sign-in windows
   should wait until first play or setup in **System › Accounts and saves › Accounts**.
4. (removed: setup has no frame generation step)
   Choose **Start playing** at **Ready to play**. Wait for **All set** or press **A** for **Start playing** when offered.
   Check Steam in **System › Accounts and saves › Accounts**. Once it shows **Ready**, start a protected
   game in SD-20.

**Pass:** Both codes are numbered, the transition and Skip work, and Code 2
approval completes the Steam step immediately with no visible Valve login
window. Its client sets up silently in the background while onboarding
continues. No heavy Wine launcher blocks setup; all steps fit and work by
controls and touch; reaches Home.
**Fail:** Extra Steam runtime onboarding step, missing Skip, clipped labels,
Valve login window appears, setup waits for client bootstrap or Wine sign-in,
or a step needs a keyboard.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-08 — First-time setup, pressed quickly
**Preconditions:** A fresh install at its first setup screen. Do this while going
through SD-06 and SD-07, and once more on an install without a seed
(BC-03 or a plain stick), as the time zone step only shows if none was seeded.
1. As soon as setup appears, press **Get started**.
2. On the plain stick run, at **Time zone**, choose the suggested city twice quickly.
3. In SD-06, at **Unlock your accounts**, enter the last PIN digit. Press **Menu** for **Skip**
   while it says *Unlocking…*.
4. Read each step's title, text and panel, in the default layout.
5. At **Ready to play**, press **Start playing**, then A and B a few times.

**Pass:** Every press shows something at once. No step is missed: without a
seeded time zone, **Time zone** comes up even if its answer is late. The second
press does not skip **Dates and numbers**. Pressing **Skip** leaves
the PIN step once, and no other step is skipped. After **Start playing** the page
stays on *Finishing…* and then **Setting up your library** opens. All text fits its panel.
**Fail:** A step skipped or shown twice, Home open to presses before the library
page, a press with nothing to see, or a title or text cut off.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## B. Handheld hardware

### SD-10 — InputPlumber controls, touch and Guide
**Preconditions:** Onboarding completed and a game installed.
1. On Home, use sticks, D-pad, triggers, back grips (L4/L5/R4/R5), trackpads.
2. On Home, press the **Steam** button. Check **Quick settings** opens.
   Close it. Press **…** (Quick Access) and check **Quick settings** opens again.
3. In a game, Steam button opens the Guide over the game; **Resume**.
4. Tap and swipe on the touch screen on Home and in a menu.

**Pass:** All inputs register (**System › Console › Controllers** shows the built-in
pad as **Player 1**); Steam button opens **Quick settings** on Home and the Guide during play; touch scrolls and selects.
**Fail:** Dead buttons, Guide not opening, touch offset or rotated.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-11 — Sleep and wake
**Preconditions:** Console at Home; a game and a download available.
1. Short-press Power on Home → sleep. Wake with Power.
2. Repeat during a game and during a download.

**Pass:** Sleeps within a few seconds (screen and fans off); wakes to where
you were; controller, Wi-Fi and audio work after wake; the game resumes;
the download continues.
**Fail:** Doesn't sleep, black screen on wake, lost input or Wi-Fi.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-12 — TDP, refresh rate, brightness
**Preconditions:** A game is running with performance overlay available.
1. Guide › Quick settings: **Power limit** — set low (e.g. 5 W) then high
   (15 W) while a game shows **Performance overlay**.
2. **Refresh rate**: 40 Hz, then 60 Hz (OLED: 90 Hz).
3. **Brightness** slider and the hardware brightness keys.

**Pass:** FPS and power draw follow the limit within seconds; refresh rate
changes immediately and the overlay's target follows; brightness changes
smoothly and persists after sleep and reboot.
**Fail:** No effect; settings lost after wake/restart.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-13 — Screen orientation and external display
**Preconditions:** Console installed; at least one Proton game and emulator available.
1. Confirm landscape orientation in: boot splash, onboarding, Home, a Proton
   game, an emulator, the on-disk recovery menu (SD-41).
2. Connect a USB-C display/dock if available.

**Pass:** Always landscape on the internal panel; external display shows the
console at its own resolution.
**Fail:** Any portrait/rotated screen.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-14 — Audio and battery
**Preconditions:** Deck charged; headphones or headset available.
1. Speakers, headphone jack, Bluetooth headset; volume keys.
2. **Quick settings › Battery** percentage and charging state.

**Pass:** Audio switches outputs; volume OSD; battery value matches charging.
**Fail:** No audio on a path.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-15 — A press shows at once
**Preconditions:** Home reached; one game installed and one small game available;
a Bluetooth device; no game running.
1. Press **Install** on the available game, then press A again quickly.
2. Press **Play** on the installed game. Quit it from the Guide.
3. Open **System › Console › Network & Wi-Fi**. Switch **Wi-Fi** off and on. Join a network.
   In **Quick settings**, highlight **Bluetooth**. Press **X** to turn it off and on. Press **A** and choose **Scan for devices**. Connect a device.
4. Quick settings: hold left and right on **Volume** and **Brightness**, and
   change **Performance overlay** and **Streaming**.
5. Change **System › Console › Time zone**. In **System › Console › Storage**, choose **Put new games here**.
   Change **More… › Launch options › Proton version** on a game's page. Select **Cloud saves › Sync now**.
   Change **System › Appearance and display › Display & sleep › Sleep**. Install a mod under **Mods**.
6. Turn Wi-Fi off and press **Install** on another game.

**Pass:** Every press changes something on screen straight away: words such as
*Installing…* on the row, or the game's cover for Play. A second press does
nothing, so one download appears. Sliders move with the stick and stay where
they are left. The failed install says why, and Install can be pressed again.
**Fail:** A press with nothing to see for a moment, a game installed twice, a
slider jumping back, a row stuck on its working words, or a silent failure.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-16 — Network icon and the Wi-Fi list
**Preconditions:** On Wi-Fi, with more than one network in range.
1. Look at the bar with the clock in every layout, on Home and in the Guide.
2. Turn Wi-Fi off in Quick settings, wait, and turn it on again.
3. In **System › Console › Network & Wi-Fi**, press **X** for **Search again**.
4. If a dock is available, plug in Ethernet, then unplug it.

**Pass:** The icon shows the signal, is struck out within a few seconds of
Wi-Fi going off, returns once connected, and shows a wired link while docked.
The page lists the networks in range.
**Fail:** Icon missing in a layout, out of date after 30 seconds, or an empty
network list.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-17 — Low battery warnings
**Preconditions:** Battery a little above 20 %, unplugged, a game running.
1. Play until the battery passes 20 %, 10 % and 5 % (keep the charger near).
2. Plug in, let it charge past 20 %, and unplug.

**Pass:** One warning at each level, over the game, each staying longer than
the one before. None while charging. The warnings can come again after a charge.
**Fail:** No warning, a repeated one at the same level, or one on the charger.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-18 — Facts without dots
**Preconditions:** Home reached; a game with a rating installed; a download
running.
1. In each layout look at Home, a game's page, Downloads, a friend and
   **Quick settings**.

**Pass:** No "·" anywhere. Facts on a line are three at most, with clear space
between them. The game page has year, genres and developer on a bright line,
then rating, version and compatibility dimmer below. The Downloads and Battery
tiles have their second figure small at the top right. "›" remains in paths.
**Fail:** A "·" left on screen, facts running into each other, or a fact cut off.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## C. Games

### SD-20 — Store sign-ins and installs
**Preconditions:** SD-06/SD-07 completed; test games and accounts available,
including a DRM Steam title and stale Connect saved login. Record per-store results.
1. Use the Steam approvals from SD-07 and seeded Epic/GOG sessions. Install
   and launch a small game from each. Once Valve's hidden client has warmed
   up, launch an owned Steam DRM game without a new login.
2. Launch a second game after quitting the first via Guide; quickly quit
   and relaunch a game, including a fast-opening port or Flatpak if available.
3. Xbox / Game Pass and EA: verify seeded libraries and launch one owned
   game each. For Xbox, repeat embedded sign-in with a passkey-enabled account
   and verify password, code or Authenticator fallback.
4. Open **System › Accounts and saves › Accounts**. Use **Finish Ubisoft Connect sign-in** and **Finish Battle.net sign-in**
   or first play. For Battle.net, the OSK opens over its sign-in. Use pad
   buttons, sticks and trackpad to type; watch the launcher underneath for
   unintended clicks or actions. Press B to close the keyboard and reopen
   with Guide + X.
5. For Ubisoft, use a runtime with a consumed/stale
   `ConnectSecureStorage.dat` (e.g. the remember-me token was already used
   on another machine). In **System › Accounts and saves › Accounts**, select
   **Sign in to the Ubisoft Connect runtime again**. Wait for the sign-in
   form. Check the automatically opened OSK or open it with Guide + X.
6. Type into email, press the OSK's **Tab**, then type the password. At
   1280×800 confirm both automatically clicked fields align with Connect's
   actual form. Complete sign-in, then launch and quit a game from each runtime.
7. On a fresh start with an empty winetricks DirectX cache and delayed Wi-Fi,
   reconnect within three minutes and allow runtime prefetch to finish.
   Check the winetricks cache (`~/.cache/winetricks/directx9` by default)
   contains the redistributable after the `d3dx9` fetch. Inspect
   daemon/download logs for *Not fetched: directx9* or *Not fetched: DirectX 9*.

**Pass:** Installs appear in **System › Files and downloads › Downloads**; Steam DRM launches once warm;
games start with built-in controls, launch covers lift over fast windows,
and only one game runs at a time. Xbox offers a usable fallback. Battle.net
receives OSK text with no pad passthrough or hidraw input to the launcher
underneath; B closes only the keyboard. Stale Connect login recovers without
a two-second exit or *reinstalling it may help* error. Email and password
accept OSK typing, Tab clicks the password field at the right position, and
both games launch. DirectX prefetch succeeds after network becomes available.
**Fail:** Store fails; Steam asks for a third login; prior game remains
running or frozen; launch cover sticks; forced passkey; launcher receives
unintended pad input; Connect exits, mis-clicks or cannot accept credentials;
DirectX prefetch repeatedly fails with working network.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-24 — The stores without a network, and the clock
**Preconditions:** Retest SD-24.3 on `9cc8425e` (earlier notes below are from
`3fc3be32`). SD-20 done, with EA, GOG, Epic and
both of Steam's sign-ins done and one EA game installed. Know how to turn the network off: **System › Console › Network & Wi-Fi**, or
the router's plug (the second also covers "connected, but no internet").
1. Over SSH, run `timedatectl`. Expect *System clock synchronized: yes* and
   *NTP service: active*, without having turned anything on.
2. Disconnect while signed in and check Steam in **System › Accounts and saves
   › Accounts** (the cached name stays visible). Turn Wi-Fi off and restart the
   console. Time it from the logo to Home and compare with a normal start. Wait
   two minutes on Home: **For games that check with Steam** stays **Ready** even
   if the account is unverified (Valve's Steam client used to be called signed
   out after 90 seconds).
3. Look at **System › Accounts and saves › Accounts** and at the EA games in the Library. Press
   **Play** on the EA game.
4. Turn Wi-Fi on. Wait two minutes without touching anything, then press
   **Play** again: the launch screen shows a status line and, under it, that EA
   games are slow to start. Quit from the Guide. Then launch a protected Steam
   game without signing in again.
5. Unplug the router's internet side (or turn Wi-Fi off) while on Home. Press
   **Play** on the EA game, then plug it back in.
6. Press **Play** and turn Wi-Fi off 2 to 3 seconds later. Turn it back on.
7. Offline, try to install a second EA game. Back online, check it is not
   shown as installed, then install it.
8. In **System › Accounts and saves › Accounts** sign out of EA and sign in again, online. In the
   game, open a link to a web page if it has one.
9. With the Battle.net runtime signed in and used online once before, turn Wi-Fi
   off and install a Battle.net game. It takes about a minute to fail. Look at
   **System › Accounts and saves › Accounts**, then turn Wi-Fi on and install it again.

**Pass:** The start without a network reaches Home about 10 seconds after the logo
appears in the shell, not 30. Offline, the cached Steam account name stays
visible, and after a cold offline boot and two-minute wait **For games that
check with Steam** stays **Ready** even if the account is unverified. EA's login
page never opens by itself. EA stays signed in, its games stay in the Library,
and Play says *Can't reach EA…*, at once with Wi-Fi off and within about
10 seconds with the router offline. Nothing says *expired* or *signed out*. Once the
network is back EA, GOG, Epic and Steam work without a sign-in or a restart. The offline install fails
with the same message. The normal sign-in completes. The offline Battle.net
install (step 9; a build at `34691f10` or newer) says *Can't reach Battle.net…*, not
that the Xbox account needs linking or that it was signed out; the runtime is
still signed in, and the install starts online.
**Fail:** An EA page opens, EA or its games disappear, a game is shown installed
that is not, or the clock is not synchronized. Save
`journalctl --user -M mudos@ -u mudosd -b` and
`~/.local/share/maxima/logs/maxima-cli.log` (it can hold sign-in codes: do not
share it as it is).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:` 2026-12-24, build
`3fc3be32`, partly done. Passed: the offline start (Home's boot screen done after
10.2 s), no sign-out message, the store accounts still signed in, and Steam, Epic/GOG and
Ubisoft launches after Wi-Fi came back; the clock is synchronized. Failed: an
offline Battle.net install blamed the Xbox link (reworded in `34691f10`, to be
seen on the Deck), and it left the Battle.net runtime signed out (B38, fixed in `8f786cff`;
to be seen with a new image). Still open:
router offline (step 5), Wi-Fi dropped mid-launch (step 6), the online EA
install (step 7), step 8, step 9, EA's token renewal, and the SD-24.3 offline
Steam retest on `9cc8425e`.

### SD-21 — Emulators and native ports
**Preconditions:** Owned ROMs, a supported port and network access available.
1. Upload ROMs via **System › Files and downloads › Files from phone or computer**; launch one each in RetroArch, Dolphin, Eden,
   PCSX2 (if owned).
2. Open **Ready to install › Remade classics**. Install and run one native port.
3. Open **Guide › Controls** in an emulated game.

**Pass:** Each runs at full speed for its class; Controls overlay shows the
mapping; save files persist.
**Fail:** Crash, wrong mapping.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-22 — External controller with built-in controls
**Preconditions:** Two-player game and an external Bluetooth pad available.
1. Open **System › Console › Controllers › Pair a controller**. Put the Bluetooth controller in pairing mode.
2. Start a two-player game. Check that the built-in controls play as Player 1
   and the other controller as Player 2. Check the numbers in **System › Console › Controllers**.
   (removed: the console cannot swap player numbers)

**Pass:** Both players can play and the numbers match their controllers.
**Fail:** External pad replaces the built-in.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-23 — Guide, Controls, themes (smoke)
**Preconditions:** Home reached and a game installed.
1. Switch **System › Appearance and display › Appearance** between **Liquid**
   and **Blades**. In **Blades**, open a game from Library and check that the
   Library blade and colour persist. During a download or setup, check the
   header for a percentage or `…` and a count of extra jobs (a move or
   uninstall alone shows no indicator). Check that toasts sit at bottom centre
   and **Language and region** fits at 1280×800.
2. In **Liquid** and **Blades**, open **Achievements** and **More… › Change
   artwork** for a game. Check that the headings read **Achievements** and
   **Artwork**, with the game title underneath (on a title-only layout, expect
   **Achievements, [game]** and **Artwork, [game]**).
3. Guide: Quick settings, Performance overlay, Frame generation, Controls,
   Quit game.
4. If you own Lossless Scaling, choose **Install Lossless Scaling** under
   **System › Appearance and display › Frame generation**. Check that Steam installs the `lsfg-vk` branch. Restart with automatic game updates
   enabled. Check **System › Files and downloads › Downloads** and service logs. When a beta update is available,
   verify it updates through Valve's client.

**Pass:** Theme applies; Blades keeps the parent blade/colour, shows the header
job indicator only for queued or running jobs, and places toasts at bottom
centre; **Achievements** and **Artwork** headings match the layout; **Language
and region** and overlays are readable at 1280×800. Steam beta branch
updates are handled by Valve's client; Aurelia skips them during automatic
updates.
**Fail:** Clipped or unreadable overlays; repeated Aurelia CDN 401 errors
for Lossless Scaling's beta manifests.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## D. File transfers, updates, recovery

### SD-30 — Pair a phone and a computer
**Preconditions:** Phone and computer on the console's network.
1. Open **System › Files and downloads › Files from phone or computer**. Scan the code on the phone. Use **Pairing code** on the computer. Send a file from each.

**Pass:** Both work.
**Fail:** Pairing fails, transfer fails or uploaded file is missing.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-31 — Separate updates
**Preconditions:** Early versions on, internet access and no game running.
1. Open **System › Console › Updates**. Set **Get early versions** to **On**. Choose **Check for updates**, then **Update Mudos**,
   then **Update system**; restart when told.

**Pass:** Each updates independently; console boots after both.
**Fail:** Boot failure after **Update system** (try a snapshot: SD-32).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-32 — Snapshots
**Preconditions:** An earlier bootable system snapshot exists.
1. Choose **System › Advanced › Reset › Restart to recovery**, then **Restart**.
   Choose **Restart and show the start menu**, then **Yes, restart**.
   Press a key while the screen is black. Boot an earlier snapshot.
   In **System › Console › Updates**, choose **Go back to the latest version**, then **Restart**.

**Pass:** Snapshot boots; return works.
**Fail:** Snapshot fails to boot or return to main system fails.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-40 — F23 on-disk recovery: cancel once
**Preconditions:** Fresh install with both `recovery-installed` and `recovery-boot-safe` in `/usr/lib/mudos/`.
If either file is missing, use SD-41's in-place path instead
and mark this cancel test N/A.
1. Note an installed game and a save.
2. **System › Advanced › Reset › Reinstall Mudos › Restart**. Check that the Deck restarts into
   the on-disk installer.
3. Cancel there (or restart) **without** confirming.

**Pass:** Mudos starts normally with the game and save intact.
**Fail:** Data lost without confirming.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### SD-41 — F23 offline factory restore
**Preconditions:** Update to the build under test before triggering reset.
Look in `/usr/lib/mudos/` for both `recovery-installed` and `recovery-boot-safe`.
Back up needed data. Check which reset option the console offers before you confirm.
1. Turn Wi-Fi off (airplane mode / remove Ethernet).
2. With both files, choose **System › Advanced › Reset › Reinstall Mudos**, then **Restart**.
   Confirm the reinstall in the installer. If either file is missing, choose
   **System › Advanced › Reset › Erase everything**, then **Continue** and **Erase everything and restart**.
   Check that the console restarts into setup.
3. On a fresh install with both files, also test the boot-failure path: hold **View + Menu** while powering on →
   **Recovery** (*You held View and Menu while the console started.*) →
   **Reinstall Mudos › Yes, restart**, then cancel in the installer.
4. After the completed restore, boot normally twice; for the reinstall path,
   check Limine's default restored entry uses the new root UUID.

**Pass:** Restore completes offline; the recovery partition stays; the Deck
boots to onboarding with previous local games, saves, accounts, Wi-Fi and
pairings erased. A fresh recovery reinstall boots from the new root UUID;
an older install safely erases in place. The fresh recovery menu is landscape
and controller-driven.
**Fail:** Restore needs network; recovery image fails verification; old
installer boots unexpectedly; Limine uses a stale root UUID or drops into
emergency mode; previous data remains.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`
