# Liquid motion plan

Status: superseded, 2026-12-31. Its travelling, staggered and springing
motion was built, then taken out after a UX review: see *Motion* in
`docs/themes/README.md`. Kept for the history. Was: proposal, 2026-12-23. Scope: the **Liquid** layout. Blades keeps its
current, plainer motion (see "Blades" below). Performance comes second for now:
we get the presentation right first, then run an optimisation pass (Phase 6).

## 1. What we have, and why the top bar works

`shell/qml/layouts/liquid/LiquidTabs.qml` is the reference. It looks good for
reasons we can copy:

1. **One object travels; nothing swaps.** The lens is a single piece of glass
   that flows from one space to the next. It never fades out in one place and
   in at another.
2. **Springs, not durations.** Each edge is a `SpringAnimation`
   (`spring` 2.2 / 4.5, `damping` 0.22). A move that interrupts a move carries
   its speed with it, so fast LB/RB presses chain smoothly instead of
   restarting.
3. **Asymmetry.** The leading edge is quicker than the trailing one, so the
   lens stretches as it goes and catches up when it lands, with a small wobble.
   That stretch is what makes it look like liquid and not a sliding box.
4. **The material shows the motion.** The lens refracts the scene behind it,
   so as it moves, the distortion moves across the labels and lines. The glass
   is part of the animation.

Everything below applies these four rules to the rest of the console.

## 2. Where motion is missing today

| Where | Now | File |
|---|---|---|
| Changing space (LB/RB) | the content switches at once (`visible: page.tab === n`); only the lens moves | `LiquidHome.qml` |
| Selection in menus and chips | the `Gel` lens appears on the new row and disappears from the old one | `MenuList.qml:216`, `ChipBar.qml:64` |
| Card focus | scale 1.0 → 1.06 over 160 ms OutCubic; the glass bezel's refraction jumps 36 → 64 | `GameCard.qml` |
| Shelves and grids | rows only fade whole when they leave the view; nothing arrives | `GroupedShelves.qml`, `GameBrowser.qml`, `StoreView.qml` |
| Group by, source and filter changes | the model resets and every card appears at once | same |
| Hero art | a plain 460 ms crossfade | `LiquidBackdrop.qml` |
| Hero title and line | text replaced in place | `LiquidRecent.qml` |
| Pages | the same fade and 2% swell for every push and pop | `Main.qml:1360` |
| Dialogs and sheets | shown and hidden with `visible` | `OptionsSheet.qml`, `ConfirmDialog.qml`, `PowerMenu`… |
| Boot | the splash fades out over 450 ms with home already in place | `BootSplash.qml` |
| Backdrop lines | a 28 s loop that never responds to anything the player does | `liquidlines.frag` |
| Launching a game | a cover snaps in over the page | `LaunchScreen.qml` |

## 3. Foundations (build first; everything else uses them)

### 3.1 Motion tokens in the theme

Extend `motion` in `theme.json` (and the base in `aqua-glass/theme.json`, so
every theme has values). The base values reproduce today's behaviour exactly,
so Blades and the archived themes do not change.

```json
"motion": {
  "fast": 160, "normal": 280, "pageSwell": 0.02,
  "springs": {
    "lens":  { "lead": 4.5, "trail": 2.2, "damping": 0.22 },
    "card":  { "spring": 3.2, "damping": 0.26 },
    "page":  { "spring": 2.4, "damping": 0.32 }
  },
  "stagger": 34,
  "choreography": "full",
  "waves": { "react": 1.0, "follow": 1.0 }
}
```

`choreography`: `"none"` (the base, Blades) | `"full"` (Liquid). Components
check it rather than the layout name, so a future theme can opt in.

### 3.2 `Motion` singleton: one conductor (`shell/qml/Motion.qml`)

Choreography has to share one clock. Every part reads from one conductor
instead of each part running its own animations independently.

- **Beats.** `Motion.beat(kind, { origin, direction, from, to })` with kinds:
  `boot`, `space` (LB/RB), `regroup` (Group by / source / filter / sort),
  `enter` / `leave` (page push / pop), `select`, `launch`, `install`,
  `dialog`. It sets `Motion.generation++`, `Motion.lastBeat`, and a start time.
