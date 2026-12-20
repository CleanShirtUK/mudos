# UAT RC1 — Generic PC (USB install alongside CachyOS)

Install Mudos from a USB stick made by Mudos Desktop **next to an existing
CachyOS installation** on the same drive, then check that both systems boot
and that CachyOS is untouched. See [README.md](README.md) for prerequisites,
logs, the bug template and sign-off.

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
**Fail:** —

`[ ] Pass / [ ] Fail / Notes:`

### PC-02 — USB stick from Mudos Desktop
**Preconditions:** [uat-desktop.md](uat-desktop.md) DSK-20 to DSK-25 passed, or
a stick made the same way.
1. In Mudos Desktop's USB Stick Creator choose **Standard PC Build**, **Use
   latest GitHub Release ISO**, channel **Dev (Pre-release)**.
2. Fill Wi-Fi SSID/passphrase, Default Theme **Liquid (Default)**, SteamGridDB
   and IGDB keys; create the stick.

**Pass:** **USB Stick Ready**; the stick has the Mudos installer and a
`MUDOS-SEED` partition.
**Fail:** Write or verification error.

`[ ] Pass / [ ] Fail / Notes:`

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

`[ ] Pass / [ ] Fail / Notes:`

---

## B. Install alongside CachyOS

### PC-04 — Network step
1. **Begin Installation**. With Ethernet: shows **✓ Connected**. Without:
   the seeded Wi-Fi connects by itself within ~60 s.
2. Unplug Ethernet (if used), choose another Wi-Fi network, type its password
   with the on-screen keyboard (gamepad), connect.

**Pass:** Connected status shown; OSK typing, delete (X) and show/hide (Y)
work; **Continue** appears.
**Fail:** Can't connect with a correct password; OSK unusable.

`[ ] Pass / [ ] Fail / Notes:`

### PC-05 — Drive list and Installation Mode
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

`[ ] Pass / [ ] Fail / Notes:`

### PC-06 — Refusals are explained (optional, needs a spare drive)
**Preconditions:** A second disposable drive with, for example, a LUKS or XFS
partition filling it, or an MBR partition table.
1. Select that drive.

**Pass:** **Install alongside existing OS** is greyed out and its text says
why (encrypted LUKS / XFS cannot be shrunk / needs a GPT drive / not enough
room keeping 20 GiB free). **Erase** is still offered.
**Fail:** Alongside offered on an encrypted, LVM, XFS or MBR drive.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### PC-07 — Size choice (Variant S only)
1. Choose **Install alongside existing OS**.
2. On **How Much Space for Mudos?** check the presets (64, 128, 256, 512 GiB,
   capped, plus the maximum) and their lines (*shrinks to about … GiB ·
   includes the 24 GiB recovery partition*).
3. Select **128 GiB for Mudos** (or the largest preset that fits).

**Pass:** The default focus is 128 GiB (or the maximum if smaller); the
maximum leaves CachyOS ≥ 20 GiB free above its used space; **B** returns to
Installation Mode.
**Fail:** A preset larger than the CachyOS free space minus 20 GiB.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### PC-08 — Confirmation summary
1. Read the confirmation screen **before** pressing anything.

**Pass:**
- Title: *Install Mudos alongside the existing system?*; the button says
  **Install Mudos Alongside** (not *Erase*). Focus starts on **Cancel — Go
  Back**.
- **Left untouched** lists the CachyOS ESP (and, Variant F, the CachyOS root).
- Variant S: **Shrunk** lists the CachyOS root with old → new size.
- **Created for Mudos** lists `MUDOS-ESP · 2.0 GiB`, `MUDOS-ROOT`, and
  `MUDOS-RECOVERY · 24.0 GiB` when the Mudos space is ≥ 64 GiB.
- Notes say Mudos gets its own EFI partition and becomes the first boot entry.
- If you picked under 64 GiB: a note says there is **no on-disk recovery
  partition**.
- **Cancel — Go Back** returns without changing anything (verify later in
  PC-12 that nothing was written on a cancelled attempt).

**Fail:** Any existing partition listed under *Created*; the ESP listed under
*Shrunk*; missing summary.

`[ ] Pass / [ ] Fail / Notes:`

