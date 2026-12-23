# UI sounds: design checklist

What to design for the console's own screens. Each sound is linked to a motion
beat or event in `docs/liquid-motion-plan.md` (4.10). Until its file exists,
the console plays nothing for it, so these can be added one at a time.

## Delivery

- **Format:** WAV, 48 kHz, 16-bit. Mono unless the note says stereo.
- **Where:** `shell/themes/<theme>/sounds/<id>.wav`. The base theme
  (`aqua-glass`) holds the defaults; another theme ships only the files it
  replaces.
- **Start:** the transient at sample 0 with no silence before it. Anything
  that plays on a button press must sound immediate.
- **Level:** peak ≤ −6 dBFS. Navigation sounds sit well below confirm and
  back. Mix everything against a game's menu music at a normal TV volume.
- **Variants:** where it says `×3`, supply `<id>-1.wav`, `-2`, `-3`. The
  console picks one at random so repeated presses do not sound mechanical.
- **Long/short:** ids marked *(+short)* also need `<id>-short.wav`, used with
  reduced motion or when the event repeats quickly.
- **Character:** Liquid's sounds are glass and water: soft clicks, droplets,
  resonant glass and gentle swells. Nothing harsh or metallic. The boot sound is
  the identity sound; the others share its key and timbre.

**Hooked in the code (2026-12-23):** every id below plays from its event
except these, which have no single place to hook yet: `boot-wait`, `edge`,
`wrap`, `back` (closing plays page-close, dialog-close or sheet-close
instead), `toggle-on`/`toggle-off`, `screenshot`, `update-ready`, `wake`,
`pin-digit`, `pin-wrong`, `paired`. Note `confirm` plays on A in any menu,
before the page-open or sheet-open of what it opens: keep it short and
quiet enough to sit under those.

Priority: **P1** for the first set (needed for the console to feel finished),
**P2** for the next set, **P3** for nice to have.

## Identity

- [ ] **`boot`** — P1, stereo, ~1.6 s *(+short)*. The Mudos signature: plays
  with the boot finale (logo liquefies → ribbons → capsule → cards land). Its
  peaks line up with the capsule forming (~0.6 s) and the cards landing
  (~1.2 s). Also suitable for the website and trailers.
- [ ] **`boot-wait`** — P3, a loop of up to 4 s that loops without a click. A
  very quiet bed under the logo while stores settle. Optional: the wait can
  also be silent.

## Navigation

- [ ] **`move`** ×3 — P1, ≤ 60 ms. Selection moves one step (card, row, chip).
  The most frequent sound: it must be very quiet and short enough to play while
  a direction is held.
- [ ] **`move-shelf`** ×3 — P2, ≤ 80 ms. Moving up or down between shelves or
  rows; slightly lower than `move`.
- [ ] **`edge`** — P1, ≤ 100 ms. Pressing towards the end of a list when there
  is nothing further. A soft, dull bump.
- [ ] **`wrap`** — P3, ≤ 150 ms. The selection jumps from the end of a list
  back to the start.
- [ ] **`space`** — P1, ~250 ms, stereo, panned in the direction of travel
  (supply `space-left` and `space-right`). LB/RB to another space: a glassy
  sweep.
- [ ] **`regroup`** — P2, ~500 ms *(+short)*. Group by, source, filter or sort
  changes and the shelves change over. A shimmer that follows the diagonal
  front.
- [ ] **`chip`** — P2, ≤ 80 ms. A filter chip is chosen (pressed in), just
  before `regroup`.
- [ ] **`letter-jump`** — P3, ≤ 80 ms. Jump to a letter in a long list.

## Actions

- [ ] **`confirm`** — P1, ≤ 120 ms. A on anything that does something.
- [ ] **`back`** — P1, ≤ 120 ms. B: going back or closing.
- [ ] **`denied`** — P1, ≤ 150 ms. A on something disabled or unavailable.
- [ ] **`toggle-on`** / **`toggle-off`** — P2, ≤ 100 ms each. Switches in
  settings and Quick Settings.
