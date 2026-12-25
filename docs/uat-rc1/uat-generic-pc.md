# UAT RC1 — Generic PC (USB install alongside CachyOS)

Install Mudos from a USB stick made by Mudos Desktop **next to an existing
CachyOS installation** on the same drive, then check that both systems boot
and that CachyOS is untouched. See [README.md](README.md) for prerequisites,
logs, the bug template and sign-off.

**Build under test:** `v2026.12.25-dev.12` (`9cc8425e` or newer). Build Desktop
and a fresh `mudos-pc-*.iso` from the same commit; record the actual tag,
commit and image.

> **Data safety.** This script deliberately runs the installer on a drive that
> holds a real operating system. Take a backup of anything on the PC you can't
> lose before PC-04, even though the installer is designed never to wipe the
> drive in *alongside* mode. Stop at the first sign of CachyOS damage and file
> a **Blocker**.

**Hardware:** x86-64 PC, UEFI firmware (CSM/legacy off), one internal NVMe or
SATA drive with CachyOS installed on GPT (its own EFI system partition +
Btrfs root, the CachyOS default). Secure Boot **off**. Note the CPU, GPU
(AMD / Intel / NVIDIA), board and drive in each bug.

**Two variants** — run PC-04 to PC-10 for the variant the PC allows, and the
other one too if you can make a second layout:

- **Variant F (free space):** the drive has ≥ 48 GiB unallocated (shrink
  CachyOS from CachyOS or a GParted stick beforehand).
- **Variant S (shrink):** no unallocated space; the installer shrinks
  CachyOS's Btrfs partition (it must have ≥ 68 GiB free inside it).

---

## A. Before installing

### PC-01 — Record the CachyOS baseline
**Preconditions:** CachyOS boots normally.
1. In CachyOS, open a terminal and run, saving the output to a file on a
   **different** drive or a second USB stick:
   ```sh
   lsblk -o NAME,SIZE,FSTYPE,PARTLABEL,PARTUUID,MOUNTPOINTS
   sudo sgdisk -p /dev/<drive>
   sudo efibootmgr -v
   findmnt /boot /boot/efi /efi 2>/dev/null
   sudo find /boot -type f -exec sha256sum {} + | sort -k2 > boot-before.sha256
   sha256sum ~/Documents/* 2>/dev/null > home-before.sha256
   df -h /
   ```
2. Create a sentinel: `echo "mudos-uat $(date)" > ~/mudos-sentinel.txt` and
   note its contents.
3. Note the boot entries' order and labels (CachyOS usually shows as
   **Limine**).

**Pass:** All outputs saved; you know the drive, its partitions and the
CachyOS ESP's PARTUUID.
**Fail:** Baseline commands fail or outputs are missing, so changes to
CachyOS cannot be verified.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-02 — USB stick from Mudos Desktop
**Preconditions:** [uat-desktop.md](uat-desktop.md) DSK-20 to DSK-25 passed, or
a stick made the same way.
1. In Mudos Desktop's USB Stick Creator choose **Standard PC Build**, **Use
   latest GitHub Release ISO**, channel **Dev (Pre-release)**.
2. Fill Wi-Fi SSID/passphrase, Default Theme **Liquid (Default)**, SteamGridDB
   and IGDB keys. Under **Accounts to Pre-Seed**, enable **Pre-seed my
   accounts** and sign in to Epic, GOG, EA, Ubisoft, Battle.net, Xbox / Game
   Pass, Discord and Fluxer as in DSK-25.
3. Enable **Also sign in to launcher runtimes** and complete the separate
   Ubisoft Connect and Battle.net runtime sign-ins, if available. Tick
   **Remember me** in Connect's login (PC-28 needs it). Disable
   **One-time stick** to test retention of the encrypted bundle. Create the
   stick; keep the displayed six-digit Console PIN privately for PC-20.

**Pass:** **USB Stick Ready**; the stick has the Mudos installer and a
`MUDOS-SEED` partition with `mudos-seed.json` and `mudos-accounts.enc`,
`accountsOneTime: false`, and no plaintext store/social tokens in the JSON.
**Fail:** Write or verification error; stale ISO, missing bundle, PIN or flag.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-03 — Boot the live installer
**Preconditions:** Stick plugged in; firmware boot menu key known (often F8,
F11 or F12).
1. Power on, open the firmware boot menu, choose the stick's **UEFI** entry.
2. Wait for the Mudos installer (Gamescope / Cage) to show **Welcome to Mudos
   OS** with **Standard PC Edition**.
