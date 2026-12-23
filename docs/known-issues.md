# Known issues

Found in UAT, newest first: the details. Each heading (or bullet) says when
it was fixed; an entry with no fix noted is still open. The prioritised list
to work from, with what is still to do, is [backlog.md](backlog.md).

## Mudos Desktop sign-ins: EA, Microsoft SSO, Discord and the Battle.net runtime (2026-12-22) — fixed in c0d33fa

Four Desktop blockers from v1 testing; each root cause was reproduced
against WebKitGTK 2.54 (or read in the daemon) before the fix.

- **EA: "non-HTTPS redirect" error.** EA's OAuth ends with a redirect to
  `qrc:///html/login_successful.html?code=…` (the EA app's own page).
  WebKit fails that load ("Redirection to URL with a scheme that is not
  HTTP(S)") and paints an error page; `dialogs.py` only watched
  `load-changed`. The view now stops non-web navigations in
  `decide-policy`, finishes on the capture URL there or in `load-failed`,
  and otherwise reads `remid`/`sid` for `ea.com` from its own ephemeral
  cookie jar (`{"cookies": …}`, as `WebSignIn.qml` sends).
- **EA with Microsoft: locks up.** A pop-up built with only
  `related_view` gets fresh `WebKitSettings` and user content manager
  (WebKit's `new_with_related_view` passes them; PyGObject's constructor
  did not), so it had no `NO_PASSKEY_JS` and no window-opening settings:
  it never loaded, and it was a modal window over the dialog. Pop-ups now
  share both, are not modal, and close with the sign-in or the dialog.
- **Discord: the dialog never closes.** `ctx.social.start()` runs only in
  console mode, so on Desktop `Social.changed()` set an event no loop
  waited on and `social.changed` was never sent. Without the loop, a
  change now runs one refresh. The Desktop dialog (Discord and Fluxer)
  shows the code, follows `social.changed` and polls `social.overview`
  every 3 s, and drops both when closed.
- **Battle.net runtime: no callback on Desktop.** The Battle.net client's
  browser page posts the token to `https://localbattle.net:<port>`, which
  presents a per-prefix self-signed certificate. The console trusts it in
  NSS for its own web view; on Desktop the prefix used the host's browser,
  which refuses it, so `UnifiedAuth` never received a token (store
  sign-in, a normal web page, was unaffected). Battle.net's prefix now
  routes its browser to Mudos on Desktop as well; the desktop daemon
  watches the link spool (without registering itself as the user's
  browser) and sends the listener's certificate with `game.openUrl`; the
  app opens the page in a window that trusts only that certificate for
  `localbattle.net`, and closes it on `game.authConfirmed`. The user's NSS
  database is not touched on Desktop.

## Privileged console actions, SSH keys and first-boot reliability (2026-12-18)

Local regression tests passed for the following six fixes. Console UAT is
due through System › Updates on the Dev channel.

- **Storage helper (bf6e01b).** Both mount and format check disk ancestry,
  recovery labels and all reported mountpoints before any destructive or
  privileged operation. Test with a disposable game drive, including native
  execution, eject and reconnect.
- **Polkit (2f46a50).** The helper checks the system service or mudosd cgroup.
  The console PAM session is matched against a trusted system unit's leader
  so boot and recovery work even when logind moves their processes into a
  session scope. Ordinary login sessions and game scopes fail the check.
  Check boot, recovery, update, Wi-Fi, Bluetooth and power on the console.
  This scopes direct systemd authorization. Local code running as the console
  UID still shares its user systemd manager, files and daemon RPC socket.
- **Remote access (4c405d8).** The SSH policy precedes the older Dev ISO
  policy and is refreshed on update if SSH is active. Only the mudos account
  can authenticate with a public key. Review the requesting device, key name
  and SHA-256 fingerprint in Liquid and Blades. Exercise rejection, expiration,
  approval, repeat submission and turning SSH off while a request is pending.
- **Storage watcher (b3ff4eb).** A real SQLite connection verifies discovery
  and auto-mount after hot-plug. The watcher retries after exceptions.
  Check drive readiness and disconnected game badges after replugging.
- **Seed applier (c353453).** The user's actual home is used and the config
  directories are owned by that user. A private root-owned runtime directory
  holds the 0640 copy only while the seed is being applied. The service waits
  for the socket and retries on failure. Check a fresh seeded test install,
  including a delayed daemon startup and removal of the local seed on success.
- **Helper errors and install (1ef8c55).** Failed unit starts include their
  journal diagnostics. Local archive fixtures verify pin changes and
  installation with and without the architecture document. Check an external
  drive error in the console UI, and Game Pass and GOG after the update.

## Factory restore needs a full image pass (2026-12-16)

In a disposable UEFI VM, the offline installer erased the fixture's player
data, restored its clean installation, rejected a different disk and kept
three verified installers after an update. The recovery helper set UEFI
BootNext and the VM started the installer from that entry. The fixture used the live
installer environment with a minimal target. Its keyring and Limine
maintenance commands were stubs. The first fresh round 2 image must show
that Factory restore starts via firmware, that cancelling leaves the old
installation intact, and that a full offline reinstall boots to setup.

## GTA VI on the BC-250: works end to end, held back by heat (2026-12-15, BC-250)

The user's own dump (PPSA38500 v01.002.001), converted with Packwright, is in
RomM (ps5, rom 3582). It downloads, is re-packed as LZ4 on the console
(243.6 GB zstd -> 272.6 GB LZ4), starts through `kytyps5-run.sh`, comes to the
front, takes the pad, plays, and quits back to Mudos with PS5 mode undone
(scx stopped, GPU back on its governor, sysctls and zswap restored). Fixed on
the way: the window's app id (a358067), Guide opening both menus (569ee7b).

What limits it is heat, not Mudos or Kyty:
- At the governor's 80 °C the GPU sat at about 1220 of 1850 MHz, 100 % busy,
  fans at full; in a cutscene 18.7 fps rendered (37 shown with FSR 3 frame
  generation), 1 % low 14.4. CPU about 55 % a core, memory not waiting (0.4 %).
- At 85 °C the clock came back to 1830 MHz and the shown frame rate to 55-59,
  but the GPU peaked at 87-88 °C and the CPU at 91. The limit is now 83/78
  (d9ea069): community figures for this board are 70-85 °C under load,
  instability over 90.
- Better airflow (case redesign, user, pending) is what raises it further.

Still open:
- The seeded "60 FPS" patch doesn't lift the 30 fps cap at 60 Hz (its note
  wants 120 Hz forced on); Kyty's shipped patch file has no "Unlock FPS",
  which the community post used. To try: 720p instead of 1080p, and the
  frame-rate patch question, once cooling is settled.
- `amdgpu: Failed to create signal event notification slot` (and Kyty's
  `KfdEopEvent: CREATE_EVENT failed`) at every launch: Kyty falls back, the
  game runs. Noise.
- The first GTA VI launch put the pad on player 2: a virtual test pad (UAT
  tooling, now gone) was player 1. A real second pad would do the same; Kyty
  has `KYTY_PAD_FOLLOW` for that, not tried.

## Every Steam game installs its Windows build, native versions included (2026-12-14, BC-250) — fixed in fa544ef, 382487b

Mudos installs Steam games with `aurelia install <app>` and no `--platform`
(`steam.py` `install`; `--platform` only after a "would swap" error). Aurelia
0.5.8's automatic choice is **Windows for every game tried**, native ports
included: `aurelia install <id> --dry-run --json` → `"platform": "windows"` for
Portal (400), FEZ (224760), Stardew Valley (413150), LIMBO (48000), Amnesia
(57300), Half-Life 2 (220), Super Meat Boy (40800), all of which have Linux
depots (`--platform linux` dry-runs fine; SMB Linux 172 MB vs Windows 362 MB).
Aurelia has no global platform setting (`aurelia config show`), only per game
(`config game <id> --platform`, `platform_preference`).

So every Steam game runs through Proton: bigger downloads, a Proton prefix and
first-run redistributables (the hidden DirectX download above), where Steam
itself would install the native build. The Deck's overnight Steam "native"
passes (Portal, FEZ…) were probably Proton runs too.

Fix (proposed default: do what Steam does):
- Install the **Linux build when the game has one** (`aurelia info` platforms
  include Linux): `--platform linux`, falling back to Windows on "no native
  Linux depots" (as for Battle Ram today).
- Respect Valve's choice where it forces Proton for a native game (if Aurelia
  exposes it; otherwise a small Mudos list), and a per-game *Version:
  Linux / Windows* switch in Launch options (F4), for native ports worse than
  their Windows build (Super Meat Boy's 2011 port is a candidate).
- The game page says which build is installed ("Windows version, through
  Proton").
- Existing installs stay as they are (switching re-downloads).

## A game's first-run setup looks hung: Proton fixes download redistributables out of sight (2026-12-14, BC-250) — fixed in 817d365, 34b717c (F17)

Super Meat Boy (Steam, run through Proton: Aurelia picks the Windows build,
"Platform: (auto: windows)", though a Linux build exists) sat on *Applying
compatibility fixes… Preparing Proton configuration* for minutes. Behind the
launch cover, GE-Proton's ProtonFixes ran `winetricks --unattended xact`,
which downloads Microsoft's `directx_Jun2010_redist.exe` (~95 MB) with `curl`:
**41 KB/s** from download.microsoft.com (other downloads were running, but
Steam had managed 8 MB/s), so ~35 min, with a `zenity --progress --pulsate`
window the cover hides. To the player it is hung, with no way to tell.

Cached after once (`~/.cache/winetricks/<verb>/`), so it is a once-per-console
cost per redistributable, but the first game needing each one pays it.

Fix:
1. **Say what is happening, with progress:** the launcher already knows the
   game's scope. Watch it for `winetricks <verb>` and its `curl`/`cabextract`
   children; show "Installing DirectX components (xact) for this game…" and,
   while `curl` downloads into `~/.cache/winetricks/<verb>/`, the file's size
   against the expected size (Content-Length, or winetricks' own size
   table): a real progress bar and speed, as Downloads shows.
2. **Fetch the common ones ahead of time:** the big, common redistributables
   (`directx_Jun2010_redist.exe` for xact/d3dx9/xinput, `vcrun2022`,
   `d3dcompiler_47`) downloaded once into `~/.cache/winetricks` in the
   background (first setup's library build, or the first idle time with a
   network), or shipped in the image. Then the first game only unpacks them.
3. **Priority:** while a game is starting, Mudos's own background downloads
   (RomM, store installs) could pause or slow down, so the launch has the line.


## Home Saves from the seed is only half set up, and nothing says so (2026-12-14, BC-250) — fixed in 30e9cea, 31705e4 (B12; end to end in round 2)

After a seeded install, Home Saves (System › Accounts & Cloud) is **off**:
`saves.homeStatus` → `on: false, host 192.168.0.197, user josh, folder
mudos-saves, hostKey "", publicKey ""`. Games with no store cloud saves (Epic
*Oddworld: Soulstorm*: `legendary info` has no `cloud_save_folder`) are then
backed up nowhere, though the runbook says the seed sets Home Saves up silently.

Why: Home Saves is SSH-key based (`homesaves.py`, `set_up`). Each console makes
its own ed25519 key; the server password is used once to add that key to the
server, and is never kept. The seed (`seed.py`) carries only host, port, user
and folder (no password, no key, by design), and applying it just writes those
into `home-saves/settings.json` with `on` unset. Nothing completes the set-up
and nothing tells the player it is unfinished.

Fix (both parts):
1. **Silent, the way the runbook means it:** when Mudos Desktop writes the
   seed, and its own Home Saves is set up, it makes a *new* key for the
   console, adds the public half to the server with its own working access
   (`authorized_keys`, marked `restrict` and with a `mudos-console` comment
   so it can be found and removed), records the server's host key, and puts
   the console's private key and the host key in the seed (which already
   holds secrets: the RomM token, the RetroAchievements key; same
   `0600`/seed handling). On first boot, `seed.apply` installs the key and
   host key and calls the normal check (`mkdir` over the key, `on: true`).
   Each console gets its own key: no sharing the Desktop's.
2. **If it can't be silent** (the seed has no key, or the server refused it):
   setup's *Your accounts* step, and the Home Saves row, show "Home Saves:
   finish setting up" with the address filled in, asking once for the server
   password. Never a silent half-state.

Also: the runbook's *Seed Auto-Import* step should list Home Saves as needing
part 1 (or the one password prompt) until this lands.

## BC-250 processor speeds below 3,500 MHz never apply; the start-up service fails (2026-12-14) — fixed in c8edf67 (B1)

After the reboot, `bc250-smu-oc.service` failed: `ValueError: Frequency out of
range`. `/etc/bc250-smu-oc.conf` held `frequency = 3000` (written when the
cancelled speed test put back "Stock Safe").

The vendored tool (`bc250_limits.py`) accepts only **3,500–4,500 MHz**: it sets
an *overclock*, and below 3,500 it refuses. Mudos's steps are 3,000 ("Stock"),
3,300 ("Balanced") and 3,500 ("Performance"), and the helper checks
2,000–3,800 then runs `systemctl restart bc250-smu-oc.service … || true`. So:

- **3,000 and 3,300 never apply.** The helper hides the failure; the page
  shows the new speed anyway.
- **The speed test's first two stages stress the stock processor** while the
  page says "Validating Balanced OC (3300 MHz)": a pass there proves nothing
  about 3,300.
- **Each boot logs a failed unit** whenever the saved speed is below 3,500.
- Only 3,500 is a real overclock among the current steps.

Fix:
1. Stock means *no config*: for the stock step the helper removes
   `/etc/bc250-smu-oc.conf` and leaves the service alone (as "Reset to safe
   settings" already does). Going from an applied overclock back to stock
   takes a restart (the SMU keeps the setting): say so on the page.
2. Steps inside the tool's range, e.g. Stock / 3,500 / 3,700 / 4,000 with
   matching voltage scales, and the daemon and helper limits matched to
   3,500–4,500 (check scale values against upstream's guidance first).
3. The helper fails loudly when the apply fails (no `|| true`), and the
   daemon reads the result back before showing the new speed.

## Keyboard-and-mouse mode still sends the controller to the game (2026-12-14, BC-250) — fixed in ffb881d (B2)

In Guide › Gamepad mode → keyboard & mouse, the shell turns stick/buttons into
pointer and key events, but the game keeps reading the controller itself
(SDL/evdev/hidraw in the game's own process). So navigating a menu with the
pointer (Ghostship) also moves Mario underneath. It should be one or the other.

Nothing hides the pad today: no `EVIOCGRAB`, no device hiding, no virtual pad.
Fix options, in order of preference:
1. **Hide the real pad from games; give them a virtual one.** The shell (or a
   small helper) grabs the real evdev node (`EVIOCGRAB`) and forwards to a
   uinput virtual pad; in keyboard-and-mouse mode it stops forwarding. Games
   are started with `SDL_GAMECONTROLLER_IGNORE_DEVICES` / hidraw closed off
   (udev rule making the pad's hidraw node not readable by the game) so SDL's
   HIDAPI path can't bypass the grab. This is how Steam Input does it.
2. **Cheaper, partial:** on entering keyboard-and-mouse mode, `EVIOCGRAB` the
   pad's event node from the shell. Stops evdev readers; does not stop games
   using SDL's HIDAPI driver (most Xbox/PlayStation pads under SDL ≥ 2.0.12),
   so on its own it is not enough.

## In-game quick pointer (Guide + right stick) is not built; Guide-hold is the power menu (2026-12-14, BC-250) — built in 67ceba8 (F1)

Found with the Super Mario 64 port (Ghostship, from RomM): it wants a mouse
for its menu, and the only way to a pointer is switching the whole controller
to keyboard-and-mouse emulation (Guide › Gamepad mode) and back.

A "hold Guide and use the right stick" pointer was expected, but it does not
exist (nothing in the shell, the daemon or the history). Holding Guide does one
thing: after 0.8 s, `Gamepad::guideHeld` → the power menu (as designed and
shown in onboarding: "Hold Guide: sleep, restart, power off").

Design, so the two do not clash (`shell/src/gamepad.cpp`, `onButton` for
kGuide and the axis handler):
- Guide down starts the 0.8 s hold timer as now.
- If the right stick leaves its dead zone while Guide is down (before the
  timer fires): stop the timer, enter a *temporary pointer*: right stick moves
  the pointer (the existing mouse-mode path: `pointerMotion`, relative for
  games), RT / A click left, LT / B click right, for as long as Guide is held.
  On release: leave pointer mode, emit neither guidePressed nor guideHeld.
- Guide held still for 0.8 s: power menu, as now. Tapped: Guide menu, as now.
- Only while a game is in front (passthrough); at Home, keep things as they are.
- A hint in the Guide menu: "Hold Guide + right stick: pointer".

## Smaller findings from the BC-250 run (2026-12-14)

- **Downloads: one big file blocks every small one behind it, and there is
  no reordering.** *Fixed: F11 (be16105, f99b27d, 10bfcaf).* RomM installs run one at a time in queue order: *Skate 3*
  (7 GB, stalled at 0 MB/s by the RomM server's Wi-Fi) held up ~15 ROMs of
  a few KB to 70 MB (Super Mario World, Pokémon Blue, GoldenEye, Crazy
  Taxi). The only way round was Cancel and install again, and a cancel by
  the player deletes the partial download (`romm.py`: `cancelled_by_player`
  → `rmtree`), so 0.33 GB was thrown away. Wanted: (1) **Prioritise** on any download (a game page's
  install, or the Downloads page): it goes next, and a running one pauses
  with what arrived kept; *Move to front* / *Move to back* on a queued one; (2) the queue
  lets a small download (under ~100 MB) start beside a large one, per store;
  (3) *Pause* that keeps what arrived (as an interruption does).

- **`mudosd` ignores SIGTERM for 90 s.** *Fixed: b0298be, 36660ea.* `systemctl --user restart mudosd`
  (16:02:09): "INFO mudosd: stopping", then nothing until "State
  'stop-sigterm' timed out. Killing." at 16:03:39, SIGKILL to `python3` and
  `mudos-discord`. Something in shutdown waits forever (a running job's
  subprocess, the Discord helper, or an unfinished task); restarts and
  console power-offs are 90 s slower. Running installs did resume after.
  Find the waiting task (`py-spy dump` during the stop), bound shutdown
  (stop jobs, terminate helpers, then exit), and set `TimeoutStopSec=15`.

- **Live installer: seeded Wi-Fi does not connect until the Wi-Fi screen.** *Fixed: 1417caa (B6; needs an ISO).*
  With `MUDOS-SEED` Wi-Fi credentials, the live installer stays offline
  until its Wi-Fi step is reached; only then does it join. It should join the
  seeded network as soon as the seed is read (at boot), so the network is up
  for everything before that screen, and that screen just confirms it.
- **RomM: prefer the server's local address.** *Fixed: F7 (51a24d5).* The console reached RomM
  through its public, Cloudflare-proxied address
  (`https://romm.…`), which cut large transfers short (20 MB of 2.8 GB; 109 MB
  of 338 MB) and crawled. Pointed at the LAN address
  (`http://192.168.0.197:8090`) by hand, transfers are direct. Wanted: an
  optional *local address* beside the public one in RomM's sign-in, tried
  first and fallen back from (or found on the network); downloads always use
  whichever answers. (The remaining slowness in UAT was the RomM server's own
  Wi-Fi, busy with another download: not Mudos.)

- **Quick Settings follows the theme only in colour.** *Changed 2026-12-15
  (F4/F16, 4d0d11b).* Liquid uses its glass, Blades uses the Guide's
  brushed metal. The panels share their controller navigation. The same
  materials now back dialogs, notifications, launch and the keyboard. The
  shell booted on the BC-250 and the Blades settings panel took input in a
  game. The TV check in both themes is still due in round 2.

- **The About page needs Steam trailers and the facts line can end in a
  dot.** *Changed 2026-12-15 (F22, 085659c, 3fb75b8).* Steam now gives
  Portal HLS video. Mudos prepares a short local clip when selected, to
  loop without another request. The console fetched Portal's clip and Qt
  looped a Portal 2 clip in a separate test window. On the installed shell,
  the bumpers moved between Get To Work screenshots and its full-screen
  trailer. Still check the other games and long labels from the sofa.
  Switching away from the Library during a theme change also exposed an
  error from a card looking up its download after the shell was gone. The
  lookup now waits for a shell and a game. Library and Home took input
  after the rebuild.

- **To do: Downloads in Quick Settings.** *Done: F5 (8d29cbd).* Downloads is only reachable from
  its own page today; a Quick Settings tile (Guide) showing the running
  download and its progress, opening the Downloads page, would make it one
  press away, in a game too.

- **To do: tests run on a full-screen progress screen, B cancels.** *Built: F2 (31416be), not yet seen on screen.* *Find a
  safe overclock* and *Unlock more graphics power* run inside the BC-250
  Hardware menu today, with progress only in the side panel. Leaving the page
  (B) does cancel the test ("Stress test cancelled by user", workers gone, no
  trial flag: checked), but nothing says so. Wanted: starting a test opens a
  full-screen progress page (stage, a real progress bar, temperatures, power)
  whose only control is **B: Cancel**; on finish it shows the result and
  returns. Share it with guided tuning, which wants the same progress bar
  (see the guided-tuning note).

- **To do: a store/platform badge on game cards** *Done: F6 (bbe1210).* (e.g. "PS5", "Xbox",
  "RomM · SNES"). Cards show only status badges today (Installed, New,
  Playing, Drive unplugged); the source is only visible via Menu › Group by ›
  Source. Keep it small and secondary so the plain-badges look (P2) holds;
  `Format.providerName` already has the names (kyty_ps5 → "PS5 (Native)").

- **KytyPS5: a title that fails to load drops into Kyty's own (mouse-driven)
  window.** *Fixed: B8 (f2dee01).* Tested with a placeholder title (PPSA99999, a fake eboot): launch
  is direct (`--game <dir>`), the fan goes Performance → back to Quiet on exit,
  Guide pause/quit and exit are clean. Kyty showed its "needs game files"
  error and then its standard launcher UI. A real game should start directly
  (to confirm with a real dump). For a failed load, Mudos should say so and
  close Kyty rather than leave a mouse-only window (e.g. watch Kyty's log for
  the load error, or pass a flag that makes it exit instead of showing its UI).

- **Game Pass: cloud-save upload after quitting may not run.** A Xodus game
  (9PK087LNGJC5) launched cleanly (decrypted view, new Proton 11 prefix,
  `xodus-savesync: cloud 1 downloaded 2`, shown, guide pause/resume). Quit
  from the guide sends SIGTERM to `xodus-cli run` itself (`exited with -15`),
  and no upload was logged afterwards. If xodus-cli uploads after the game
  exits, a quit kills that step. To check: play, save, Quit, then look for an
  upload / compare the cloud. Fix would be to stop the game's own processes
  and let xodus-cli finish (as the Steam/Epic paths wait for save uploads).
  *Changed in 7ed5e18 (B9), to check in round 2.* What B9 found on the
  console (Balatro, 9PK087LNGJC5): xodus-cli does **not** upload after the
  game: it exits 143 at once and logs nothing more. Its only
  `xodus-savesync` line is the download at launch. The upload code is in the
  Nexus runtime's `xgameruntime.dll` (`files/lib/wine/x86_64-windows/` in the
  runtime under `compatibilitytools.d`), inside the game's own Wine process:
  `upload_worker`, `cloud_upload`, `NexusRegisterCloudShutdown`,
  `nexus::DrainCloudShutdown`. So saves go up in the background as the game
  submits them, and what is pending is drained only at a clean exit. Quit now
  sends the game a Windows close (`wine taskkill /IM <exe>`, no /F: WM_CLOSE)
  and waits 2 s, then signals the game's processes but not xodus-cli
  (LaunchSpec `close_request`, `quit_keeps`; launcher `_ask_to_close`,
  `_quit_sparing`). Balatro (LÖVE) ignores WM_CLOSE, so for it this changes
  nothing: a save made in the last moments before Quit may still be lost if
  its upload had not finished. To check: save, wait a few seconds, Quit,
  compare the cloud.
- **Quit leaves helpers behind for ~6 s:** *Fixed: P1 (6441359).* the game's main process exits on
  SIGTERM (`exited with -15`), but helpers do not, so the scope's stop times out
  and systemd SIGKILLs them: `winedevice.exe` (Game Pass) and the AppImage
  runtime's `AppRun` (Super Mario 64 / Ghostship port, RomM). Not a hard kill
  of the game (the launcher thaws before it stops), but every Quit takes ~6 s
  longer and ends in "Failed with result 'timeout'". `wineserver -k` for Wine
  games, and signalling the AppImage's child rather than AppRun, would end
  them promptly. Also harmless noise after a Quit: the Guide closing asks to
  thaw the stopping scope ("Failed to thaw … Unit has a pending job").
- **Proton 11 prefix:** *Not a fault: P7.* "Error while copying … amdxcffx64.dll: No such file"
  on prefix creation (AMD FidelityFX frame-generation DLL the runtime expects).
  Only matters for games using AMD's frame generation. Proton copies it with
  `optional=True` (builds without the proprietary contrib folder skip it):
  log noise, not a fault.
- **The shell ignores SIGTERM** *Fixed: B10 (0b76261).* (`kill <pid>` did nothing; only SIGKILL
  restarted it). Restarting the session, and a clean shutdown, both want it
  to quit on SIGTERM.
- **Setup's artwork stage shows "0 of 0"** *Fixed: P2 (4d7d5ea).* while only the free-art pass runs
  (it reports no counts) and while the main pass starts: LibrarySetupPage
  then shows an indeterminate bar, fine, but the text should not read 0 of 0.
- **Artwork for a big library is slow:** *Fixed: P3 (070f3b3).* ~1 game/s, so ~1 hour for 3,466
  games (3,234 RomM). Batching the per-game art lookups would help; "Start to
  play now" covers it meanwhile.
- **Aurelia reconfigured five times in a second** *Fixed: P5 (93dbdbf).* while Steam's catalogue was
  read (`mudosd.steam: Aurelia configured: …` ×5): wants de-duplicating.
- **Steam catalogue "state slow, listed as checking"** *Likely fixed with P5 (93dbdbf).* at the start of the
  build: it then completed (114 games), but the first read is slow.
- **Missing covers:** *Fixed: P4 (02dba8b).* some Steam library art and libretro thumbnail URLs 404
  (logged per attempt by QML Image). They fall back to the placeholder, but
  the misses should be remembered rather than retried every time a card shows.

Memory during the build and afterwards: the shell stayed under 700 MB (382 MB
after the 3,466-game reset), against 12.7 GiB before the first-setup change.

## BC-250: the two spare CPU cores are never unlocked (2026-12-14, BC-250) — built in 502d8c4 (B3; tuning re-run paused)

Guided tuning unlocks graphics cores and raises speeds, but the processor
stays at 6 of its 8 cores (lscpu on the console: 6 cores, 12 threads). The
community toolkit the first BC-250 was set up with offered a CPU core unlock
in two stages, both from MIT-licensed projects, so Mudos can ship them:

1. **Try it (volatile):** `rw-r-r-0644/bc250-core-unlock`
   (`bc250-unlock-cores.py`): one SMU mailbox write that enables the extra
   cores until the next *cold* boot (a warm reboot keeps it; a full power-off
   clears it, which is also the recovery if it is unstable). The toolkit then
   asked for a reboot and an all-core stress test.
2. **Make it permanent:** `Hexxeh/bc250-efi-core-unlock` (built on
   `yoppeh/efi`): `COREUNLOCK.EFI` as a UEFI boot entry ("CoreUnlock") that
   runs before the bootloader on every boot. The entry must stay first in
   BootOrder: `limine-update` and friends can put theirs back in front, so
   the toolkit re-pinned it after bootloader updates.

To do: vendor both (pinned commits, LICENSE kept), add a "Processor cores"
step to guided tuning (and BC-250 Hardware): try → warm reboot → all-core
stress (stress-ng on 16 threads) → make permanent; and keep the boot entry
first after every `limine-update` (a pacman hook, or in mudos-update /
setup-bc250.sh). bc250-trial-check's rollback cannot undo stage 1 by itself
(it survives a warm reboot): the recovery text must say "turn it fully off".
Needs care: a bad CoreUnlock entry is a boot problem, not a settings one.

**Built 2026-12-15, not yet run on the hardware** (see builds/bc250/VENDOR.md).
The player's requirement: no extra Linux boot per start (the console has no
sleep and is powered off when not in use), and a recovery menu with a reset
to stock if a start with the cores fails. So Mudos ships its own EFI program
(the original's unlock message only: no SMU exploit or firmware patches, the
0x77 check kept), first in BootOrder, with a firmware-variable boot counter:
an unconfirmed eight-core start leaves the cores off next time and opens the
recovery screen. The toolkit's stale `CoreUnlock` entry (Boot0001, its file
gone after the reinstall) is removed when the cores are first turned on.
After the unlock, upstream reports amdgpu misreporting the GPU clock (18-60
MHz at idle): the overlay's GPU MHz may be wrong; to check on the console.

## BC-250 guided tuning: the "36 cores" step is 32 (2026-12-14, BC-250) — fixed in 058960a (B4)

`CU_LADDER` in `daemon/mudosd/hardware/bc250.py` gives 36 CUs as
`0x17,0x17,0x17,0x17`. 0x17 has four bits set: four WGPs, 8 CUs per shader
array, 32 in all, the same count as the step before. On the console
bc250-cu-apply reported "32 of 40 CUs active (0x17,...)" for the guide's 36
step. Not unsafe (what passes is what was tested), but the guide tests 32
twice, and if "36" passes and 40 fails the console shows 36 while running 32.

Fix: 36 = two arrays at five WGPs and two at four, `0x1f,0x1f,0x0f,0x0f`
(10+10+8+8). Add a test that every ladder entry's label equals
`count_cus_from_wgp_mask(mask)`, which would have caught it.

Otherwise the core unlock (Mudos's own bc250-cu-apply through umr) worked on
real hardware for the first time here: 24 → 32 applied live, register writes
accepted.

## BC-250 guided tuning: wants a real progress bar; the 24-core step (2026-12-14, BC-250) — built in 31416be (F2, not yet seen on screen); 24-core step kept (F3)

Two requests from the first run of Bc250GuidePage, not bugs:

- **Progress bar.** A running test shows its progress only as "NN%" in the
  detail of the "Stop the test" row. Wanted: a proper bar (ProgressStrip) for
  the step and the whole guide, ideally with time left (4 × 60 s cores +
  3 × 90 s speeds ≈ 8½ minutes).
- **The 24-core step.** The cores step runs 60 s at 24, 32, 36 and 40 CUs. 24
  is stock, so that minute only shows the board is sound before anything is
  unlocked. Probably unneeded: start at 32 (a failure there falls back to 24
  anyway), saving a minute. Keep it only if a stock baseline is wanted to tell
  "this board is unstable" from "this unlock is unstable": if so, say that in
  the step's text, or make it a short (15-20 s) check.

## Onboarding: Lossless Scaling "not in your Steam library" (2026-12-14, BC-250) — fixed in c0c780e

Signed in to Steam in onboarding, the frame generation step says Lossless
Scaling is not in the Steam library, though it is.

Cause: the first-setup change (76479da). Until onboarding is over the library
is *held*: sign-ins are recorded but no store catalogue is read, so the
library database is empty when the step runs (checked on the console: no
games at all). `framegen.py` decides ownership with
`ctx.db.game("steam:993090")` (`rpc_status` and `rpc_install`), which is
always missing during onboarding now.

Fix options, not done yet:
- ask Steam about that one app while held (an ownership check for 993090
  through the Steam provider / Aurelia) instead of the library database;
- or, while the library is held, word the step as "we will check once your
  library is set up" and offer frame generation again after the library build
  (e.g. on LibrarySetupPage's "All set", or a reminder on Home).
The first keeps onboarding as it was; it needs a cheap single-app query.

## Steam client sign-in: window hidden behind the launch screen (2026-12-14, BC-250) — fixed in 9c2d889

The hidden client's sign-in sat on "Starting Steam Linux Runtime…" for good.
The shell never treats the Valve client's own windows as the game's, and Steam
tags them `STEAM_GAME 769` itself, so the sign-in window never got focus and
the launch cover stayed up. ("Starting Steam Linux Runtime" is chosen from the
client's pressure-vessel processes, which live as long as the client does.)
Fixed in the shell (`system:steam-client` uses app id 769 and the client's
windows count as its own); not yet in an image. Worked round on the UAT
console by tagging the windows by hand. The client's own sign-in no longer
reads "Starting Steam Linux Runtime": it says what to do (b4b7311).

## Live installer: restart after installing waits 1 min 30 s (2026-12-14, BC-250) — fixed in 1417caa (B7; needs an ISO)

Restarting from the live installer's "Installation complete" screen stops for
the full systemd default (90 s) on "A stop job is running for Session 3" (and
a second session, 30).

- Session 3 is the installer's own seat0 session on tty1
  (`mudos-live-installer.service` → `mudos-installer-session` → Gamescope →
  `mudos-installer-ui`). Something in it does not exit on SIGTERM: likely
  Gamescope or the installer UI's GLib loop / SDL gamepad thread.
- Session 30 was probably the UAT SSH session (`root@` over the dev-SSH
  image), which had background probes running on the console. It may not
  happen on an ordinary install.

To look at: reproduce without SSH; `systemd-cgls` the session scope before
restarting to see what is left; then give the installer a clean exit on
SIGTERM (stop the gamepad thread, quit the main loop) and/or a short
`TimeoutStopSec` on `mudos-live-installer.service`. The "Restart" action could
also stop the installer service itself before asking for the reboot.

## Burnout 3: Takedown native port failure (B24)

The user reported a failure with the native port on 2026-12-16. The original build
and failure stage are still unknown. The 2026-12-18 audit (`60a492a` on `dev`) found a reproducible
installation problem in Quiver's pinned [Burnout 3 Native v1.5.2](https://github.com/u0rhs/burnout3-native/releases/tag/v1.5.2):
the Linux archive contains several programs and Quiver supplies no preferred
executable. Mudos now selects the documented `b3launcher` and uses its system
file dialog. The port requires the North American PS2 disc (SLUS-21050).
Install and launch errors now contain the project, version, stage and diagnostic
in the player notice and daemon log. A real disc and console retry are still due. The earlier
[Burnout 3 checks](round-2-ux-audit.md#applying-changes-during-play) ran
the PS2 copy in PCSX2.

1. Record the native port's library entry, upstream project and release or
   revision. Record the game input's region and revision if the setup asks
   for a disc.
2. Record the retry time and what failed first during download, setup,
   launch or play. Keep the visible error and the last progress message.
3. On the console as `mudos`, run `journalctl --user -u mudosd --since '<retry time>'`
   with the actual retry time. If the game started a scope, capture its
   journal for the same time range using the corresponding
   `mudos-game-<id>.scope` unit. Keep the first error and the lines around it. Burnout's own `run-*.log` files
   under `$XDG_DATA_HOME/b3port/native/logs/` (normally `~/.local/share/b3port/native/logs/`)
   are also useful if the game launcher remains open after a failed race. See the
   [upstream troubleshooting guide](https://github.com/u0rhs/burnout3-native/blob/v1.5.2/docs/PLAYING.md#9-troubleshooting-and-bug-reports).

## BC-250 guided tuning: state when paused (2026-12-15)

Initially paused at the user's request because the fans ran at full speed
during calls. The user cleared that concern before round 2. The remaining
guide run can change graphics-core masks and overclock settings and needs
the owner to run it.

**The console now:** 8 processor cores (mudos-coreunlock.efi, mode on,
confirmed), 40 graphics cores, processor 3,500 MHz with a -22 undervolt and
80 °C cap, graphics top speed 1,600 MHz (Performance, from before 8 cores:
not yet tested on 8 cores). Fan preset as the player left it.

**Run on the console and working:**
- Spare cores: trial start, 5-minute test on 16 threads (passed twice; 81 °C
  peak with an 80 °C cap), confirmation two minutes into a start.
- Recovery: a start marked unconfirmed, then a full power-off, came up on 6
  cores with the recovery screen; Reset to stock performance put the cores,
  graphics cores, speeds and fan back to stock.
- Guided tuning run by the daemon: Start turns the cores on and restarts,
  the guide carries on by itself after the restart, the test screen shows
  each step and ends on the results.

**Fixed on the way (each seen on the console):** a guide from stock failed
the core test at 91 °C in 4 s (no cap at stock: the test now holds a stock
processor at 80 °C) and the graphics test started hot and called a failed
stock check a pass (it now cools first and says so); the speed test failed
on single readings (now the limit must hold 10 s, or one reading reach
95 °C: the user's decision).

**Left to do:**
1. Re-run guided tuning on 8 cores (no restart now): speeds with the
   sustained-heat rule; Maximum (1,850 MHz) has not passed yet.
2. Watch whether home shows for a moment before the test screen after the
   guide's restart (not seen; the next fresh install with the guide in setup).
3. The GPU clock readout after the unlock (upstream reports 18-60 MHz at idle
   from amdgpu): check the overlay and sysfs.
4. Add these checks to the UAT checklist.


## Managed launcher input, Guide dismissal and Game Pass partner titles (F10, 2026-12-18)

Locally verified on `dev` in 5d468fc, 89f5926 and 155de2e. Console testing
reported that a publisher launcher lost its controller pointer and could
become hidden when the Guide closed. The initial starting state formerly
reported ordinary gamepad input even though the same session later requested
pointer mode. The shell also returned Qt focus to Home when the Guide closed,
and a temporary loss of the launcher window could trigger the closing cover.

Managed setup now publishes the session's KB/M Controls profile from the
first starting state. In the existing input implementation, enabling session
passthrough while mouse mode is active grabs the pads and emits synthetic
mouse/keyboard events. The Guide routes the controller to its overlay while
frozen and restores the session input on dismissal. Gamescope reasserts the
session's base layer after thaw and uses the focused publisher window's
bounds for the pointer. Installed games retain their own Controls profiles.

Recognized Xbox / Game Pass PC listings that require EA app, Ubisoft Connect
or Battle.net now offer setup through Accounts and installation in the
publisher window. Closing the launcher refreshes its catalogue. A unique
publisher/title match (including known install-title aliases) links the
Game Pass listing to the installed publisher entry, preserving its game ID,
Controls and play history. Titles with ambiguous matches remain available
until discovery identifies an unambiguous install. Publisher anti-cheat
restrictions still apply. Existing Xodus PC packages retain their own install
and launch flow.

All 528 daemon tests, Python checks and the shell build passed locally.
Real publisher account sign-in, the Guide foreground on gamescope and live
Game Pass entitlement/install checks are in the [round 2 launcher UAT](uat-round-2-new-scope.md#managed-game-launchers).


## Publisher single sign-on cannot open a browser (F10, 2026-12-18)

Fixed locally in `abd1672`. Battle.net's Xbox and Steam sign-in buttons try
opening a browser for account approval. The managed publisher prefixes had
never received the Wine browser registration already used by Epic and GOG,
and the console had no native HTTP/HTTPS default browser.

The console service now registers its browser command for both HTTP and HTTPS
and publishes it to launched applications. Managed launcher setup and game
launches prepare their existing shared prefixes, repairing the registration
if a Wine update resets it. Both the native opener and Wine feed the same URL
spool. The shell uses the onboarding `WebSignIn` component over the running
launcher, or as a page at Home when no game is running. The launcher thaws
before web approval so it can answer a loopback callback, and dismissal
restores its previous Controls. The URL files are private, consumed once, and
requests carrying a closed game session ID are discarded.

Verified locally with native XDG/GIO default-handler and browser-launch
fixtures, exact URL preservation, registry repair, Python checks, the full
535-test daemon suite and the shell build. Actual Xbox and Steam approval
with a publisher account needs the [round 2 console check](uat-round-2-new-scope.md#managed-game-launchers).


## Dev console reports dev.9 is current after dev.10 is published (2026-12-18)

Fixed locally in `df4945d`. GitHub resolved `v2026.12.18-dev.10` to
`94b3772`, two commits ahead of `dev.9` (`8aa1ab9`), and the release was
published as a prerelease. The release-list endpoint nevertheless put
dev.9 first and dev.10 below dev.2. The old updater selected the first
matching entry and returned no update when its commit matched the console.

The updater now chooses the newest eligible release by publication time,
using numeric tag components for equal timestamps, and requests up to 100
releases. Main/Dev channel filtering and the commit ancestry check still
apply. The existing console needs a tag above dev.9 in its old ordering:
`v2026.12.18-dev.95` carries this updater fix and the dev.10 browser changes.
Install it through System › Updates and check again after restarting.

All 538 daemon tests passed locally, including the release-order regression.


## Battle.net returns to the login screen after browser approval (F10, 2026-12-19)

Follow-up to `abd1672`, fixed locally in `b2eed35`. On dev.95 the player used
Steam SSO, saw the browser's success message, and was returned automatically
to a still-logged-out Battle.net window. The console had been closing game
web pages as soon as it found completion wording in their text. Battle.net
can still be performing a separate browser-to-launcher loopback callback at
that point ([reported callback failure](https://us.forums.blizzard.com/en/blizzard/t/battlenet-desktop-login-fails-with-safari-on-macos-tahoe-26/58760)).

The publisher web view now observes the response to Battle.net account pages'
own POST requests to the local login-callback endpoint, including an HTTP
fallback after a failed HTTPS attempt. Completion wording on its own leaves
the browser open. Once a successful callback response and completion wording
are both seen, the console returns to the launcher. The status is shown in
the page title and logged without the callback URL, body or credentials.
Other web pages retain their existing completion behaviour.

The regression fixtures exercise an XHR failure and fallback, and a real Qt
WebEngine loopback request whose response arrives after the completion page.
All 540 daemon tests, Python checks and the shell build passed locally. Repeat
Steam SSO and Xbox SSO on console, and check whether the launcher receives
approval and signs in; see [round 2](uat-round-2-new-scope.md#managed-game-launchers).

## Launcher sign-ins across machines, and Ubisoft Connect re-sign-in (2026-12-21)

Phase 0 of USB account seeding, BC-250 to a desktop with the same Proton:

- **Battle.net** moves with `HKCU\Software\Blizzard Entertainment\Battle.net\UnifiedAuth`
  and `Battle.net.config` alone, even with a different MachineGuid. Seeded.
- **Xbox (Xodus)** needs all four keyring items (`user-accounts-v2`,
  `nexus-subscription-v2`, `device-tokens`, `dev_license`); user tokens alone fail
  with `ticket-interaction-required 8004883E`. Both machines stay signed in.
- **Ubisoft Connect** moves with `ConnectSecureStorage.dat`, `user.vdat` and
  `store/*.bin` as one set (+ `settings.yaml`) and the prefix's MachineGuid.
  Since Connect 175 `user.vdat` is encrypted with the `store/` key it names;
  seeds left `store/` out until 2026-12-23. Its remember-me token is single
  use: the first machine to start Connect consumes it, and the other then shows
  the login. A seeded Connect runtime works only if the desktop never starts
  Connect after collecting it. The Mudos Desktop flow collects right after
  sign-in, so this holds; re-collecting later does not.

Whether Connect is signed in (B36, 2026-12-23): `ConnectSecureStorage.dat` holds
a `RememberMeTicket` entry (names in plain text) only while the login works; one
Ubisoft refused keeps `SessionInfo`, `user.vdat` and `store/`. Checked on the
Steam Deck after a sign-in, two launches and a restart; Connect saves a new
ticket at every start, so read it before Connect starts. Still not seen: a
copied ticket that another machine used first looks good until Connect opens
its login. “Remember me” left unticked has not been tried; without a ticket,
Accounts shows signed out.

Resolved since (see the next section):

- A stale `ConnectSecureStorage.dat` no longer ends `library.clientSignIn` in
  2 s: it is set aside for the sign-in (7118d7f).
- The on-screen keyboard types into Connect's login form: the daemon clicks
  its email field first, and the keyboard's Tab clicks the password field
  (7118d7f, d4594f4).
- The USB creator has a Fluxer row (b5fb54d).

## Steam's client signed in from the console, and Connect's keyboard (2026-12-21)

Findings on the BC-250, dev.8 to dev.10:

- **Valve's client keeps its login in four files.** `config/loginusers.vdf`
  (the account, `AllowAutoLogin`, `MostRecent`), `local.vdf` ›
  MachineUserConfigStore › Software › Valve › Steam › ConnectCache (the
  refresh token), `config/config.vdf` › InstallConfigStore › Software › Valve
  › Steam › Accounts › <name> › SteamID, and `~/.steam/registry.vdf`
  (`AutoLoginUser`, `RememberPassword`). The ConnectCache key is
  `format(crc32(name.lower()), "x") + "1"`; the value is hex of Valve's
  symmetric format with key `sha256(account name)`: a random 16-byte IV under
  AES-256-ECB, then the JWT in AES-256-CBC with that IV and PKCS#7. Checked
  against the client's own file, and the client decrypts what
  `steam_qr.encrypt_token` writes.
- **Without the SteamID in config.vdf the token is refused.** A fresh client
  read the token ("Using JWT …, steamid [U:1:…]") but logged on as [U:1:0],
  and Steam answered `'Invalid Password'`; the client then cleared
  ConnectCache and set `AllowAutoLogin "0"`. The same token logged on from an
  install with the Accounts entry, and from the fresh install once it was
  written (9e95058).
- **Code 2 is a `BeginAuthSessionViaQR` session** (platform SteamClient,
  website_id "Client", device "Mudos Console"); the client logged its token
  as `persistence: 1`. The client's own token carries `aud`
  client/web/renew/derive and `per` 1. Started with `-silent` and no
  window, a fresh client downloaded about 3.3 GB before trying to log on.
- **The console's clock runs about 48 s fast (NTP off).** It did not stop
  Steam's sign-in; noted because the client logs `issued` times by it.
  Since 3c5b60f2 installs and updates turn time sync on.
- **Ubisoft Connect (CEF under Wine) takes keys only after a click.** Its
  window is ICCCM globally active (`input False`, `WM_TAKE_FOCUS`); X focus
  and the focus ring on the email field are not enough. After a click,
  XTest keys type. A Tab then moves the focus ring to the password field,
  but that field takes no keys, from xdotool or the keyboard, until it is
  clicked; Shift+Tab back to the email field works. The X screen is
  1280x720 while the capture is 1080p: convert before clicking by hand.
- **End to end (dev.10):** with the client's directory wiped, setup's Code
  2 of 2 was approved at 18:42:56 and the client, started out of sight,
  downloaded and logged on with the console's token (`'OK'`) at 18:45:23;
  no window showed.
