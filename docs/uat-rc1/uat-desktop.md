# UAT RC1 — Mudos Desktop (Linux desktop app)

Update an existing Mudos Desktop installation to the release candidate, then
test onboarding, the unified game library and the USB Stick Creator. The
sticks made here are used by [uat-steam-deck.md](uat-steam-deck.md) and
[uat-generic-pc.md](uat-generic-pc.md). See [README.md](README.md) for
prerequisites, logs, the bug template and sign-off.

**Build under test:** `v2026.12.25-dev.12` (`9cc8425e` or newer). Build Desktop
and fresh ISOs from the same commit; record the actual tag, commit and image.

**Machine:** CachyOS (or another Arch-based desktop) with GNOME/KDE, a GPU
that runs Proton games, Steam installed, internet, a 16 GB+ USB stick you can
erase, and administrator (polkit) rights.

---

## A. Update and onboarding

### DSK-01 — Find how Desktop is installed
**Preconditions:** Mudos Desktop is installed on this PC.
1. In a terminal: `which -a mudos-desktop`.

**Pass:** One result: `~/.local/bin/mudos-desktop` (user install) or
`/usr/bin/mudos-desktop` (system-wide). Record which.
**Fail:** Two different installs (remove one and note it).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-02 — Update the existing install
**Preconditions:** Previous Desktop version installed and used (has
settings). Close Mudos Desktop.
1. Either download the release's `mudos-desktop-<tag>` bundle and run its
   `install-desktop.sh`, or from a `dev` checkout at the release commit:
   - user install: `./desktop/install-desktop.sh --user`
   - system-wide: `sudo ./desktop/install-desktop.sh`
2. Start Mudos Desktop from the app menu.
3. Search the app menu for *Mudos*. If an older system-wide install exists
   beside a user install, the installer prints the `sudo … --uninstall`
   command to remove it.

**Pass:** Installer ends with *Installed Mudos Desktop for user …* (or
system-wide equivalent) and, if the SDK is present, *Discord: helper
installed*; the app starts; previous settings, keys and library are kept.
The app menu shows one Mudos Desktop and one USB Stick Creator entry.
**Fail:** Installer error, app doesn't start, settings lost, duplicate app
menu entries.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-03 — Onboarding (fresh profile)
**Preconditions:** DSK-02 passed; back up the profile, have test accounts and a RomM
server available. Close Desktop before moving the profile.
1. Start with a clean profile: `mv ~/.config/mudos ~/.config/mudos.bak` (restore
   it afterwards) and launch `mudos-desktop --onboarding`.
2. Walk every step: tool checks (**Re-check**, **Install Bundled Tools**),
   stores (Steam API key + **Save**, Epic, GOG, **Xbox / Game Pass**, **EA app**,
   **Ubisoft Connect** and **Battle.net** sign-in; DSK-04 covers their edge cases), artwork keys
   (**Verify & Save Keys**), RomM / RetroAchievements; use **Back**, **Skip for
   Now** and **Skip Setup** once each.
3. Sign in to Epic and GOG via an SSO provider that opens a pop-up. Repeat
   using **Open in External Browser** and complete the paste step.
4. In the embedded Xbox sign-in, use password, code or Authenticator approval
   with a Microsoft account that has a passkey configured.
5. Connect RomM using its server address and **Pairing Code or API Token**.
   The button that opens RomM goes to `<server>/client-api-tokens` (RomM's
   Client API Tokens page), not `/settings/control-panel`. Pair once with **Address at home** empty, then again with the optional
   local address filled in. Verify the library loads through that address at
   home.
6. Sign in to Discord (with the Discord helper installed). Check the device
   code while waiting, approve in the browser and watch the row update.

**Pass:** Each step saves what it shows; missing tools are reported with an
**Install Now** / **Copy Command** fix; skipping leaves the app usable. SSO
pop-ups and external browser completion work. Xbox offers password, code or
Authenticator instead of forcing a passkey prompt. RomM pairs with or without
the optional local URL. Discord displays its device code, then shows
**Connected** / **Connected ✓** without restarting onboarding.
**Fail:** A step crashes or loses entered values; SSO reload loop; forced
passkey; RomM opens the wrong page; RomM pairing code treated as the local
URL; stale Discord sign-in row.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-04 — EA, Ubisoft and Battle.net sign-in windows
**Preconditions:** DSK-03 done; EA, Ubisoft and Battle.net test accounts, one
linked to Steam and one to Xbox (README test accounts). Optional: run the app
as `MUDOS_DESKTOP_DEBUG=1 mudos-desktop 2>&1 | tee ~/mudos-desktop.log` and
attach the log to any failure (it records addresses without their queries).
1. **EA app**: sign in with EA email; sign out; sign in again through
   **Steam**, then through **Microsoft** (SSO pop-up).
