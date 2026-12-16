# Additions to the round 2 checklist (2026-12-15)

Use these with *Mudos end-to-end UAT, round 2*. They cover changes made
after round 1. The [follow-up list](uat-round-2-new-scope.md) includes the
new platform formats and recovery test order.

## Home, Guide and System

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
  change both back, and verify
  progress was retained and the saved and in-use values agree.
- [ ] Change blending accuracy in Burnout 3 or resolution in a game
  that requires a restart. Resume and check the old value remains in
  use. Open Restart game, confirm Cancel is selected, then confirm a
  restart after saving. Check the game relaunches and uses the saved choice.
  Check a second game still uses its own choice or the system default.
  Change a system default and check resetting the game uses it.
- [ ] Compare the timing shown in Game settings on RPCS3, Eden, Flycast,
  PPSSPP and Dolphin, and in a PC game's Launch options. Check the saved
  choices are picked up after restart.
- [ ] Try Kyty's output resolution and start one owned dump for each new
  emulator in the follow-up list. Check install, input, save, Guide and Quit.
- [ ] Try side-by-side screens in Mario Kart DS and the geometry option
  in Crash Bandicoot 2. Compare the choice picker and the text explaining
  each option in both themes.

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
