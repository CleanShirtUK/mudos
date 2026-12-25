# Additions to the round 2 checklist (2026-12-15)

Use these with *Mudos end-to-end UAT, round 2*. They cover changes made
after round 1. The [follow-up list](uat-round-2-new-scope.md) includes the
new platform formats and recovery test order.

## Home, Guide and System

- [ ] In setup or System › Console › Language and region, choose a regional format
  and verify the date, clock, decimal separator and temperature unit in
  Blades and Liquid. Restart the shell, check the choice stayed saved,
  then return to the system default.
- [ ] With Liquid and again with Blades, open Quick Settings, Friends and
  Achievements in a game. Check that the panel uses the Guide's material and
  that the rows, focus and button hints read clearly from the sofa.
- [ ] In Blades, check that LB returns to the Guide and RB opens the Power blade.
  Scroll to the last Guide action and check that the footer sits below the list.
- [ ] In both themes, check a confirmation, a notice, an options sheet, a streaming
  PIN, the keyboard, Downloads, the no-controller screen and the launch and
  closing covers. Check legibility over a bright game and a dark one.
- [ ] Compare home and in-game toasts, including an achievement unlock, a
  friend's notification and a completed install. Check the badge, avatar and
  game art when available. A missing image should leave a readable text toast.
- [ ] In Blades, check Quick settings, Controls, Friends and Achievements
  use the Guide's metal face and footer. In Recently played, check the
  selected title appears in the list and the preview shows artwork and
  play history. Scroll Library and Browse in each theme and confirm the
  focused card stays entirely above the hints.

## Game details

- [ ] Open About this game for a Steam game with a trailer, such as Portal 2.
  Go through the screenshots to the trailer, check that it loops silently,
  toggle full screen and return to the screenshots with the bumpers. Leave
  the page and check playback stops. Go back to About and repeat.
- [ ] Check the same page on a game with screenshots only. Check a slow or
  unavailable trailer falls back to screenshots with an explanatory toast.
- [ ] Check long titles and descriptions in the library, store, Downloads,
  Friends and Achievements. Check the facts on a long game page wrap
  without leaving a centred dot at the end of a line.

### Mods (F9)

- [ ] Open Mods from an emulated or managed PC game in both frontends. Check the Mod store appears
  first, search returns results for that game, and Manage installed mods
  opens the profile and local import options.
- [ ] On an installed cartridge game, choose a game-matched patch from
  GameBanana and check it changes the next launch. Try a BPS or UPS patch
  for a different ROM revision, then disable it and launch the original.
- [ ] Launch with a game-matched texture pack on Dolphin, PCSX2, PPSSPP and
  Mupen64Plus-Next. Check that disabling it restores the original textures
  on the next launch. In Eden and Azahar, try a ZIP containing one title ID
  and its `romfs` or `exefs` files. In Cemu, enable a ZIP with a compatible
  `rules.txt`, then disable it and verify the original graphics return.
- [ ] On Nintendo 64, import a matching Rice PNG ZIP and an `.hts` cache.
  Launch with each format, then enable both and reorder them. The last enabled
  pack selects the format for launch. Disable both and check the original
  graphics return.