- **Stagger helper.** `Motion.delayFor(item)`: maps the item's screen position
  to a delay along the beat's front: left→right for a space change in that
  direction, a diagonal for a regroup, outward from the origin for a dialog.
  Because the delay comes from where the item is on screen and not its model
  index, shelves, grids and the Home row all stagger the same way, and the
  backdrop can sweep a crest across the screen at the same speed (3.4).
- **Time scale.** `Motion.timeScale` (1.0; dev builds: `F9` cycles 1 / 0.25 /
  0.1). Every duration and spring constant goes through it. This is how we
  review choreography frame by frame on a dev box.
- **Reduced motion.** A setting in System › Appearance ("Motion: Full /
  Reduced"), stored with the other appearance choices (decided 2026-12-23).
  Reduced sets choreography to `none` and turns wave reactions off, but keeps
  fades so nothing snaps. This is an accessibility requirement and also a
  fallback while we tune.
- **Sound hook.** Each beat, and each event in `docs/ui-sounds.md`, names a
  sound id. `Motion` calls `Sounds.play(id)`, which does nothing while no file
  exists for that id. This means the motion work and the sound work ship
  independently (see 4.10).
- Respects `Ui.ambient` and `Gamescope.gameInFront` the way the backdrop
  already does.

### 3.3 `FlowLens` (`shell/qml/layouts/liquid/FlowLens.qml`)

Take the lens out of `LiquidTabs` and make it general. It follows a **target
Item's rect** in any direction. All four edges are on springs, and the edge in
the direction of travel uses `lead`, so it stretches horizontally and
vertically. It is drawn with `LiquidGlass`. Its options are tint, refraction,
and `squash` (how much it bulges perpendicular to the direction of travel while
moving, so it keeps roughly constant volume, like a drop).

`LiquidTabs` becomes its first user. Everything in 4.1 uses it.
*Decided (2026-12-23):* `LiquidTabs` keeps its own lens. It is the reference
the owner chose, `FlowLens` was modelled on it, and moving it over would only
risk changing its feel. Everything else uses `FlowLens`.

### 3.4 Backdrop the player can push

`liquidlines.frag` gets uniforms the conductor drives. All of them are
springs in QML; the shader only reads the values:

| Uniform | Meaning | Driven by |
|---|---|---|
| `flow` | extra phase on every ribbon (they slide sideways) | space changes and horizontal row scrolling: an XMB-style drift in the direction you move |
| `swell` | vertical offset of the ribbon field | shelf scroll (`rows.contentY`): the lines rise as you go down the library |
| `surge` | energy: brightness, amplitude and speed of the ribbons, decays on a spring | every beat; bigger for `boot`, `launch` |
| `front`, `frontAmp` | x position and height of a crest that sweeps across the screen | the beat's front: the **same** front `Motion.delayFor` staggers cards along |
| `focus` (vec2), `focusPull` | a point the ribbons bend towards, softly | the selected card / lens centre |
| `hue` | rotation of the palette | per-space tint (4.2) |
| `reveal` | 0→1: the ribbons draw on from the left | boot |

The ribbons' own time already runs on `AmbientClock` (2026-12-23). It eases
to a stop when the console goes idle or a game comes to the front, and speeds
up again from standstill. The beat uniforms add to that clock and do not
replace it, so the idle slow-down still works.

`front` is what makes the waves move with the choreography. Cards land as the
crest passes beneath them, because both use the same timing.

### 3.5 `Enter` behaviour for delegates

A small component (`shell/qml/Choreo.qml`) that a delegate includes. On each
`Motion.generation` it plays the beat's entrance after `Motion.delayFor(self)`:
a `Translate` + `Scale` + opacity on a spring. It uses `transform`, not
`x`/`y`, so it never fights the ListView's own positioning. It does nothing
under `choreography: "none"`. It also works with the never-clip rule: it
multiplies the opacity the delegate already has (`Ui.fits` / `Ui.across`) and
never overrides it.

## 4. Set pieces

### 4.1 Selection: one lens that flows, everywhere

- **Menus, chips, the Guide, Quick Settings, sheets.** Replace the per-row
  `Gel` with a single `FlowLens` that follows the current row (`MenuList`,
  `ChipBar`, `LiquidGuide`'s `highlight`). Moving down a menu then looks like a
  drop running down a pane of glass. The wrap from the bottom to the top of a
  list stretches across the whole list and snaps back.
- **Cards.** The selected card's bezel becomes a lens that flows from card to
  card (one `FlowLens` per row, drawn under the cards) instead of each card
  switching its own glass on. Moving between shelves, it lifts off one row and
  lands on the next, stretching vertically.
- **Card on a spring.** Scale 1.0 → 1.08 with `motion.springs.card` (a little
  overshoot) instead of 160 ms OutCubic. Animate the refraction and aberration
  too, so the glass thickens over the first ~200 ms instead of jumping.
- **Neighbours move aside.** The cards on either side of the selected one shift
  out by ~10 px and scale to 0.98, as if pushed by the focused card. Holding a
  direction becomes a moving bulge along the shelf.
- **Lean.** A slight `Rotation` around the y-axis (≤4°) proportional to the
  lens's speed, so fast scrolling shows momentum and the cards straighten when
  it stops.
- **New shader `cardsheen.frag`** over the cover art:
  - a specular band that sweeps once across the cover when it is selected
    (angle follows the direction of travel);
  - a single refraction ripple from where the lens arrived, gone in ~500 ms;
  - a slow, faint caustic shimmer while it stays selected, in step with the
    `FocusRing` breath. The ring and the backdrop share one breathing clock
    from `Motion`.
- **Caption.** The title strip rises from the bottom of the card on a spring
  instead of fading in.

### 4.2 Changing space (LB/RB)

1. The lens flows (as now).
2. The outgoing space's content moves out in the direction of travel: cards
   leave on the front, in order (`Motion.delayFor`), sliding ~120 px and fading.
   The incoming space's cards arrive from the other side on springs.
3. `flow` pushes the ribbons the same way, and `front` sweeps a crest across in
   time with the arriving cards.
4. Each space has its own palette **hue** offset, applied gradually (Home warm,
   Library a few degrees cooler, Store towards the complementary colour…),
   similar to the XMB's background changing colour across the day. It stays a
   subtle shift, never a different theme. Wanted (decided 2026-12-23); the
   offsets are set during the colour review (4.12), not invented here.
5. Shelf headers and chip bars arrive one beat before their cards: the labels
   lead and the content follows.

The content has to stay alive during the transition: switch from `visible` to
an `opacity`/`enabled` pair that the choreography controls. Focus moves at
once, so input is never waiting on an animation.

### 4.3 Regroup (Group by, source chips, filter, sort, search)

The view goes from one set of shelves to another:

- Old cards fall slightly and fade along a diagonal front (top-left first);
  the new set falls in along the same diagonal, with ~34 ms stagger per step.
- Shelf headers change with a vertical text roll (old up, new up from below).
  Counts (`12 games`) count up or down to the new number instead of being
  replaced.
- The backdrop `front` sweeps diagonally at the same speed. `surge` gives a
  small pulse.
- A chip being chosen in the `ChipBar` presses in (scale 0.94 → spring back)
  just before the regroup starts, so the cause visibly leads the effect.

### 4.4 Boot

The boot splash already holds until home is ready. Use that wait: home is
built behind the splash, so the finish can be one continuous sequence (~1.6 s
at timeScale 1):

1. The Plymouth logo (identical frame, as required) **liquefies**. It is
   redrawn as a glass drop, whose refraction swells and then pulls in.
2. `reveal` draws the ribbons on from left to right while the splash ground
   fades out underneath them.
3. The drop flattens into the top-bar capsule: the width springs out
   horizontally, and the space labels stagger in from the centre outward.
4. The lens drops into place on Home, with a small bounce.
5. The hero title rises word by word. The hero art fades up behind it with a
   slow push-in.
6. The Home cards land from the right on the boot front, each with a little
   overshoot, as the crest passes under them. The status row and hint bar
   come last.

Input is accepted from step 4. Pressing a button skips the rest of the
sequence and everything snaps to its final state.

### 4.5 Hero art and words (Home)

- **Liquid dissolve** replaces the crossfade: a new `herodissolve.frag` with
  a displacement wipe in the direction of travel, so the old art appears to
  pour away and the new art fills in behind it. It keeps the double buffer
  and the 85 ms debounce.
- **Slow drift** on the current hero (a slow pan and zoom, ~1.5% over 20 s).
  It starts again on each new hero, and its direction follows the last
  direction the player moved.
- **Title and line** move with the hero: the old title slides ~40 px in the
  direction of travel and fades; the new one rises in word by word. During
  rapid scrolling the words update but do not animate. The animation plays
  only once the selection stops for longer than the debounce.

### 4.6 Opening a game: the card becomes the page

A shared-element flight for push and pop (`Ui.flight`, an overlay layer on
`stage`):

- On **A**, take a snapshot of the card (`ShaderEffectSource`, `live: false`)
  and fly it on `motion.springs.page` to the game page's hero/cover rect.
  Its glass bezel stretches into the page's glass panel. The backdrop hero
  swaps underneath. The page's own content staggers in after the flight lands
  (title, then actions, then the rest).
- On **B**, the reverse: the page shrinks back into the card, which takes
  focus as it lands.
- Sub-pages (Settings): the glass title pill (`LiquidFrame`) grows out of
  the selected menu row instead of appearing at the top.
- Other pushes keep the current swell, with the content staggered in.

### 4.7 Dialogs, sheets and menus: glass that pours

- Panels open from a **drop at their origin** (the pressed row or button, or
  the screen edge for sheets). The `LiquidGlass` SDF already supports this:
  spring the width, height and radius from a circle to the panel's shape,
  with the width leading. Contents stagger in once the panel's area is
  mostly there.
- Close drains it back to a drop and out. A sheet slides in from the edge with
  a slight lag at its far end, so the panel bends as it arrives.
- Opening a panel takes a picture of the screen behind it (`Glass.capture`)
  and bends that picture. Leave the capture as it is and animate the panel's
  shape over it.

### 4.8 Launching and quitting

- **Launch:** the selected card swells to fill the screen (the same flight as
  4.6). The ribbons speed up and converge on the centre (`surge` at maximum,
  `focus` at the centre, strong `focusPull`). The launch screen's stage text
  then rises in over a still, dimmed version of the art. When the game's
  window is ready, the screen fades to black as now (the F21 cover stays as it
  is).
- **Quit / back to console:** the ribbons start out calm and settle back to
  their normal state while home comes back with the `space` entrance.
- **Install finished:** a ripple goes out from the card (`cardsheen` ripple at
  full strength), the badge drops in with a bounce, and a small `surge` runs
  through the backdrop.

### 4.9 Small things that add up

- **Toasts:** a drop that slides in, squashes against the margin, and settles.
  Leaving, it stretches out towards the edge.
- **Progress strips:** liquid filling, with a meniscus at its leading edge
  that moves faster while progress is arriving and goes still when stalled.
- **Busy dots:** three drops that merge and split (an SDF metaball shader)
  instead of blinking.
- **Status row and clock:** a vertical roll on digit changes.
- **Hint bar:** when the hints change, the button glyphs that change swap with
  a quick roll. Hints that stay the same do not move.
- **Idle:** before the screen dims, the ribbons slow down and the lens breathes
  slowly. On the next input, a small `surge` runs through the backdrop.
  *Built:* the ribbons ease to a stop (AmbientClock) and the first input
  after idle cues `stir`, a small swell. *Not built:* the breathing lens: it
  would keep the screen redrawing while idle, which the idle pause exists to
  stop; revisit in the optimisation pass if wanted.

### 4.10 Sound

The list of sounds to design is in `docs/ui-sounds.md`. On the code side:

- A theme can carry `sounds/<id>.wav` in its folder. The base theme provides
  the defaults, and a theme only provides the files it replaces, the same way
  the rest of `theme.json` is layered over the base.
- Playback uses `QSoundEffect` (low-latency WAV). Qt Multimedia is not a
  dependency of the shell yet, so it is added to `find_package` and to the
  image packages. All files are preloaded at startup so the first press is not
  late.
- Sounds play only on the console's own screens. They are silent while a game
  is in front, except for the Guide's open and close sounds, which are quieter.
- Appearance gets "Sounds: On / Off" and a level, separate from the system
  volume.
- Sounds that last as long as a choreography (boot, launch, regroup) are
  started by the beat, so the sound and the animation share the beat's start
  time. With reduced motion, the shorter variant plays.

### 4.11 Loading states become motion

The console waits often: stores settling at boot, library refreshes, store
pages, game details, sign-ins, launch stages, art. Each of these is a chance
for animation instead of a static message (decided 2026-12-23).

This section is the Liquid version of a rule for **every theme**: "No pop-in;
placeholders while content loads" in `docs/themes/README.md` (user rule,
2026-12-23). The placeholders and the stable layout are built once, for all
themes (4.13). Liquid then animates them; Blades draws them still.

- **Boot wait.** The splash currently shows the logo with busy dots until
  everything is ready, which can take up to 30 s. Instead the liquefied logo
  (4.4 step 1) breathes during the wait, and the ribbons draw in **as stores
  settle**: each store that finishes draws in more of the field, so the wait
  shows progress without a progress bar. When everything is ready, the
  remaining steps of 4.4 play. The Plymouth hand-off frame stays identical.
- **Skeleton glass.** Every page that loads its content (the full list is
  in 4.13) shows its layout as empty glass shapes
  instead of a centred `Notice` with dots. A caustic shimmer sweeps through
  them on the beat front. When the data arrives, each shape fills with its
  content in stagger order. `Notice` stays for failed and empty states, which
  are messages, not waits.
- **Library refresh** ("Checking your Steam library…"): the shelf shows
  shimmering placeholder cards. Cards that arrive drop into place with the
  entrance animation, and cards that leave drain away, instead of the shelf
  rebuilding all at once.
- **Art.** Covers and heroes appear with a short version of the hero dissolve
  instead of a sudden switch from the placeholder tile.
- **Searches.** While a search is running, the lens on the search field
  carries a flowing caustic. Results drop in with the regroup front.
- **Launch stages** (save sync, prefix, shaders): each new stage adds a small
  `surge`, and its text rolls in. Shader compilation, which is the longest,
  gets a steady slow pulse so it never looks stuck.
- **Sign-in, pairing, PIN waits:** the merging-drops busy indicator (4.9).
- **Timing.** Waits shorter than 150 ms show nothing, so short loads do not
  flicker. Once a loading state shows, it stays at least 300 ms, so it never
  appears and disappears within a frame or two.

### 4.12 Appearance page and colour review

The Appearance page does not fit the rest of Mudos. Of the current page, only
the theme screenshots are worth keeping, and they need recapturing. It is
rebuilt as part of this work (decided 2026-12-23):

- **Themes** become large cards using the recaptured screenshots. Recapture
  them **after Phases 2–3**, so they show the new motion's look; the old
  screenshots are not worth recapturing now.
- **Colour** is reviewed together with the palette system
  (`Theme.palettePrimary`, `paletteAnalogous`, `paletteComplementary`,
  `paletteHighlight`, `paletteDeep`). The review covers which flavours Liquid
  offers, whether they produce good ribbons and good glass tints, and the
  per-space hue offsets (4.2). Choosing a colour previews it live on the
  backdrop, with a `surge` as it changes.
- **Motion** (Full / Reduced) and **Sounds** (On / Off, level) are new rows.
- The page uses the same set pieces as everything else: one flowing lens,
  staggered entrances and the dialog pour.

### 4.13 Pop-in: the audit, in every theme

The README rule applies to every screen. Placeholders come first; Liquid's
motion is added on top of them.

**One pass, inventory first** (decided 2026-12-23). The Store is not fixed on
its own. The pass starts with a full inventory of every place in the current
codebase where pop-in can happen, written to `docs/pop-in-inventory.md` (one
row per case: file and line, what loads, what moves or pops, how it will be
fixed). Every case is fixed in the same pass. The inventory comes from
searching for the patterns that cause pop-in, not only from screens we
already know about:

- items whose space depends on data: `visible: !!x` together with
  `height: visible ? N : 0`, or a `Column`/`Row` whose children appear when
  data arrives;
- models rebuilt from a JS array (`model: something.map(...)`, assignments
  such as `sections = ...`), which rebuild every delegate on screen;
- sizes derived from a count (`height / rows`, `cellHeight` from `count`);
- `Image` and `GameArt` without a placeholder of their final size, and
  `asynchronous` `Loader`s that have no size until they load;
- text bound to data that arrives later (metadata: genres, developer,
  description) in a layout that moves when it does;
- `Notice` with `busy` and `BusyDots`: each is a wait to check against the rule;
- pages pushed before their data is there (`SubPage` waiting, game, store and
  port pages);
- notifications from the daemon that update a view in place
  (`store.homeProgress`, `library` revisions, `ports.changed`, jobs).

Steps:

1. **A `Placeholder` component** (shape: card, cover, row, text line, hero,
   panel) drawn by the theme: Liquid's empty glass with a shimmer, Blades'
   panel material held still. `GameArt` already has the tile for missing art,
   so it is reused for art.
2. **A `Loading` helper** for the timing: nothing for 150 ms, then
   placeholders for at least 300 ms.
3. **The Store home**, the worst case (fixed in the same pass). Causes found in
   `StoreView.qml`:
   - `store.homeProgress` applies each store's result as it arrives, and
     `applyHome` replaces `sections`. The category grid's model is a new
     array each time, so every card is rebuilt (and its art reloaded and
     faded again) on every arrival.
   - The grid divides its height by its row count (`cellHeight: height /
     rows`), so each arrival that adds a row resizes and moves every card.
   - The spotlight is `visible: !!view.spot` with `height: visible ? 340 : 0`:
     when it arrives, it appears above the grid and pushes it down 372 px.
   - The "Unavailable" note does the same above the spotlight.
   - Until the first section arrives, the whole front is hidden behind a
     centred "Loading stores…" `Notice`, and then everything appears at once.
   - Search results replace the grid at once.
   Fix: lay out the spotlight and the category grid at their final size
   from the start, as placeholders; keep the categories in a `ListModel`
   updated in place, with a fixed row height; put the unavailable note
   below the grid (or in the hint bar) so it never pushes anything; fill
   search results into placeholder cells.
4. **Then every other case in the inventory.** Known so far:
   Home row, Library and Available shelves (refresh), `GameBrowser`,
   `BrowsePage`, `StoreCategoryPage`, `StoreGamePage`, `PortPage`,
   `PortsBrowsePage`, `GameDetailPage`, `GameAboutPage`, `AchievementsPage`,
   `ArtworkPage`, `DownloadsPage`, `ModsPage`, `ModDetailPage`, `FriendsView`,
   `FriendPage`, `CloudSavesPage`, `HomeSavesPage`, `UpdatesPage`,
   `StoragePage`, `NetworkPage`, `SubPage`'s waiting state, sign-in pages
   (`SignInPage`, `DiscordSignInPage`, `FluxerSignInPage`, `WebSignIn`),
   `CompanionPage`, `PairingDialog`. Any not listed that turns up later is
   covered by the rule too.
5. **Check:** a slow-network run (the daemon's replies delayed by a dev
   flag) through every screen above, in both themes, looking for anything
   that moves after it first appears.

### 4.14 Liquid Home: the game's details in the gap

On Liquid's Home, the title and its line end around y ≈ 350 (one-line title)
and the cards start at y ≈ 554, leaving about 200 px of wallpaper (about
110 px when the title wraps). Fill it with what Blades' Home already shows for
the selected game (`BladesRecent.qml`, OBS-06) (decided 2026-12-23):

- **Facts down the left, description on the right** (changed 2026-12-23,
  owner: one row across was too horizontal). The facts are *Last played*,
  *Play time*, *Genre*, *Players*, *Developer · year*, each a small caps
  label beside its value. They are worked out by one shared function
  (`Format.gameFacts`), used by both layouts, so they never disagree. *Last
  played* and *play time* come out of the line under the title, which keeps
  the source and the status.
- **What it is:** the description, as many whole lines as fit (up to five),
  cut only between lines (never clip).
- **No panel on Home** (owner's call, 2026-12-23): the facts and the
  description sit on the hero art with a soft `Halo`, like the title. Home is
  the one exception to "nothing on the bare wallpaper"
  (docs/themes/README.md).
- **Loading:** metadata (genres, developer, description) can arrive after the
  game is selected. Its slots show placeholders until it does (4.13).
- **Motion:** the facts and description change with the title (4.5). The old
  ones leave in the direction of travel, and the new ones rise in, one fact
  after another, after the title. During rapid scrolling they update without
  animating.
- **Space:** if the art behind needs the space more than the facts (a Home
  with no game selected, or the empty state), the panel is not shown.

## 5. Rules this has to keep

- **Never clip** (docs/themes/README.md): entrance animations multiply the
  existing `Ui.fits`/`Ui.across` opacity and never override it. A card that
  will be hidden stays hidden throughout its entrance.
- **No pop-in** (docs/themes/README.md): entrances start from a placeholder
  already in place, so an entrance never moves the layout. Choreography is
  added on top of stable layouts, not in place of them.
- **Nothing on the bare wallpaper:** every panel that animates in keeps its
  `Backing`/`Glass`. Panels are never animated without the surface behind
  them.
- **Input is never held up by an animation.** Focus and actions change at once.
  The animations catch up afterwards, and a new beat during a choreography
  carries on from where the old one reached instead of restarting it.
- **Pause** with `Ui.ambient` and `Gamescope.gameInFront`, as the backdrop
  does now.
- **Every surface follows the theme:** components read `Motion`/tokens and
  never check `Theme.layout === "liquid"`.
- New QML files (Motion, FlowLens, Choreo…) need `./tools/dev.sh build-shell
  reconfigure`, and the same on the console under `/root/mudos-shell-src`.
- New shaders are picked up by the `shaders/*.frag` glob (also a reconfigure).

## 6. Phases

| Phase | Work | Done when |
|---|---|---|
| **0. Foundations** | motion tokens + base defaults; `Motion` singleton (beats, `delayFor`, timeScale, reduced motion); `FlowLens` extracted from `LiquidTabs` (no visual change); `Choreo`; backdrop uniforms wired but idle; `Sounds` hook (silent until files exist) and Qt Multimedia | Blades and Liquid look exactly as before; F9 slow-mo works |
| **1. Selection** | FlowLens in MenuList, ChipBar, Guide, card rows; card springs, neighbours moving aside, lean; `cardsheen.frag` | every moving selection in Liquid is one lens that flows |
| **2. Choreography** | space change (4.2), regroup (4.3), boot (4.4), page content stagger; Home details in the gap (4.14, can also be done earlier on its own) | no Liquid screen's contents appear all at once |
| **3. Waves** | `flow`, `swell`, `surge`, `front`, `focus`, `hue` driven by beats; breathing clock shared with the focus ring | the crest passes under the cards as they land, on every beat |
| **4. Set pieces** | hero dissolve and drift, card→page flight, dialogs that pour, launch, install, toasts, progress, busy dots | — |
| **4b. Loading** | one pass: the pop-in inventory (`docs/pop-in-inventory.md`) first, then `Placeholder` and `Loading` for every theme and every case in the inventory fixed together, the Store home included (4.13); Liquid's animated versions: boot wait that shows store progress, skeleton glass, shelf placeholders, art reveal, launch stages (4.11) | in every theme, nothing on any screen moves or pops after it first appears on a slow network; no loading state in Liquid is a static message |
| **4c. Appearance** | colour and palette review, per-space hues, rebuilt page with Motion and Sounds rows, screenshots recaptured (4.12) | — |
| **5. Review** | slow-mo review of each beat on the dev box and the Deck, interrupt tests (spam LB/RB, hold a direction, regroup during an entrance), reduced motion pass | UAT sign-off on the feel |
| **6. Optimisation** | see below | frame times back inside budget on BC-250 and Deck |

Each phase can ship on its own. Phases 1 and 2 have the most visible effect;
3 is what ties the whole thing together.

### Things we already know will need optimising in Phase 6

- Each `LiquidGlass` samples the scene 27 times per pixel (3 channels × 9 taps)
  and re-maps its position every frame (`FrameAnimation` → `place()`). Cards,
  lenses and panels all add to that. Options: share one blurred copy of the
  scene and sample it once per channel, and drop per-card glass in favour of
  the single flowing lens.
- `ShaderEffectSource` captures (Halo, the flight snapshot, the panel capture)
  should be `live: false` or limited to the frames where they change.
- The backdrop shader at full resolution, with more uniforms: render it at half
  resolution and upscale it, since it is soft anyway.
- Choreography delegates: make sure off-screen `cacheBuffer` delegates do not
  run their entrances.

## 7. Blades

Blades keeps `choreography: "none"` and today's timings. It still benefits from
the foundations: `Motion.timeScale` (for debugging) and reduced motion. It
**does** get the pop-in work (4.13): placeholders in its own material and the
stable layouts, without animation. Its
panel flip may get the spring treatment later, but Blades is not in scope
here.

## 8. Decisions (2026-12-23)

1. **Reduced motion** is a setting in System › Appearance (3.2).
2. **Per-space hue shift:** yes, settled as part of the colour review, which
   also rebuilds the Appearance page (4.12).
3. **Sound:** Phase 0 leaves the hook. The sounds to design are listed in
   `docs/ui-sounds.md`, and the files are added later (4.10).
4. **Boot sequence of about 1.6 s** after ready is fine. Loading states are
   covered by animation wherever possible (4.11).