2. **EA app**: start a sign-in and close the window before finishing. Start
   it again at once and complete it.
3. **Ubisoft Connect**: open the sign-in window and wait 10 seconds before
   doing anything, then sign in with email. Sign out and sign in through
   **Xbox**, including Microsoft's emailed code (the last digit submits it).
4. **Battle.net** runtime: sign in through **Steam**. If Battle.net asks to
   log in or create an account after Steam approves (a first-time Steam link),
   complete it; then sign out and repeat once the accounts are linked.
5. In **Settings › Accounts** check each row shows the signed-in account.

**Pass:** Every sign-in finishes and its window closes by itself. Closing an
EA window midway leaves nothing behind: the next EA sign-in works (no *Error:
Connection lost*, no *Another EA sign-in is still open*). The Ubisoft window
shows no error while idle. Microsoft's code page moves on after the last
digit. Battle.net via Steam finishes once the accounts are linked. If a sign-in
page ever stops, the window says *The … sign-in page stopped unexpectedly*
instead of freezing.
**Fail:** *Error: Connection lost* (EA); *did not return a session ticket*
before signing in (Ubisoft); Microsoft code page freezes; Battle.net returns
to its login screen with linked accounts; a row stays *not signed in*.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## B. Library and launching

### DSK-10 — Unified library
**Preconditions:** Desktop updated; onboarding completed or skipped; restore the
original profile if needed.
1. Sign in or link: Steam, Epic, GOG, EA, Ubisoft, Battle.net; enable Flathub
   games, emulation (ROM folder) and Ports.
2. Open **Home** / Library and filter by each source.

**Pass:** Games from every linked source appear once each, with artwork and
source badges; empty sources show **No Games Found Yet** guidance rather than
errors.
**Fail:** Duplicates, missing sources, crash on filter.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-11 — Launch games
**Preconditions:** Test games are installed or ready to install in each available source.
1. Launch: a native Steam game, a Proton Steam game, an Epic game, a GOG game,
   an emulated ROM, a native port, a Flathub game.
2. Quit each from inside the game.

**Pass:** Each starts (Proton/umu runtime set up automatically) and Desktop
notices when it quits.
**Fail:** A launch fails or leaves Desktop thinking the game still runs.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-12 — Native Steam Workshop link
**Preconditions:** Two installed Steam games, one with and one without the Steam
store's Workshop category.
1. Open an installed Steam game that has a Workshop.
2. Its page shows **Steam Workshop**; press it with the Steam client stopped
   so the cold-start path is tested. Repeat with Steam already running.
3. Open an installed Steam game whose store page has no Workshop category.
   Check that **Steam Workshop** is absent and that **Mods** remains
   available.

**Pass:** Opens the game's Workshop in the Steam client (not a browser
login page), including after Steam starts from cold. Only Workshop games
offer the Workshop link; Mods remains available.
**Fail:** Button missing on a Workshop game, shown on a game without Workshop,
or opens the wrong page.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-13 — Available store and downloads
**Preconditions:** Desktop running with internet access.
1. Browse the store view (*Loading Store & PC Ports…*); search; install a
   free game or port.
2. Watch **Downloads & Installs**.

**Pass:** Search results load; download progress updates; the game appears in
the library when done.
**Fail:** *Store unavailable* with network up.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-14 — A press shows at once, and a failure is said
**Preconditions:** One game installed, one available to install.
1. Open the available game and press **Install**. Open its page again while it
   downloads, then cancel it in **Downloads**.
2. Press **Play** on the installed game, then **Force Stop** on the banner.
3. On a game's page change frame generation, the overlay, Proton and the star.
   Close the page, open it again and check they were kept.
4. In **Settings**, type a wrong SteamGridDB key and press **Verify & Save Keys**.
5. Unplug the network and press **Install** on another game.

**Pass:** Each button says what it is doing straight away (*Installing…*,
*Stopping…*, *Cancelling…*, *Verifying…*) and takes no second press. The banner
is up as soon as Play is pressed. A failure gives its reason, the button comes
back, and a setting that did not save returns to what it was. The mistyped key
stays in its box.
**Fail:** Nothing seen on a press, two downloads of one game, an error with no
message or an empty one, or a setting shown that was not kept.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## C. USB Stick Creator

Open with **USB Stick Creator** from the app, or `mudos-desktop --usb-creator`.

### DSK-20 — Builds and channels
**Preconditions:** Updated USB Stick Creator is open; internet access and, for the
local-build check, a source checkout.
1. Check the three builds: **Standard PC Build**, **Handheld Build (Steam
   Deck)**, **ASRock BC-250 Build**, each with its description.