3. Navigate once with a gamepad, once with the keyboard (arrows, Enter, Esc)
   and once with the mouse.

**Pass:** Installer shows full-screen with correct resolution; all three input
methods work; the seed is detected on Welcome.
**Fail:** Black screen, wrong resolution, input not working, booted in legacy
mode.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## B. Install alongside CachyOS

### PC-04 — Network step
**Preconditions:** PC-03 passed; network credentials available.
1. **Begin Installation**. With Ethernet: shows **✓ Connected**. Without:
   the seeded Wi-Fi connects by itself within ~60 s.
2. Unplug Ethernet (if used), choose another Wi-Fi network, type its password
   with the on-screen keyboard (gamepad), connect.

**Pass:** Connected status shown; OSK typing, delete (X) and show/hide (Y)
work; **Continue** appears.
**Fail:** Can't connect with a correct password; OSK unusable.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-05 — Drive list and Installation Mode
**Preconditions:** PC-04 completed; CachyOS drive identified from PC-01.
1. On **Choose Installation Drive**, check the USB stick is **not** listed and
   the CachyOS drive is.
2. Select the CachyOS drive.
3. On **Installation Mode**, read the description of the drive's partitions.

**Pass:**
- Both options are shown: **Install alongside existing OS** and **Erase disk
  and install Mudos**.
- Variant F: alongside says *Uses N GiB of unallocated space…* with N matching
  the free space (± 1 GiB).
- Variant S: alongside says *Shrinks /dev/…pN (btrfs) to make room — you choose
  how much, 48–M GiB*, naming the CachyOS root partition (never the ESP).
- **B** goes back to the drive list; the gamepad, keyboard and mouse all
  select options.

**Fail:** Alongside missing or disabled on a GPT drive with space; wrong
partition named; ESP offered for shrinking.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-06 — Refusals are explained (optional, needs a spare drive)
**Preconditions:** A second disposable drive with, for example, a LUKS or XFS
partition filling it, or an MBR partition table.
1. Select that drive.

**Pass:** **Install alongside existing OS** is greyed out and its text says
why (encrypted LUKS / XFS cannot be shrunk / needs a GPT drive / not enough
room keeping 20 GiB free). **Erase** is still offered.
**Fail:** Alongside offered on an encrypted, LVM, XFS or MBR drive.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-07 — Size choice (Variant S only)
**Preconditions:** Variant S, with enough free space in the CachyOS Btrfs root.
1. Choose **Install alongside existing OS**.
2. On **How Much Space for Mudos?** check the presets (64, 128, 256, 512 GiB,
   capped, plus the maximum) and their lines (*shrinks to about … GiB ·
   includes the 24 GiB recovery partition*).
3. Select **128 GiB for Mudos** (or the largest preset that fits).

**Pass:** The default focus is 128 GiB (or the maximum if smaller); the
maximum leaves CachyOS ≥ 20 GiB free above its used space; **B** returns to
Installation Mode.
**Fail:** A preset larger than the CachyOS free space minus 20 GiB.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-08 — Confirmation summary
**Preconditions:** Alongside mode selected; confirm the target and size from PC-01/PC-07.
1. Read the confirmation screen **before** pressing anything.

**Pass:**
- Title: *Install Mudos alongside the existing system?*; the button says
  **Install Mudos Alongside** (not *Erase*). Focus starts on **Cancel — Go
  Back**.
- **Left untouched** lists the CachyOS ESP (and, Variant F, the CachyOS root).
- Variant S: **Shrunk** lists the CachyOS root with old → new size.
- **Created for Mudos** lists `MUDOS-ESP, 2.0 GiB`, `MUDOS-ROOT`, and
  `MUDOS-RECOVERY, 24.0 GiB` when the Mudos space is ≥ 64 GiB.
- Notes say Mudos gets its own EFI partition and becomes the first boot entry.
- If you picked under 64 GiB: a note says there is **no on-disk recovery
  partition**.
- **Cancel — Go Back** returns without changing anything (verify later in
  PC-12 that nothing was written on a cancelled attempt).

