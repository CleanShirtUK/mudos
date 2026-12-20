# UAT RC1 — Mudos Desktop (Linux desktop app)

Update an existing Mudos Desktop installation to the release candidate, then
test onboarding, the unified game library and the USB Stick Creator. The
sticks made here are used by [uat-steam-deck.md](uat-steam-deck.md) and
[uat-generic-pc.md](uat-generic-pc.md). See [README.md](README.md) for
prerequisites, logs, the bug template and sign-off.

**Machine:** CachyOS (or another Arch-based desktop) with GNOME/KDE, a GPU
that runs Proton games, Steam installed, internet, a 16 GB+ USB stick you can
erase, and administrator (polkit) rights.

---

## A. Update and onboarding

### DSK-01 — Find how Desktop is installed
1. In a terminal: `which -a mudos-desktop`.

**Pass:** One result: `~/.local/bin/mudos-desktop` (user install) or
`/usr/bin/mudos-desktop` (system-wide). Record which.
**Fail:** Two different installs (remove one and note it).

`[ ] Pass / [ ] Fail / Notes:`

### DSK-02 — Update the existing install
**Preconditions:** Previous Desktop version installed and used (has
settings). Close Mudos Desktop.
1. Either download the release's `mudos-desktop-<tag>` bundle and run its
   `install-desktop.sh`, or from a `dev` checkout at the release commit:
   - user install: `./desktop/install-desktop.sh --user`
   - system-wide: `sudo ./desktop/install-desktop.sh`
2. Start Mudos Desktop from the app menu.

**Pass:** Installer ends with *Installed Mudos Desktop for user …* (or
system-wide equivalent) and, if the SDK is present, *Discord: helper
installed*; the app starts; previous settings, keys and library are kept.
**Fail:** Installer error, app doesn't start, settings lost.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-03 — Onboarding (fresh profile)
1. Start with a clean profile: `mv ~/.config/mudos ~/.config/mudos.bak` (restore
   it afterwards) and launch `mudos-desktop --onboarding`.
2. Walk every step: tool checks (**Re-check**, **Install Bundled Tools**),
   stores (Steam API key + **Save**, store **Sign In** buttons), artwork keys
   (**Verify & Save Keys**), RomM / RetroAchievements; use **Back**, **Skip for
   Now** and **Skip Setup** once each.

**Pass:** Each step saves what it shows; missing tools are reported with an
**Install Now** / **Copy Command** fix; skipping leaves the app usable.
**Fail:** A step crashes or loses entered values.

`[ ] Pass / [ ] Fail / Notes:`

---

## B. Library and launching

### DSK-10 — Unified library
1. Sign in or link: Steam, Epic, GOG, EA, Ubisoft, Battle.net; enable Flatpak
   games, emulation (ROM folder) and Ports.
2. Open **Home** / Library and filter by each source.

**Pass:** Games from every linked source appear once each, with artwork and
source badges; empty sources show **No Games Found Yet** guidance rather than
errors.
**Fail:** Duplicates, missing sources, crash on filter.

`[ ] Pass / [ ] Fail / N/A per source / Notes:`

### DSK-11 — Launch games
1. Launch: a native Steam game, a Proton Steam game, an Epic game, a GOG game,
   an emulated ROM, a native port, a Flatpak game.
2. Quit each from inside the game.

**Pass:** Each starts (Proton/umu runtime set up automatically) and Desktop
notices when it quits.
**Fail:** A launch fails or leaves Desktop thinking the game still runs.

`[ ] Pass / [ ] Fail / N/A / Notes:`

### DSK-12 — Native Steam Workshop link
1. Open an installed Steam game that has a Workshop.
2. Its page shows **Steam Workshop**; press it.

**Pass:** Opens the game's Workshop in the Steam client (not a browser
login page).
**Fail:** Button missing or opens the wrong page.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-13 — Available store and downloads
1. Browse the store view (*Loading Store & PC Ports…*); search; install a
   free game or port.
2. Watch **Downloads & Installs**.

**Pass:** Search results load; download progress updates; the game appears in
the library when done.
**Fail:** *Store unavailable* with network up.

`[ ] Pass / [ ] Fail / Notes:`

---

## C. USB Stick Creator

Open with **USB Stick Creator** from the app, or `mudos-desktop --usb-creator`.

### DSK-20 — Builds and channels
1. Check the three builds: **Standard PC Build**, **Handheld Build (Steam
   Deck)**, **ASRock BC-250 Build**, each with its description.
2. **Release Channel**: switch **Main (Stable)** ↔ **Dev (Pre-release)**.