2. **Release Channel**: switch **Main (Stable)** ↔ **Dev (Pre-release)**.
3. For any published RC ISO, verify its size is less than 2 GiB and record
   its release tag/commit.
4. Select **Build Local ISO** if running from a source checkout. Cancel or
   refuse administrator authorization when prompted; confirm the creator
   returns to an actionable state with an explanation.

5. Disconnect the network and look up an ISO again; reconnect.

**Pass:** Each build/channel looks up the right ISO (*Looking up latest … ISO
(Dev)*), or explains *No published … ISO release found* for a missing one.
Offline (or GitHub rate-limited) is reported as such, not as *No published …
ISO release found*.
Published ISO assets are below the GitHub release size limit. Refused
authorization or a failed local build shows a clear error and permits
retry.
**Fail:** Wrong ISO name or channel; ISO exceeds the release size limit;
failed local build stays stuck.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-21 — Steam Deck ISO download, cancel and restart
**Preconditions:** Disposable USB stick selected; handheld release ISO available and
not already cached.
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

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-22 — Generic PC ISO download and cache
**Preconditions:** Standard PC release ISO available; enough disk space for the download.
1. **Standard PC Build**; download to completion.
2. Repeat the selection: it shows *Using cached …* and verifies instead of
   downloading again.

**Pass:** Download, verification and cache reuse work.
**Fail:** Re-downloads every time; verification skipped.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-23 — Drive selection and safety
**Preconditions:** A removable stick and optional external USB SSD are available.
1. **Refresh Drives** with no stick, then with the stick, then with an
   external USB SSD.
2. Check the internal drives are never listed.
3. If you have a USB drive over 128 GB, or one with a mounted volume, start a
   write to it and read the confirmation, then cancel.

**Pass:** Only removable USB drives appear (*No removable USB drives detected —
plug one in and refresh* when none); the confirmation names the device
(*Erase /dev/sdX and flash …?*), lists its mounted volumes, and asks a second
time for a drive over 128 GB.
**Fail:** An internal or system drive offered.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-24 — Cancel mid-write and mid-verify
**Preconditions:** Disposable stick and verified fresh ISO available; administrator
access.
1. Start a write (**Erase & Flash USB**); approve the administrator prompt
   (*Waiting for administrator authorization*).
2. Cancel during *Writing USB…*; check the stick; start again.
3. Cancel during *Verifying flashed USB image (SHA-256)…*; start again.

