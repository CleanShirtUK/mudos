# Themes

The console's look is data. A theme is a folder holding a `theme.json` and any
images or fonts it names. Every screen reads its colours, materials, shapes,
type and motion from the current theme, through `shell/qml/Theme.qml`.

## Where themes live

| Where | What |
| --- | --- |
| built into the shell (`shell/themes/`) | `neubrutalism`, the default, `crossbar`, `blades` and `liquid`; `aqua-glass`, the base every theme is laid over, always present |
| `/usr/share/mudos/themes/<id>/` | installed with the system |
| `~/.local/share/mudos/themes/<id>/` | the player's own: **Themes** in *Manage files from your phone* |

The folder name is the theme's id. A theme in a later place replaces one with
the same id in an earlier place. The player's folder is watched, so a theme
appears in **System › Appearance** as soon as its `theme.json` arrives, and the
current theme updates live when its file changes.

## Writing one

State only what you change. Everything is laid over the base theme
(`shell/themes/aqua-glass/theme.json`, which lists every value). A value of the
wrong kind, or a colour that is not a colour, is ignored and the default is
used. Appearance lists what was ignored. A broken theme can never leave the
console unusable.

`shell/themes/` holds the built-in themes (Neubrutalism, Crossbar, Blades,
Liquid, Aqua, Teletext), each a fuller example. Aqua and Teletext are deferred:
they carry `"archived": true`, which hides a built-in theme from Appearance (a
console set to one, or to one that has been removed, gets the default) while
its files and layout stay in the tree. Remove the flag to bring one back.
Neubrutalism is flat blocks on ink: opaque panels with hard chalk borders,
tight corners, no glow, blur or shine, and a solid shadow kept for the thing
that is chosen, so covers stay clean. A theme with no `preview.jpg` is drawn in
Appearance from its own values.