### PC-09 — Install
1. Press **Install Mudos Alongside**.
2. Watch the stages: *Making room for Mudos…* (Variant S; may take minutes) or
   *Partitioning & formatting drive…*, then packages, *Installing Mudos
   Console*, *Keeping a clean installer on disk…* (or *Skipping the on-disk
   installer…* under 64 GiB), *Adding Mudos to the firmware boot menu…*,
   *Installation complete!*
3. Before restarting, open a text console if available (Ctrl+Alt+F2) and
   copy `/tmp/mudos-install.log` to the stick's seed partition or another USB.

**Pass:** Reaches **Mudos OS Is Installed!**; the log has **no** `wipefs -af
/dev/<drive>` and no `sgdisk --zap-all`; the only `wipefs -a` lines name the new
MUDOS partitions; Variant S shows `btrfs filesystem resize` before `sfdisk … -N`.
**Fail:** Any error; any command against the whole drive's partition table
other than `sgdisk -n 0:…` and `sfdisk -N <CachyOS root>`.

`[ ] Pass / [ ] Fail / Notes:`

### PC-10 — Firmware boot entries
1. Choose **Restart Now** and remove the stick.
2. Enter firmware setup (or the boot menu) and look at the boot options.

**Pass:** A new **Mudos** entry exists and is first; the CachyOS entry
(**Limine** or similar) and any other entries are still present; the PC
starts Mudos by default.
**Fail:** CachyOS entry missing or renamed; Mudos entry missing.

`[ ] Pass / [ ] Fail / Notes:`

---

## C. Both systems boot

### PC-11 — First Mudos boot
1. Let the PC start Mudos.

**Pass:** Plymouth Mudos splash, then onboarding within ~2 minutes; the seed
applied Wi-Fi and theme (Liquid) without asking.
**Fail:** Boot loops, emergency shell, missing seed settings.

`[ ] Pass / [ ] Fail / Notes:`

### PC-12 — CachyOS still boots and is intact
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

`[ ] Pass / [ ] Fail / Notes:`

### PC-13 — Partition table after install
1. From CachyOS: `lsblk -o NAME,SIZE,FSTYPE,PARTLABEL,PARTUUID` and
   `sudo sgdisk -v /dev/<drive>`.

**Pass:** Original partitions keep their numbers and PARTUUIDs (Variant S: the
CachyOS root is smaller, same start); new `MUDOS-ESP` (vfat, 2 GiB),
`MUDOS-ROOT` (btrfs), `MUDOS-RECOVERY` (ext4, 24 GiB, if ≥ 64 GiB) follow;
`sgdisk -v` reports no problems.
**Fail:** Overlaps, renumbered or missing original partitions.

`[ ] Pass / [ ] Fail / Notes:`

### PC-14 — Switching back and forth
1. Boot Mudos → CachyOS → Mudos three times using the firmware boot menu.
2. In CachyOS, run a kernel update (`sudo pacman -Syu`) if one is available,
   then boot Mudos again.
3. In Mudos, run **System › Updates › Update system** (PC-40), then boot
   CachyOS again.

**Pass:** Every boot succeeds; each system's updates touch only its own ESP.
**Fail:** One system's update breaks the other's boot.

`[ ] Pass / [ ] Fail / Notes:`

---

## D. Console setup and hardware

### PC-20 — Onboarding
1. Complete onboarding: language/region, time zone, Wi-Fi (already set),
   theme, accounts (skip some), controller check.

**Pass:** Each step accepts gamepad input; skipping works; Home shows at the
end with seeded artwork keys active (game art loads).
**Fail:** Stuck step; seed values ignored.

`[ ] Pass / [ ] Fail / Notes:`

### PC-21 — GPU, Vulkan and Gamescope sanity
1. **System › About this console**: check GPU and driver.
2. Launch a native Vulkan game and a Proton game; turn on **Performance
   overlay** from the Guide (Detailed).
3. Change **Refresh rate** / resolution if offered and confirm the picture.

**Pass:** Correct GPU listed (NVIDIA: proprietary driver); games run at the
display's native resolution and refresh; overlay shows GPU load and FPS; no
tearing or black frames on game switch.
**Fail:** Software rendering (llvmpipe), wrong resolution, crashes.

`[ ] Pass / [ ] Fail / Notes:`

### PC-22 — Multi-controller
1. Connect an Xbox-style pad (USB) and a second pad (Bluetooth, pair it via
   **System › Controllers** / Quick settings › Bluetooth).