**Pass:** Each build/channel looks up the right ISO (*Looking up latest … ISO
(Dev)*), or explains *No published … ISO release found* for a missing one.
**Fail:** Wrong ISO name or channel.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-21 — Steam Deck ISO download, cancel and restart
1. Choose **Handheld Build (Steam Deck)**, **Use latest GitHub Release ISO**,
   Dev; start **Create Bootable USB** with a stick selected; cancel during
   *Downloading Mudos OS ISO…* with the cancel button.
2. Start again.
3. Let it finish downloading.

**Pass:** Cancel stops promptly (*USB Creation Cancelled* / *Cancelled before
writing to the USB*), the stick is untouched, no partial `.part` file is left
in the cache; the second attempt downloads (record whether it resumed or
restarted from 0 — restart is acceptable for RC1) and verifies the SHA-256.
**Fail:** Hangs on cancel; a partial file is used; checksum error on a good
connection.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-22 — Generic PC ISO download and cache
1. **Standard PC Build**; download to completion.
2. Repeat the selection: it shows *Using cached …* and verifies instead of
   downloading again.

**Pass:** Download, verification and cache reuse work.
**Fail:** Re-downloads every time; verification skipped.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-23 — Drive selection and safety
1. **Refresh Drives** with no stick, then with the stick, then with an
   external USB SSD.
2. Check the internal drives are never listed.

**Pass:** Only removable USB drives appear (*No removable USB drives detected —
plug one in and refresh* when none); the confirmation names the device
(*Erase /dev/sdX and flash …?*).
**Fail:** An internal or system drive offered.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-24 — Cancel mid-write and mid-verify
1. Start a write (**Erase & Flash USB**); approve the administrator prompt
   (*Waiting for administrator authorization*).
2. Cancel during *Writing USB…*; check the stick; start again.
3. Cancel during *Verifying flashed USB image (SHA-256)…*; start again.

**Pass:** Each cancel stops within seconds with a clear message (*Stop
creation. A USB write may leave an incomplete image.*); the stick is not
reported as ready; the next attempt writes and verifies from scratch.
**Fail:** Cancel ignored; a half-written stick reported as ready.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-25 — Full write, verification and MUDOS-SEED
1. Fill the seed: **Wi-Fi Network Name (SSID, optional)** and **Wi-Fi
   Passphrase**, **Default Theme** (**Liquid (Default)**), **Default
   Performance Overlay** (**Compact**/**Detailed**), **Enable Frame Generation
   (LSFG-VK) by default**, **SteamGridDB API Key**, **IGDB Client ID** /
   **Secret**, **RomM Server URL** / **RomM Client API Token**,
   **RetroAchievements Username** / **Web API Key**, **Home Save Backup Host
   (SFTP)** / **Username** / **Remote Folder**. Use **Import from Mudos
   Desktop** to pre-fill keys once.
2. **Create Bootable USB**; wait for *Adding the console to Home Saves…* (when
   Home Saves is set up on this PC) and verification.
3. Re-plug the stick; mount the `MUDOS-SEED` partition and open
   `mudos-seed.json`.

**Pass:** *Bootable Mudos (…) USB stick created.* / **USB Stick Ready**; the
seed file holds the values entered, with no Steam/Epic/
GOG sign-in tokens (*OAuth sign-ins stay on the target device*); a Home Saves
key for the new console is listed when Home Saves is on.
**Fail:** Verification fails; seed missing fields or contains live tokens.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-26 — Export seed only and local ISO
1. **Export Seed File Only** → **Save mudos-seed.json…**; inspect it.
2. **Choose Local .iso…** with a downloaded ISO; write a stick from it.

**Pass:** Exported file matches DSK-25's fields; local ISO path shown (*Local
ISO: …*) and written/verified.
**Fail:** Export empty; local ISO ignored.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-27 — Sticks boot (cross-check)
1. Use the Deck stick in [uat-steam-deck.md](uat-steam-deck.md) SD-02 and the PC
   stick in [uat-generic-pc.md](uat-generic-pc.md) PC-03.

**Pass:** Both boot and their seeds are detected by the installer.

`[ ] Pass / [ ] Fail / Notes:`

---

## D. Desktop updates and settings (smoke)

### DSK-30 — Settings persistence
1. Change a setting (theme/defaults), quit, restart Desktop, then reboot.

**Pass:** Settings kept.

`[ ] Pass / [ ] Fail / Notes:`

### DSK-31 — Guide overlay and mods (smoke)
1. Launch a game from Desktop and open the Guide overlay (if enabled).
2. On a mod-capable game, open **Mods**, install and enable one mod.

**Pass:** Overlay shows over the game; mod applied on next launch.

`[ ] Pass / [ ] Fail / N/A / Notes:`