| Section | What it sets |
| --- | --- |
| `name`, `author`, `description` | shown in Appearance |
| `flavours`, `defaultFlavour` | the accent colours the player chooses between (one hides the choice) |
| `colors` | base colours; `selectedText` is text on the selection; `emboss` is its shadow; `glyph` is the letter on controller-button glyphs |
| `tint` | how far the base colours lean towards the chosen flavour (0 = not at all) |
| `layout` | how the console is arranged, one of the built-in layouts: `tabs` (spaces in a tab bar), `aqua` (desktop, dock, windows), `blades` (panels flipped with the bumpers), `xmb` (icons across, entries down), `teletext` (numbered pages), `liquid` (floating glass). A layout is code shipped with the console; a theme picks one and skins it |
| `pixelate` | draw settings pages this many times larger than their pixels (1 = smooth) |
| `surface` | the panel material: `material` (`liquid` for refracting glass, `brutal` for hard-edged blocks everywhere (button hints and the game page too), otherwise drawn from these), `fill`, `fillLight` (over the plain backdrop), `rim`, `rimWidth`, `shine`, `shineDepth` (0 = no shine), `brackets` (corner-mark size, 0 = none), `accentLine` (accent line along the top, px), `cardRim` (a hard edge round every cover, px, 0 = none), `halo` (a soft dark glow behind labels on the wallpaper) |
| `gel` | the selection material: `material` (`gel`, `chrome`, `glow` (a soft band of light), `flat` (a solid square block), `brutal` (a solid block in the theme's corner with a hard edge: `border`, `borderColor`) or `liquid` (refracting glass)). Gel: `lift` / `glow` (lighter top and bottom, 1 = none), `edge` (darker border, 1 = none), `shine` / `shineEnd` (white highlight, 0 = none). Chrome: `chrome` (four colours, top to bottom, with a specular break in the middle), `accentEdge` (accent line under it, px). `autoText`: words on the selection are dark or light, whichever reads on the accent chosen, instead of `selectedText` |
| `focus` | the focus ring: `width`, `gap`, `glowWidth`, `glowAlpha`, `pulse` (ms per breath, 0 = still), `pulseLow`, `shine`, `shape` (`ring` or `brackets`), `color` (`line`: the accent lightened, `accent`, or a colour), `offset` (a solid shadow that far right and down, px, 0 = none), `offsetShade` (how much darker than the accent it is) |
| `backdrop` | `image` (a file in the theme), `imageOpacity`, `glows`: pools of light `{x, y, radius, color, alpha}` in fractions of the screen; `grid`: a perspective grid `{alpha (0 = none), color, lines, horizon}`; `streaks`: lines of light `{x, y, length, angle, color, alpha}`. `dots`: print dots `{alpha (0 = none), size, step, color}`. Any `color` may be `accent`, `accent2` or `line` |
| `placeholder` | tiles for games without art: `colors` per store (`other` for the rest), `lift`, `shade`, `shine` |
| `shape` | `radius`, `radiusLarge`, `corner` (`round` or `chamfer`: two corners cut at 45°), `pill` (capsules for chips and tabs, or the theme's corners) |
| `type` | `font` (body family), `display` (headings, titles and tabs; empty = `font`), `displayCaps`, `displaySpacing`, `fonts` (font files in the theme to load), sizes `small` `body` `large` `title` `hero` |
| `motion` | `fast`, `normal` (ms), `choreography` (`full`: what comes in fades and settles; `none`), `waves` (`react`, `follow`: how far Liquid's backdrop answers) |

Colours are `#rrggbb` or `#aarrggbb`. Text sizes are pixels at 1920×1080.

Layout (the TV-safe margins, grid sizes) is not a theme's to change: it is what
keeps every screen readable from the sofa.

## Motion

- **Moving the selection moves only the selection.** The chosen card grows to
  1.03 in place. Its neighbours do not shift or shrink, and the backdrop does not
  answer. A lens slides straight from one thing to the next.
- **One curve, short.** `Motion.curve` (OutCubic: off at once, slowing, never
  past the end) over `Motion.moveTime` (the theme's `fast`) for what moves, and
  `Motion.settleTime` (150 ms) for what comes in or goes. No springs.
- **What comes in fades, all together**, settling at most 12 px (`Choreo`). No
  staggers, no flying in. Panels only fade (`Pour`): never scaled or moved,
  so their glass bends what is really behind them from the first frame.
- **Reduced motion** makes both times 0. Use them, not literals.

## Spacing

- Everything is on an 8 px grid: 16 between a panel's edge and its rows, 24
  between a row's edge and its words, 32 or 40 inside a panel of text or a dialog,
  8 or 16 between lines, 24 between blocks.
- Grids of covers use `Ui.gridFit` with `Theme.cardGap` (32, or 40 for glass):
  whole rows, the outer covers flush with the margins, the same gap beside a
  cover as under it (to within 12 px). A row of covers uses `Theme.cardGap`.

## For the shell's own code

- **Rule: every surface Mudos draws follows the active theme, all of it.** A
  panel, dialog, sheet, toast, overlay or page uses the same materials and
  conventions as that theme's own guide menu (its surface texture, backing,
  shape and motion), not just its colours. A new surface is built from the
  theme's layout parts and material components so every theme draws it its
  own way; if a theme has a part for it (its Guide, Frame, Backdrop…), use it.
  No surface may look the same in every theme. (User rule, 2026-12-15; F4.)
- **Rule: nothing on the bare wallpaper.** (Exception: Liquid's Home, where
  the chosen game's facts and description sit on its hero art with a `Halo`,
  like the title; owner's call, 2026-12-23.) No menu, list, loading or empty
  message, error or block of text is drawn straight onto the wallpaper (or a
  page's background art): each has a backing panel of the theme's material.
  (User rule, 2026-12-23.) Layouts whose pages float on the wallpaper set
  `Theme.bareWallpaper` (Liquid, Tabs); there:
  - `MenuList` puts its own panel behind itself unless it is already on one
    (inside a `Glass`, `PanelSurface` or another `Backing`'s target). Set
    `backed: false` only where something beside it, not under it, backs it
    (the game page's action panel).
  - Loading, failed and empty states use `Notice` (dots, message, second
    line), which carries its own panel.
  - Anything else to read gets `Backing { target: thing }`, placed before it
    in the same parent. A selection (`Gel`) inside the target bends that panel,
    not the wallpaper behind it.
  Titles over a page's art (a game's name on its page), shelf titles, counts
  and the clock are labels, not content: no panel, but `Halo { target }`
  behind them, a soft dark glow around the letters (`shaders/halo.frag`)
  that keeps them readable over bright lines and art. Blades and the
  archived layouts that put pages on their own panels need nothing.
- **Rule: never clip.** No card, line of text or menu entry is ever shown cut
  in part, except where the screen's own edge cuts it. (User rule,
  2026-12-23.) Scrolling views do not `clip`; each item in them shows while
  all of it is in view and fades out whole when not (`Ui.fits(pos, size,
  viewPos, viewSize)` on the delegate's opacity):
  - Shelves (the Library's groups; Available is the Library's chips and
    grid, `availableMode`; the Store is a spotlight and a row of category
    cards, each opening `StoreCategoryPage`, chips and a grid again): a shelf's title and its row
    of cards show or hide separately, so the next shelf's title can sit
    under the last whole row as a sign there is more. The hints' band at the
    foot counts as outside the view. The list scrolls a whole shelf at a time
    (`Ui.wholeScroll`), its top always a shelf's top. Rows do not clip (the chosen
    card's glow reaches past them); a card they would cut is hidden whole.
  - Cards in a sideways row use `Ui.across(x, width, row, toEdges)`. A row
    across the whole screen (Liquid) runs cards off the screen's edges, so
    those may be cut there; a row inside a panel (Blades) hides a card it
    would cut, and its ends do not fade.
  - Grids (the library, search results, ports, artwork) and lists (friends,
    downloads, achievements, chat, Blades' recent) hide a cell or row whole.
  - `MenuList` keeps its rows inside its panel's margins (`inner`), scrolls
    a whole row at a time with a row either side of the selection in view
    where there is room, and never leaves a heading alone at the foot.
  - Text that scrolls (a game's About, a mod's description) moves a line at
    a time and is cut only between lines (`Ui.lineStops`, `Ui.cutAt`,
    `Ui.scrollStop`).
  A `clip` is only for keeping a picture inside its own rounded frame, for
  a view sized to whole rows (the achievements overlay), or as the band a
  scrolling grid or list moves in (from under the chips to above the hints,
  with room for the chosen card's glow): at rest nothing in it is cut, and
  on the move a card leaving is cut at the band's edge instead of being
  drawn over the chips or the hints.
  Where the screen cuts a row of chips or cards, its ends fade (`EdgeFade`)
  rather than stop hard; Liquid's lenses read their real place from inside
  the fade's layer.
- **Rule: no pop-in; placeholders while content loads.** (User rule,
  2026-12-23.) Every wait for content shows placeholders the shape and size of
  the content they stand for, drawn in the theme's own material, in every
  theme. Content then fills its placeholder in place. Nothing jumps into an
  empty space, and nothing already on screen moves because something else
  arrived. In practice:
  - The screen's layout is decided before the data arrives: a section that
    may come (the Store's spotlight, a shelf, a notice line) holds its space
    as a placeholder, or is shown last, below everything that is already
    settled. It never appears above content and pushes it down.
  - Results that arrive in parts (`store.homeProgress`, a library refresh)
    fill placeholders in place, or are added at the end. Cards already on
    screen keep their size and place: grids do not re-divide their space as
    the count grows, and a model is updated, not replaced, so delegates on
    screen are not rebuilt.
  - Menus have a fixed set of rows (user rule, 2026-12-23): every option is
    always listed in the same place, and one that does not apply to this
    game (or is not known yet) is greyed out with a line saying why, not
    left out. Lists whose length varies (a game's ports and community
    clients) sit behind one row that opens them (GameDetailPage's Other
    versions).
  - Art fades in over its placeholder tile (`GameArt`), never from nothing.
  - The centred `Notice` with dots is for a wait with no shape to show yet
    (connecting, signing in). Failed and empty states stay `Notice`
    messages.
  - Waits under 150 ms show no placeholders. Once shown, placeholders stay at
    least 300 ms, so nothing flickers.
  How a theme draws them: Liquid animates them (empty glass with a shimmer
  that sweeps along the motion front, `docs/liquid-motion-plan.md` 4.11);
  Blades and the others draw them still, in their own panel material.
- Screens use `Theme.*` properties and the material components only: `Glass`
  (surfaces), `Gel` (selection), `FocusRing` (focus), `Backdrop` (background),
  `GameArt` (placeholder tiles), `Backing` and `Notice` (panels behind what is
  read, above), `Halo` (the glow behind labels), with `ChamferRect` and `Brackets` beneath them.
  No literal colours, sizes or durations. Headings use `Theme.displayFont`.
- Don't name a theme value `on…` with a capital after it (`onAccent`): QML reads
  that as a signal handler and the value comes back empty.
- A new themable value gets a default in `aqua-glass/theme.json`, a property in
  `Theme.qml`, and a row in the table above.
- Words and numbers (store names, sizes, dates) belong in `Format.qml`, not `Theme`.