**Fail:** Any existing partition listed under *Created*; the ESP listed under
*Shrunk*; missing summary.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-09 — Install
**Preconditions:** Backup done; PC-08 confirmation reviewed; seeded PC stick inserted, its
image built from `8f786cff` or newer (B38).
1. Press **Install Mudos Alongside**.
2. Watch the stages: *Making room for Mudos…* (Variant S; may take minutes) or
   *Preparing the drive…*, *Downloading and installing the system…*,
   *Installing Mudos…*, *Keeping an installer on the drive…* (*Almost
   there…* instead under 64 GiB), *Adding Mudos to the PC's boot menu…*,
   *Mudos is installed*
3. Before restarting, open a text console if available (Ctrl+Alt+F2) and
   copy `/tmp/mudos-install.log` to another USB. Check *Copied
   MUDOS-SEED/mudos-seed.json* and *Copied MUDOS-SEED/mudos-accounts.enc*.
4. Check the seed partition after install. With **One-time stick** off
   both files remain. If testing a second install with the toggle on,
   require *Removed the accounts from the USB stick (one-time).* in the
   log and confirm only the account bundle was removed. Use a freshly
   staged seed for each target installation.

**Pass:** Reaches **Mudos OS Is Installed!**; the log has **no** `wipefs -af
/dev/<drive>` and no `sgdisk --zap-all`; the only `wipefs -a` lines name the new
MUDOS partitions; Variant S shows `btrfs filesystem resize` before `sfdisk … -N`.
Both seed files are copied and the USB account bundle is retained or removed
according to its setting.
**Fail:** Any error; any command against the whole drive's partition table
other than `sgdisk -n 0:…` and `sfdisk -N <CachyOS root>`; missing seed copy
or incorrect one-time removal.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-10 — Firmware boot entries
**Preconditions:** PC-09 completed successfully.
1. Choose **Restart Now** and remove the stick.
2. Enter firmware setup (or the boot menu) and look at the boot options.

**Pass:** A new **Mudos** entry exists and is first; the CachyOS entry
(**Limine** or similar) and any other entries are still present; the PC
starts Mudos by default.
**Fail:** CachyOS entry missing or renamed; Mudos entry missing.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## C. Both systems boot

### PC-11 — First Mudos boot
**Preconditions:** PC-10 boot entries verified; the seeded Console PIN is available.
1. Let the PC start Mudos.
2. At **Welcome**, choose **Get started**. Check **Unlock your accounts** and **From your USB stick**. Check the account
   names, count and six-digit keypad. Leave the PIN entry for PC-20.

**Pass:** Plymouth Mudos splash, then onboarding within ~2 minutes; the seed
applied Wi-Fi, time zone and theme (Liquid) without asking; the encrypted
account seed is detected and awaits its PIN.
**Fail:** Boot loops, emergency shell, missing seed settings or PIN prompt.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-12 — CachyOS still boots and is intact
**Preconditions:** PC-01 baseline files and checksums available on another drive.
1. Restart, open the firmware boot menu, choose CachyOS's entry.
2. Log in and re-run the PC-01 commands; compare:
   ```sh
   sudo find /boot -type f -exec sha256sum {} + | sort -k2 | diff boot-before.sha256 -
   sha256sum -c home-before.sha256
   cat ~/mudos-sentinel.txt
   sudo btrfs check --readonly --force /dev/<cachyos-root>   # read-only, from CachyOS
   sudo efibootmgr -v
   ```
3. Variant S: `df -h /` shows the smaller size; `sudo btrfs filesystem show /`
   shows the device size equal to (or within 64 MiB of) the partition size.

**Pass:** CachyOS boots to its desktop; `/boot` diff is empty (or only files
CachyOS itself changed on this boot, such as a random seed — list them); all
home checksums OK; sentinel identical; no Btrfs errors; CachyOS ESP PARTUUID
unchanged; CachyOS's bootloader menu unchanged.
**Fail:** CachyOS fails to boot, any data difference, ESP modified by Mudos
(files under `EFI/limine` or kernels changed by the install).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-13 — Partition table after install
**Preconditions:** CachyOS booted after the alongside install and PC-01 baseline
available.
1. From CachyOS: `lsblk -o NAME,SIZE,FSTYPE,PARTLABEL,PARTUUID` and
   `sudo sgdisk -v /dev/<drive>`.

