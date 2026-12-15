# Additions to the round 2 checklist (2026-12-15)

Use these with *Mudos end-to-end UAT, round 2*. They cover changes made
after round 1.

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

- [ ] With Xbox and Nintendo-labelled pads, compare both controller button
  settings in Super Mario World, a GameCube game, a Wii game and an
  installed Switch game. Restart each game after switching modes. Check
  two players with one pad of each kind. Confirm Cross, Circle, Square and
  Triangle stay in their positions in PlayStation games.
- [ ] In Liquid and Blades, change a game's resolution in Guide › Game settings.
  Restart and check the new resolution. Start a second game on the same
  system and check it still uses its own choice or the system default.
  Change a system default and check that resetting the game uses it.
- [ ] Try Game settings in PCSX2, RPCS3, Eden, PPSSPP and Dolphin. Check
  the emulator applies each offered choice after restart. Flycast's
  resolution change and reset were driven on the BC-250 with a virtual pad.

## Home Saves

- [ ] Verify SSH Home Saves still works, including a seeded install. With a
  test account, try a cloud service selected for v1. Check QR approval or
  WebDAV app-password entry, denied consent, expiry, B to cancel and retry.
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