- [ ] Install the published Dev update through [System › Console › Updates](dev-notes.md#publishing-a-dev-console-update).
  After the restart, sign in to Steam and open **Mods** from an installed Steam
  game that has a Workshop. Check that results show **Steam Workshop**, then
  search for an item by name. Install it, check it appears in the game, then
  remove it from the profile and confirm it is unsubscribed.
- [ ] In Mudos Desktop, choose Steam Workshop from an installed Steam game's
  details. Check that the game's Workshop opens in Steam and that subscribing,
  playing and unsubscribing work in the Steam client.
- [ ] For an installed Epic or GOG game, import a game-relative ZIP from
  `Inbox/Mods` on console and from the file picker in Mudos Desktop. Enable
  it, launch, then disable it and relaunch. Check the original files and
  any progress made during play are available after disabling the mod.
- [ ] Import two ZIPs that replace the same file. Enable both and change
  their order. Check that the mod lower in the list takes priority on the
  next launch and that the order survives a daemon restart.
- [ ] In the Windows build of Inscryption on console, browse Thunderstore
  and install a mod with a dependency. Keep the catalogue open until the
  install completes. Check that the search results show Installed, that the
  dependency appears in the profile, and that the mod loads on launch.

## Controllers and emulators

- [ ] In Portal, Half-Life 2 and Amnesia: The Dark Descent, check Guide ›
  Controls shows the game's preset and the selected mode's pad diagram.
  Edit a binding, relaunch, and check it stayed with the game. Repeat with
  native Gamepad selected and look at the diagram in both themes.
- [ ] With Xbox and Nintendo-labelled pads, compare both controller button
  settings in Super Mario World, a GameCube game, a Wii game and an
  installed Switch game. Restart each game after switching modes. Check
  two players with one pad of each kind. Confirm Cross, Circle, Square and
  Triangle stay in their positions in PlayStation games.
- [ ] In Liquid and Blades, open Burnout 3 and change aspect ratio and
  internal resolution in Guide › Game settings. Check that 2× shows
  1280×896 as the example target. The native size can vary with the video
  mode. Resume and compare the running picture. Open the Guide again,
  change both back, and verify progress was retained and the saved and
  in-use values agree.
- [ ] Change blending accuracy in Burnout 3 or resolution in a game
  that requires a restart. Resume and check the old value remains in
  use. Open Restart game, confirm Cancel is selected, then confirm a
  restart after saving. Check the game relaunches and uses the saved choice.
  Check a second game still uses its own choice or the system default.
  Change a system default and check resetting the game uses it.
- [ ] In Apotris and one other RetroArch game, turn on Integer scaling
  and Smooth scaling in the Guide. Resume and check the image. Switch
  them back and check that the same game session continues.
- [ ] Change internal resolution during play in Crazy Taxi, a PSP game,
  a GameCube game, a Wii game and Crash Bandicoot 2. In Crazy Taxi also
  change Widescreen. Check that starting a game through a native port
  shows the controls for that launch.
- [ ] Retry the [Burnout 3 native port (B24)](known-issues.md#burnout-3-takedown-native-port-failure-b24).
  Record the build, failure stage and first error.
- [ ] In Yars' Revenge, switch between Off, Composite and S-Video,
  resuming after each choice. Check the picture and that each saved
  choice survives a relaunch.
- [ ] Compare the timing shown in Game settings on RPCS3 and Eden, and
  in a PC game's Launch options. Check the saved choices after restart.
- [ ] Try Kyty's output resolution and start one owned dump for each new
  emulator in the follow-up list. Check install, input, save, Guide and Quit.
- [ ] Try side-by-side screens in Mario Kart DS and the geometry option
  in Crash Bandicoot 2. Resume in the same session, then compare the choice
  picker and timing in both themes.

## Home Saves

- [ ] Verify SSH Home Saves still works, including a seeded install. With
  disposable Google Drive and Dropbox accounts, check QR approval, denied
  consent, expiry, B to cancel and retry.
- [ ] Sync an Epic or GOG game that has no store cloud. Check restoration on
  a second console, conflict handling, local backups and token refresh.
  Check a failed connection leaves the current destination in place.
- [ ] Change a per-game emulator profile on one console, quit, then play it
  on a second console with the same Home Saves destination. Repeat after
  resetting the game profile. Change it independently on both consoles and
  check the conflict notice and both copies.

## Deck

- [ ] Run the Deck stress harness on a test game. Check the game must be
  foregrounded and a game frame must be captured for a pass. Check the
  failure cases in the harness tests and confirm the Deck has access to its
  system journal and DRM scanout. Leave PipeWire screencast capture disabled
  during these runs.

## Recovery and BC-250

- [ ] On a disposable UEFI VM with a fresh image, open Factory restore.
  Confirm the firmware starts the on-disk installer. Cancel, restart and
  check that test player data stays. Repeat disconnected and complete the
  reinstall. Check that setup starts and the recovery partition remains.
- [ ] Import complete versions, start an older one and confirm it reaches
  the installer. Try a corrupt bundle and check that the three previously
  verified versions remain available.
- [ ] Once the release key and signed packages are in place, verify a fresh
  BC-250 image and an upgrade, including required signature checks.
- [ ] Re-run BC-250 guided tuning on eight CPU cores with the
  sustained-heat check. On the fresh image, watch for Home appearing before
  the resumed progress screen. Check the idle GPU clock against the overlay.