**Pass:** Original partitions keep their numbers and PARTUUIDs (Variant S: the
CachyOS root is smaller, same start); new `MUDOS-ESP` (vfat, 2 GiB),
`MUDOS-ROOT` (btrfs), `MUDOS-RECOVERY` (ext4, 24 GiB, if ≥ 64 GiB) follow;
`sgdisk -v` reports no problems.
**Fail:** Overlaps, renumbered or missing original partitions.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-14 — Switching back and forth
**Preconditions:** PC-12/PC-13 passed. Finish PC-20 before this case so System is
accessible; then return here.
1. Boot Mudos → CachyOS → Mudos three times using the firmware boot menu.
2. In CachyOS, run a kernel update (`sudo pacman -Syu`) if one is available,
   then boot Mudos again.
3. In Mudos, run **System › Console › Updates › Update system** (PC-40), then boot
   CachyOS again.

**Pass:** Every boot succeeds; each system's updates touch only its own ESP.
**Fail:** One system's update breaks the other's boot.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## D. Console setup and hardware

### PC-20 — Onboarding
**Preconditions:** PC-11 seed detected; the Console PIN and Steam Guard phone available.
1. On **Unlock your accounts**, use the controller to enter one wrong
   six-digit PIN; check the error beside the keypad, then input the correct
   PIN. Verify digits are masked and the hint bar remains clear.
2. Check that **Steam** explains the two approvals on one setup page.
   Choose **Scan the codes**. Approve **Code 1 of 2** on your phone for
   the library and downloads. Watch for **Code 2 of 2** to appear.
   Check that **Skip for now** is easy to read. Press
   **X** once. Press **B** on the next page to return to **Steam**. Choose
   **Scan the second code**; check the numbering and approve the second code.
3. Continue through **Dates and numbers** and **Your accounts**. Verify Epic, GOG, EA,
   Ubisoft, Battle.net, Xbox / Game Pass, Discord and Fluxer are already
   signed in. Check the artwork keys, **RomM**, **RetroAchievements** and
   **System › Accounts and saves › Saves** for any settings copied from the stick. Check Ubisoft Connect
   or Battle.net shows **Set up on first play**. Check that each waits until first play or **System › Accounts and saves › Accounts**.
4. At **Ready to play**, choose **Start playing**. Wait for **All set** or press **A** for **Start playing** when offered.
   Check Home and **For games that check with Steam** in **System › Accounts and saves › Accounts** while Steam starts
   in the background. Launch the protected game in PC-23.

**Pass:** Wrong PIN refused with clean layout; correct PIN restores all
seeded accounts and secret settings without manual typing or daemon restart,
including Discord and Fluxer immediately. The PIN is consumed once. Code 1
transitions directly to numbered Code 2; Skip works and Code 2 approval
advances setup immediately, with no visible Valve login window. Steam
bootstraps silently; no heavy Wine runtime blocks onboarding. Each step
accepts gamepad input; Home shows with seeded artwork keys active.
**Fail:** Stuck step; seed values ignored; overlapping PIN error; extra Steam
step, visible runtime login window or setup waits for runtime downloads.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-21 — GPU, Vulkan and Gamescope sanity
**Preconditions:** Onboarding completed; native Vulkan and Proton games available.
1. **System › Console › About this console**: check GPU and driver.
2. Launch a native Vulkan game and a Proton game; turn on **Performance overlay** from the Guide (Detailed).
3. Change **Refresh rate** / resolution if offered and confirm the picture.

**Pass:** Correct GPU listed (NVIDIA: proprietary driver); games run at the
display's native resolution and refresh; overlay shows GPU load and FPS; no
tearing or black frames on game switch.
**Fail:** Software rendering (llvmpipe), wrong resolution, crashes.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-22 — Multi-controller
**Preconditions:** Two controllers and a local co-op game available.
1. Connect an Xbox-style pad (USB) and a second pad (Bluetooth, pair it via
   **System › Console › Controllers › Pair a controller**).
2. **System › Console › Controllers**: check both listed with player numbers; press A on
   each to rumble.
3. Start a local co-op PC game (e.g. via Steam) and confirm both players move
   independently.
