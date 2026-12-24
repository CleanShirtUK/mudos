# UI sounds

The console's own sounds: what each one is for, and how they are made. Each is
linked to a motion beat or event in `docs/liquid-motion-plan.md` (4.10).

## What exists

Every id below has a sound (made 2026-12-24). The base theme (`aqua-glass`) has
the full set, glass and water, which every theme uses. Blades has its own
brushed metal for the ones heard most: `move`, `move-shelf`, `edge`, `confirm`,
`back`, `denied`, `space-left`/`space-right`, `page-open`/`page-close`,
`dialog-open`/`dialog-close`, `guide-open`/`guide-close`, `toast`, `launch`.
Its other sounds are the base's. About 3 MB in all, built into the shell.

They are first versions, computed by a script, to be replaced one at a time.

### Make them again, or change one

```sh
tools/make_ui_sounds.py                 # all of them (about ten seconds, Python only)
tools/make_ui_sounds.py confirm back    # only these, in every theme that has them
tools/make_ui_sounds.py --list          # length, level and peak of each
```

Each sound is a short recipe in that script. The same recipe always gives the
same file, so a change to one shows as a change to that file only.

### Put your own sound in

1. Save it as `shell/themes/<theme>/sounds/<id>.wav`, in the format below. For
   the default of every theme, that is `aqua-glass`. For an id with variants,
   replace `-1`, `-2` and `-3`, or delete them and give one `<id>.wav`.
   Replace or delete its `-short` file too.
2. Add `"<theme>/<id>"` to `REPLACED` in `tools/make_ui_sounds.py`, so that the
   script never writes over it.
3. Check it: `cd daemon && python3 -m unittest tests.test_ui_sounds`. It says
   what is wrong: format, too long, too loud, a late start, a click at the end.
4. Build the shell (the files are part of it). A new file needs CMake run
   again; `./tools/dev.sh build-shell reconfigure` does both.

A theme in the player's own themes folder can carry `sounds/` as well, with no
build. A theme's files for an id replace all of the base's for that id: they
are never mixed.

## Delivery

- **Format:** WAV, 48 kHz, 16-bit. Mono unless the note says stereo.
- **Where:** `shell/themes/<theme>/sounds/<id>.wav`. The base theme
  (`aqua-glass`) holds the defaults; another theme ships only the files it
  replaces.
- **Start:** the transient at sample 0 with no silence before it. Anything
  that plays on a button press must sound immediate.
- **Level:** peak ≤ −6 dBFS. Navigation sounds sit well below confirm and
  back. The script's levels are K-weighted (BS.1770) over the loudest 100 ms:
  `move` -33, `confirm` -25, `toast` -26, the Guide -30, `launch` -21, `boot`
  -19. Mix everything against a game's menu music at a normal TV volume.
- **Variants:** where it says `×3`, supply `<id>-1.wav`, `-2`, `-3`. The
  console picks one at random so repeated presses do not sound mechanical.
- **Long/short:** ids marked *(+short)* also need `<id>-short.wav`, used with
  reduced motion or when the event repeats quickly.
- **Character:** Liquid's sounds are glass and water: soft clicks, droplets,
  resonant glass and gentle swells. Nothing harsh or metallic. The boot sound is
  the identity sound; the others share its key and timbre.

**Hooked in the code (checked 2026-12-24):** these have a file but nothing
plays them yet: `boot-wait`, `edge`, `wrap`, `back` (closing plays page-close,
dialog-close or sheet-close instead), `toggle-on`/`toggle-off`, `slider`,
`move-shelf`, `screenshot`, `update-ready`, `wake`, `pin-digit`, `pin-wrong`,
`paired`. `move` plays only on Liquid's Home row, and `space-left`/`space-right`
only in Liquid. Note `confirm` plays on A in any menu, before the page-open or
sheet-open of what it opens: keep it short and quiet enough to sit under those.

**Held buttons:** a held direction repeats every 70 ms. `Sounds.qml` leaves out
a repeat that comes too soon (`gaps`), so about seven a second are heard, and
never the same variant twice running.

Priority: **P1** for the first set (needed for the console to feel finished),
**P2** for the next set, **P3** for nice to have.

## Identity

- [x] **`boot`** — P1, stereo, ~1.6 s *(+short)*. The Mudos signature: plays
  with the boot finale (logo liquefies → ribbons → capsule → cards land). Its
  peaks line up with the capsule forming (~0.6 s) and the cards landing
  (~1.2 s). Also suitable for the website and trailers.
- [x] **`boot-wait`** — P3, a loop of up to 4 s that loops without a click. A
  very quiet bed under the logo while stores settle. Optional: the wait can
  also be silent.

## Navigation

- [x] **`move`** ×3 — P1, ≤ 60 ms. Selection moves one step (card, row, chip).
  The most frequent sound: it must be very quiet and short enough to play while
  a direction is held.
- [x] **`move-shelf`** ×3 — P2, ≤ 80 ms. Moving up or down between shelves or
  rows; slightly lower than `move`.
- [x] **`edge`** — P1, ≤ 100 ms. Pressing towards the end of a list when there
  is nothing further. A soft, dull bump.
- [x] **`wrap`** — P3, ≤ 150 ms. The selection jumps from the end of a list
  back to the start.