- [ ] **`slider`** ×3 — P2, ≤ 40 ms. One step of a slider (brightness, TDP,
  sound level). The pitch can rise with the value (we can pitch-shift a single
  file if needed).
- [ ] **`favourite`** — P3, ≤ 200 ms. Adding a game to favourites.

## Pages and panels

- [ ] **`page-open`** — P1, ~300 ms. The card grows into the game page, or a
  settings page opens. Lines up with the flight.
- [ ] **`page-close`** — P1, ~250 ms. The reverse: the page shrinks back into
  its card.
- [ ] **`dialog-open`** / **`dialog-close`** — P1, ~250 ms each. Glass pours
  out of a drop and drains back into it. Used for dialogs and the power menu.
- [ ] **`sheet-open`** / **`sheet-close`** — P2, ~250 ms each, stereo (from
  the right). Side sheets (options, install choice).
- [ ] **`quick-open`** / **`quick-close`** — P2, ~200 ms each. Quick Settings.
- [ ] **`guide-open`** / **`guide-close`** — P1, ~200 ms each. The in-game
  Guide. Plays **over the game**, so it must be quieter and short.

## Games

- [ ] **`launch`** — P1, ~1.2 s *(+short)*. Play: the card fills the screen
  and the ribbons gather in the centre. It ends in a soft resolve that hands
  over to the game's own audio (no hard stop).
- [ ] **`launch-stage`** — P3, ≤ 150 ms. Each launch stage moves on (save
  sync → prefix → shaders). Very soft.
- [ ] **`return`** — P2, ~600 ms. Quitting a game, back to the console; the
  opposite of `launch`.
- [ ] **`install-start`** — P2, ≤ 200 ms. Install or download added.
- [ ] **`install-done`** — P1, ~500 ms. Install finished (with the ripple from
  the card). Can play while you are on another screen.
- [ ] **`install-failed`** — P2, ~400 ms. Install or update failed.
- [ ] **`update-ready`** — P3, ~400 ms. A system update is ready to install.

## Notifications

- [ ] **`toast`** — P1, ~250 ms. A general notification arrives.
- [ ] **`toast-friend`** — P2, ~300 ms. A friend comes online or sends a
  message.
- [ ] **`achievement`** — P1, ~800 ms. An achievement unlocks
  (RetroAchievements, Steam). Usually plays over a game; this is the
  celebratory one.
- [ ] **`achievement-rare`** — P3, ~1.2 s. A rare or mastery unlock (a
  set completed).
- [ ] **`error`** — P2, ~300 ms. Something went wrong (a failed sign-in or
  connection).
- [ ] **`screenshot`** — P2, ≤ 200 ms. A screenshot was taken (over a game).

## Controllers and power

- [ ] **`controller-on`** — P1, ~300 ms. A controller connects.
- [ ] **`controller-off`** — P1, ~300 ms. A controller disconnects (descending
  version of `controller-on`).
- [ ] **`controller-low`** — P3, ~400 ms. A controller's battery is low.
- [ ] **`sleep`** — P2, ~600 ms. The console is going to sleep; it must finish
  before the audio device suspends.
- [ ] **`wake`** — P2, ~500 ms. The console wakes (a shorter cousin of
  `boot`).
- [ ] **`power-off`** — P3, ~700 ms. Shut down or restart is chosen.

## Typing and codes

- [ ] **`key`** ×3 — P2, ≤ 40 ms. On-screen keyboard key.
- [ ] **`key-delete`** — P2, ≤ 60 ms.
- [ ] **`key-submit`** — P3, ≤ 120 ms. Enter or Done on the keyboard.
- [ ] **`pin-digit`** — P3, ≤ 50 ms. A digit entered in a PIN or pairing
  code.
- [ ] **`pin-wrong`** — P2, ~250 ms. A wrong PIN or code.
- [ ] **`paired`** — P2, ~500 ms. Pairing done (phone, companion, Steam Link).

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