4. Disconnect and reconnect one pad mid-game.

**Pass:** Both pads work, player slots stable after reconnect, Guide button
opens the Guide from either pad.
**Fail:** Second pad ignored, slots swap, Guide dead.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-28 — Ubisoft Connect from a fresh stick
**Run this before PC-23**, whose Ubisoft steps start Connect.
**Preconditions:** PC-20 passed. The PC-02 stick was written by a Mudos Desktop
at `531d0dc3` or newer, with the Ubisoft Connect runtime signed in and
**Remember me** ticked in Connect's own login. It has not been used on another
console, and Connect was not started from its staging copy after the stick was
written (its saved login works once). One owned Ubisoft game.
1. On the PC-02 stick's last screen, check that nothing said Connect's
   sign-in was left off.
2. On the console, install the Ubisoft game and press **Play**. Connect
   installs first if it is not there yet. Do not type anything.
3. Quit from the Guide (**Quit game**), wait a minute for Connect to close, and
   open **System › Accounts and saves › Accounts**. Launch and quit the game once more.
4. Restart the console. Check **System › Accounts and saves › Accounts** again and launch the game
   a third time.

**Pass:** Connect never shows its login: the game starts three times, once of
them after a restart, and Accounts shows the Ubisoft Connect runtime signed in
each time.
**Fail:** Connect asks for a sign-in at any launch, or **System › Accounts and saves › Accounts** shows it signed
out. Before signing in again, note which launch it was and save, with Connect
closed, the times and sizes (not the contents: they are the login) of
`ConnectSecureStorage.dat`, `user.vdat` and `store/` from
`~/.local/share/optima/connect-prefix/drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher/`.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-23 — Stores and launchers
**Preconditions:** PC-20 passed; owned games, test accounts and a stale Connect
login available. Record per-store results.
1. Use the Steam approvals and seeded Epic, GOG, Xbox (Game Pass), EA,
   Ubisoft and Battle.net accounts from PC-20. Install and launch one game
   from each store you have; for Steam include an owned DRM game once
   Valve's hidden runtime is ready. Quit each from the Guide (**Quit game**)
   and quickly launch the next (include a fast-opening port/Flatpak if
   available).
2. In **System › Accounts and saves › Accounts › Xbox / Game Pass (Xodus)** repeat an embedded sign-in with a passkey-enabled
   Microsoft account; verify password, code or Authenticator fallback.
3. If seeded runtime signed in, verify the first Battle.net / Ubisoft
   launch uses the seed. Exercise fresh Battle.net runtime sign-in from
   **System › Accounts and saves › Accounts** or first play with an unseeded/signed-out runtime.
   With the automatic OSK open, type using pad buttons, sticks and touchpad
   (where present); confirm no inputs click or operate the launcher
   underneath. Press B to close the OSK; Guide + X reopens it.
4. With a consumed/stale Ubisoft `ConnectSecureStorage.dat` (e.g. a
   remember-me token used on another machine), select the runtime **Sign in to the Ubisoft Connect runtime again** row in **System › Accounts and saves › Accounts**. Wait through splash and updater for the
   login form. Type email with the OSK, press **Tab**, then type password.
   Complete the login and launch a Ubisoft game.

**Pass:** Each sign-in completes; installs show in **System › Files and downloads › Downloads**; each game
starts within a reasonable time and quits back to Home cleanly. DRM play
works with the background Steam login; previous game units are gone, only
one game runs and fast-opening windows lift the launch cover. Xbox provides
a usable fallback. Seeded runtime sign-ins work when valid; Battle.net's
OSK captures all pad input (including hidraw), B closes only the OSK.
Connect's stale sign-in recovers, with the email field clicked automatically
and OSK Tab clicking the password field so it accepts typing.
**Fail:** Sign-in loops, forced passkey, install stalls, launch cover sticks,
prior game stays running, DRM prompts for another sign-in, unintended
Battle.net clicks, Connect exits after two seconds with *reinstalling it
may help*, or either login field fails to accept text.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-24 — Ready to install search
**Preconditions:** Library built; at least one uninstalled game available.
1. Go to **Ready to install**, press **Y** for **Search**.
2. Type part of a title with the on-screen keyboard; open a result.