**Pass:** Each cancel stops within seconds with a clear message (*Stop
creation. A USB write may leave an incomplete image.*); the stick is not
reported as ready; the next attempt writes and verifies from scratch.
**Fail:** Cancel ignored; a half-written stick reported as ready.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-25 — Full write, verification and MUDOS-SEED
**Preconditions:** Fresh handheld and PC ISOs; two disposable sticks and test
accounts from README.md. Record results per store and per stick.
1. Fill the seed: **Wi-Fi Network Name (SSID, optional)** and **Wi-Fi
   Passphrase**, **Default Theme** (**Liquid (Default)**), **Default
   Performance Overlay** (**Compact**/**Detailed**), **Enable Frame Generation
   (LSFG-VK) by default**, **SteamGridDB API Key**, **IGDB Client ID** /
   **Secret**, **RomM Server URL** / **RomM Client API Token**,
   **RetroAchievements Username** / **Web API Key**, **Home Save Backup Host
   (SFTP)** / **Username** / **Remote Folder**. Use **Import from Mudos
   Desktop** to pre-fill keys once.
2. In **Accounts to Pre-Seed (Optional)** enable **Pre-seed my accounts**.
   Sign in to Epic Games, GOG, EA, Ubisoft, Battle.net, Xbox / Game Pass,
   Discord and Fluxer (approve the social device handoffs in the browser).
   Rows start *not signed in* even for accounts signed in to this PC's
   Settings; the section explains that provider security means the console
   needs its own sign-ins.
   Confirm each row shows the intended account. Check the six-digit
   **Console PIN**, including leading zeros if present, and use **Make a new
   PIN** once. Keep the final PIN privately until first boot.
3. Check **Also sign in to launcher runtimes** enables the separate
   Ubisoft Connect and Battle.net runtime rows. For one stick test these
   optional sign-ins (each installs its Windows client in staging); leave
   them off on the other stick to exercise deferred runtime sign-in.
4. Check that account sign-ins run in the separate staging home
   (`~/.cache/mudos/usb-staging` by default). Confirm the Desktop's own
   store/social sessions remain usable. Xbox uses the shared Secret Service
   keyring by design.
5. Choose **One-time stick** (on by default) for the Deck stick, off for the
   PC stick. **Create Bootable USB**; wait for *Adding the console to Home Saves…* (when
   Home Saves is set up on this PC) and verification.
6. Confirm the completion dialog displays the chosen Console PIN. Re-plug
   the stick, mount `MUDOS-SEED` and check both `mudos-seed.json` and
   `mudos-accounts.enc`. Inspect the JSON locally for Wi-Fi, time zone,
   appearance/defaults and the correct `accountsOneTime` boolean. Check
   that storage of store/social tokens and secret settings is confined to the
   encrypted bundle.
7. After a successful write, check the staging home has been removed (not while
   `MUDOS_UAT_KEEP_STAGED_SIGNINS=1` is set: see Close-out in the README). Enable
   pre-seeding again for the second stick and verify the staging store/social
   sign-ins start fresh (except shared Xbox keyring state). Sign in separately,
   select the other one-time setting, record its PIN privately and repeat
   the write and verification.
8. Enable pre-seeding, start an EA (or Battle.net runtime) sign-in and close
   Mudos Desktop before finishing it. Then run `pgrep -af usb-staging` and
   `pgrep -af maxima-cli`. Start Desktop and pre-seed again.
9. With the Ubisoft Connect runtime signed in for a stick you can write again,
   make its session incomplete before writing: `chmod 000` the `.bin` files in
   `store/` under `~/.cache/mudos/usb-staging/.local/share/optima/connect-prefix/drive_c/users/steamuser/AppData/Local/Ubisoft Game Launcher/`.
   Create the stick, then make a new one for any console test.

**Pass:** *Bootable Mudos (…) USB stick created.* / **USB Stick Ready**; the
PIN is six digits, and both seed files exist on each stick. The JSON has the
expected non-account settings and wipe flag, with no plaintext store/social
tokens or metadata, RomM, RetroAchievements or Home Saves secrets. Each write
cleans up its staging sign-ins, and the original Desktop accounts still work.
A Home Saves key for the new console is listed when Home Saves is on. In step 9
the PIN screen and the finished message say that Ubisoft Connect's sign-in
can't be carried and to sign in on the console; a normal stick says neither. SD-05,
SD-06, PC-09 and PC-20 verify copy, wipe choice and PIN unlock end to end.
**Fail:** Verification fails; missing encrypted bundle; plaintext credentials;
incorrect PIN display or wipe flag; stale staging accounts carried to the
next stick; original store sessions lost; a staging service, `maxima-cli`
or Discord helper still running after Desktop closed (step 8).

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-26 — Export seed only and local ISO
**Preconditions:** Portable keys filled in; a spare disposable stick, or re-create
the DSK-25 stick before DSK-27.
1. **Export Seed File Only** → **Save mudos-seed.json…**; inspect it.
2. **Choose Local .iso…** with a fresh ISO built from `9cc8425e` or newer;
   disable account pre-seeding and write a stick from it.

**Pass:** Exported JSON holds Wi-Fi, time zone, appearance and defaults, and
where RomM, RetroAchievements and Home Saves are and who signs in, but no
keys, tokens, passwords or SSH private key (a stick without the PIN bundle
carries no secrets). Local ISO path shown (*Local
ISO: …*) and written/verified. With pre-seeding disabled the stick contains
the configuration JSON only.
**Fail:** Export empty; any key, token or password in the JSON; local ISO ignored.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-27 — Sticks boot (cross-check)
**Preconditions:** Both DSK-25 sticks are ready and still contain their encrypted
account bundles.
1. Use the Deck stick in [uat-steam-deck.md](uat-steam-deck.md) SD-02 and the PC
   stick in [uat-generic-pc.md](uat-generic-pc.md) PC-03.

**Pass:** Both boot and their seeds are detected by the installer.
**Fail:** Either stick fails to boot or its configuration seed is not detected.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

---

## D. Desktop updates and settings (smoke)

### DSK-30 — Settings persistence
**Preconditions:** Desktop updated and running.
1. Change a setting (theme/defaults), quit, restart Desktop, then reboot.

**Pass:** Settings kept.
**Fail:** Settings lost on app restart or reboot.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`

### DSK-31 — Guide overlay and mods (smoke)
**Preconditions:** A game with Guide support and a mod-capable game are available.
1. Launch a game from Desktop and open the Guide overlay (if enabled).
2. On a mod-capable game, open **Mods**, install and enable one mod.

**Pass:** Overlay shows over the game; mod applied on next launch.
**Fail:** Guide fails over a supported game or mod is not applied.

`[ ] Pass / [ ] Fail / [ ] Blocked / [ ] N/A — Notes:`