2. **System › Controllers**: check both listed with player numbers; press A on
   each to rumble.
3. Start a local co-op PC game (e.g. via Steam) and confirm both players move
   independently.
4. Disconnect and reconnect one pad mid-game.

**Pass:** Both pads work, player slots stable after reconnect, Guide button
opens the Guide from either pad.
**Fail:** Second pad ignored, slots swap, Guide dead.

`[ ] Pass / [ ] Fail / Notes:`

### PC-23 — Stores and launchers
1. Sign in to Steam, Epic, GOG, Xbox (Game Pass), EA, Ubisoft and Battle.net
   from **Accounts**.
2. Install and launch one game from each store you have; quit each from the
   Guide (**Quit game**).

**Pass:** Each sign-in completes; installs show in **Downloads**; each game
starts within a reasonable time and quits back to Home cleanly.
**Fail:** Sign-in loops, install stalls, game never shows or can't quit.

`[ ] Pass / [ ] Fail / N/A per store / Notes:`

### PC-24 — Available search
1. Go to **Available**, press **Y** (`Y: Search` in the hint bar).
2. Type part of a title with the on-screen keyboard; open a result.

**Pass:** Search opens with the keyboard up, covers all stores and systems,
and the result opens its install page.
**Fail:** Y does nothing on some Available states; results missing stores.

`[ ] Pass / [ ] Fail / Notes:`

### PC-25 — Mods and community clients (smoke)
1. Open a mod-capable game's **Manage mods** and install one mod from the Mod
   store; enable, then disable it; launch the game.
2. If you own *Titanfall 2*: its page offers **Northstar**; install and launch it.

**Pass:** Mod state matches the game; Northstar launches.
**Fail:** Mod applied when disabled; Northstar errors.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### PC-26 — Companion computer pairing
1. On the console open **Companion** / **Files from phone or computer**; note
   the 6-character **Pairing code**.
2. On a laptop on the same network, open the shown address, enter the code,
   send a file.

**Pass:** Laptop pairs with the code (no camera), the file arrives (**Received
…**), the device shows under **Paired devices**; five wrong codes lock and
reset the code.
**Fail:** Code rejected, file never arrives.

`[ ] Pass / [ ] Fail / Notes:`

---

## E. Updates and recovery

### PC-40 — Decoupled updates
1. **System › Updates**: set **Release channel** to Dev; **Check for updates**.
2. Use **Update Mudos** (console shell, services, store tools) and **Update
   system** (operating system, drivers) separately; restart when asked.

**Pass:** Each updates only its part and reports **Up to date** afterwards;
CachyOS still boots after **Update system** (PC-14).
**Fail:** Either update fails or touches the other system.

`[ ] Pass / [ ] Fail / Notes:`

### PC-41 — Snapshots
1. After **Update system**, restart and choose an earlier snapshot from the
   boot menu (**Reset › Show the boot menu on the next start** or Limine's
   **Snapshots**).
2. In **System › Updates** the console reports *Running from Snapshot #N*;
   choose **Return to main system**.

**Pass:** Snapshot boots; returning works.
**Fail:** Snapshot unbootable.

`[ ] Pass / [ ] Fail / Notes:`

### PC-42 — Recovery / factory restore (only with MUDOS-RECOVERY)
**Preconditions:** Mudos space ≥ 64 GiB (recovery partition exists).
1. **System › Reset › Factory restore**, confirm, let it restart into the
   on-disk installer; **cancel** there once and restart; confirm Mudos starts
   with data intact.
2. Repeat and complete the restore.
3. Boot CachyOS afterwards.

**Pass:** Cancel leaves everything; the restore reinstalls only `MUDOS-ROOT`
(Mudos data erased, recovery kept) and Mudos starts at onboarding; **CachyOS
boots and passes the PC-12 checks again.**
**Fail:** Restore touches any CachyOS partition or the CachyOS ESP.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### PC-43 — Factory reset without recovery (slice under 64 GiB)
**Preconditions:** Installed with 48–63 GiB for Mudos.
1. **System › Reset › Factory restore**.

**Pass:** Mudos erases its own data and restarts to onboarding without trying
to boot an on-disk installer; CachyOS untouched.
**Fail:** Error about a missing installer partition.

`[ ] Pass / [ ] Fail / N/A / Notes:`