**Pass:** Search opens with the keyboard up, covers all stores and systems,
and the result opens the game's page.
**Fail:** Y fails in any state on **Ready to install** or the results leave out stores.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-25 — Mods and community clients (smoke)
**Preconditions:** A game that supports mods. Use *Titanfall 2* for Northstar.
1. Choose **Mods** on a supported game. Install one mod from **Mod store**.
   Under **Manage installed mods**, choose **Turn on** if needed. Choose **Turn off** and start the game.
2. For *Titanfall 2*, open **Other versions › Install Northstar**. Launch the game.

**Pass:** Mod state matches the game; Northstar launches.
**Fail:** Mod applied when disabled; Northstar errors.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-26 — Pair a computer
**Preconditions:** Console and laptop on the same network.
1. On the console open **System › Files and downloads › Files from phone or computer**; note
   the 6-character **Pairing code**.
2. On a laptop on the same network, open the shown address, enter the code,
   send a file.

**Pass:** Laptop pairs with the code (no camera), the file arrives (**Received
…**), the device shows under **Paired devices**; five wrong codes lock and
reset the code.
**Fail:** Code rejected, file never arrives.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-27 — Storage leaves other systems' disks alone
**Preconditions:** Mudos installed alongside CachyOS (PC-09); optionally a
second drive holding Windows (NTFS or BitLocker).
1. **System › Console › Storage**: open the drive that holds CachyOS and its EFI
   partition; then the Windows drive if present.
2. On a spare, empty drive, choose **Erase and use for games**. Read the
   warning and cancel before you erase the drive.

**Pass:** The page names the system on each protected drive and explains
that Mudos leaves it alone. It offers no **Erase and use for games** there.
The spare drive's warning lists its partitions.
**Fail:** Format offered on the CachyOS, EFI or Windows drive.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## E. Updates and recovery

### PC-40 — Decoupled updates
**Preconditions:** Network available; no game running. Reuse PC-14's update results
if already tested.
1. In **System › Console › Updates**, set **Get early versions** to **On**. Choose **Check for updates**.
2. Choose **Update Mudos** and **Update system** separately. Restart when asked.

**Pass:** Each updates only its part and reports **Up to date** afterwards;
CachyOS still boots after **Update system** (PC-14).
**Fail:** Either update fails or touches the other system.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-41 — Snapshots
**Preconditions:** An earlier bootable system snapshot exists.
1. After **Update system**, select **System › Advanced › Reset › Restart to recovery**,
   then **Restart**. Choose **Restart and show the start menu**, then **Yes, restart**.
   Press a key while the screen is black. Boot an earlier snapshot from Limine.
2. In **System › Console › Updates** the console reports **Earlier version running**;

**Pass:** Snapshot boots; returning works.
**Fail:** Snapshot unbootable.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-42 — Recovery / factory restore (only with MUDOS-RECOVERY)
**Preconditions:** Mudos space ≥ 64 GiB (recovery partition exists) and
both `recovery-installed` and `recovery-boot-safe` in `/usr/lib/mudos/`.
If either file is missing, use the reset in PC-43.
1. Choose **System › Advanced › Reset › Reinstall Mudos**, then **Restart**. In the
   on-disk installer, cancel once and restart. Confirm Mudos starts
   with data intact.
2. Repeat and complete the restore; verify Limine's default entry points at
   the new root UUID and Mudos boots twice without emergency mode.
3. Boot CachyOS afterwards.

**Pass:** Cancel leaves everything; the restore reinstalls only `MUDOS-ROOT`
(Mudos data erased, recovery kept) and Mudos starts at onboarding; **CachyOS
boots and passes the PC-12 checks again.**
**Fail:** Restore touches any CachyOS partition or the CachyOS ESP; stale root
UUID or boot failure.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### PC-43 — Factory reset without recovery (slice under 64 GiB)
**Preconditions:** Installed with 48–63 GiB for Mudos, or an older install
without the recovery boot-safe marker. Verify the RC before erasing data.
1. Select **System › Advanced › Reset › Erase everything**, then **Continue** and **Erase everything and restart**.

**Pass:** Mudos erases its own data and restarts to onboarding without trying
to boot an on-disk installer; CachyOS untouched.
**Fail:** Error about a missing installer partition.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`