- [x] **`space`** — P1, ~250 ms, stereo, panned in the direction of travel
  (supply `space-left` and `space-right`). LB/RB to another space: a glassy
  sweep.
- [x] **`regroup`** — P2, ~500 ms *(+short)*. Group by, source, filter or sort
  changes and the shelves change over. A shimmer that follows the diagonal
  front.
- [x] **`chip`** — P2, ≤ 80 ms. A filter chip is chosen (pressed in), just
  before `regroup`.
- [x] **`letter-jump`** — P3, ≤ 80 ms. Jump to a letter in a long list.

## Actions

- [x] **`confirm`** — P1, ≤ 120 ms. A on anything that does something.
- [x] **`back`** — P1, ≤ 120 ms. B: going back or closing.
- [x] **`denied`** — P1, ≤ 150 ms. A on something disabled or unavailable.
- [x] **`toggle-on`** / **`toggle-off`** — P2, ≤ 100 ms each. Switches in
  settings and Quick Settings.
- [x] **`slider`** ×3 — P2, ≤ 40 ms. One step of a slider (brightness, TDP,
  sound level). The pitch can rise with the value (we can pitch-shift a single
  file if needed).
- [x] **`favourite`** — P3, ≤ 200 ms. Adding a game to favourites.

## Pages and panels

- [x] **`page-open`** — P1, ~300 ms. The card grows into the game page, or a
  settings page opens. Lines up with the flight.
- [x] **`page-close`** — P1, ~250 ms. The reverse: the page shrinks back into
  its card.
- [x] **`dialog-open`** / **`dialog-close`** — P1, ~250 ms each. Glass pours
  out of a drop and drains back into it. Used for dialogs and the power menu.
- [x] **`sheet-open`** / **`sheet-close`** — P2, ~250 ms each, stereo (from
  the right). Side sheets (options, install choice).
- [x] **`quick-open`** / **`quick-close`** — P2, ~200 ms each. Quick Settings.
- [x] **`guide-open`** / **`guide-close`** — P1, ~200 ms each. The in-game
  Guide. Plays **over the game**, so it must be quieter and short.

## Games

- [x] **`launch`** — P1, ~1.2 s *(+short)*. Play: the card fills the screen
  and the ribbons gather in the centre. It ends in a soft resolve that hands
  over to the game's own audio (no hard stop).
- [x] **`launch-stage`** — P3, ≤ 150 ms. Each launch stage moves on (save
  sync → prefix → shaders). Very soft.
- [x] **`return`** — P2, ~600 ms. Quitting a game, back to the console; the
  opposite of `launch`.
- [x] **`install-start`** — P2, ≤ 200 ms. Install or download added.
- [x] **`install-done`** — P1, ~500 ms. Install finished (with the ripple from
  the card). Can play while you are on another screen.
- [x] **`install-failed`** — P2, ~400 ms. Install or update failed.
- [x] **`update-ready`** — P3, ~400 ms. A system update is ready to install.

## Notifications

- [x] **`toast`** — P1, ~250 ms. A general notification arrives.
- [x] **`toast-friend`** — P2, ~300 ms. A friend comes online or sends a
  message.
- [x] **`achievement`** — P1, ~800 ms. An achievement unlocks
  (RetroAchievements, Steam). Usually plays over a game; this is the
  celebratory one.
- [x] **`achievement-rare`** — P3, ~1.2 s. A rare or mastery unlock (a
  set completed).
- [x] **`error`** — P2, ~300 ms. Something went wrong (a failed sign-in or
  connection).
- [x] **`screenshot`** — P2, ≤ 200 ms. A screenshot was taken (over a game).

## Controllers and power

- [x] **`controller-on`** — P1, ~300 ms. A controller connects.
- [x] **`controller-off`** — P1, ~300 ms. A controller disconnects (descending
  version of `controller-on`).
- [x] **`controller-low`** — P3, ~400 ms. A controller's battery is low.
- [x] **`sleep`** — P2, ~600 ms. The console is going to sleep; it must finish
  before the audio device suspends.
- [x] **`wake`** — P2, ~500 ms. The console wakes (a shorter cousin of
  `boot`).
- [x] **`power-off`** — P3, ~700 ms. Shut down or restart is chosen.

## Typing and codes

- [x] **`key`** ×3 — P2, ≤ 40 ms. On-screen keyboard key.
- [x] **`key-delete`** — P2, ≤ 60 ms.
- [x] **`key-submit`** — P3, ≤ 120 ms. Enter or Done on the keyboard.
- [x] **`pin-digit`** — P3, ≤ 50 ms. A digit entered in a PIN or pairing
  code.
- [x] **`pin-wrong`** — P2, ~250 ms. A wrong PIN or code.
- [x] **`paired`** — P2, ~500 ms. Pairing done (phone, companion, Steam Link).

## Counts

| Priority | Sounds |
|---|---|
| P1 | 19 (incl. both halves of each open/close pair) |
| P2 | 22 |
| P3 | 11 |

Variants (`×3`), `-short` versions and the left/right `space` pair are extra
files on top of these counts.

## Not planned

- No looping sound while loading (except `boot-wait`, optional).
- No sounds for hovering or touch scrolling; touch uses the same `move`
  only for actual selection changes.
- No volume OSD sound; the system plays its own.
