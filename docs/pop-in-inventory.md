# Pop-in inventory

Every place in the shell where something can appear, move or change size
after the screen first shows, found by searching for the patterns listed in
docs/liquid-motion-plan.md 4.13 (branch `motion`, 2026-12-23). The rule it
serves is in docs/themes/README.md: no pop-in; placeholders while content
loads.

Two shared pieces fix most of it:

- **`Placeholder`**: an empty shape of the content's final size (row, card,
  line, panel), drawn in the theme's material. Liquid: empty glass with a
  caustic shimmer. Other themes: the panel material, still.
- **`Loading`**: the timing. Nothing for the first 150 ms (short loads never
  flicker), then the placeholders for at least 300 ms.

Status: **fixed** (in this pass), **ok** (checked: no pop-in), **later** (named
in the plan but outside what this pass could fix; reason given).

## Waits (a busy `Notice` or dots where content will be)

| Where | What loads | What pops | Fix | Status |
|---|---|---|---|---|
| `SubPage.qml` waiting state (about 20 pages: Artwork, Display & sleep, Frame generation, Game about, Layouts, Launch options, Home saves, Metadata, Network, Performance overlay, Mods, RetroAchievements, Mod detail, Remote access, Runners, Streaming, Updates, Storage, Companion, BC-250) | the page's first reply | centred dots, then the whole list and its side panel at once | placeholder rows at the list's width and rows' height, and a placeholder side panel where the page has one; rows then fill in place || fixed |
| `StoreView.qml` front | each store's result (`store.homeProgress`) | "Loading stores…" dots, then everything at once | the spotlight and category grid laid out at final size as placeholders from the start || fixed |
| `StoreView.qml` search | results | the grid replaced at once | placeholder cells while searching; results fill them || fixed |
| `GameBrowser.qml` cover (Library, Available: a store refreshing, signed out, failed) | a store's library | "Checking your … library…" dots, then the shelf | placeholder cards in the grid while it refreshes with nothing yet; messages (signed out, failed) stay a `Notice` || fixed |
| `FriendsView.qml` | the friends overview | "Finding your friends…" dots, then the list | placeholder rows || fixed |
| `AchievementsPage.qml` | achievements | dots, then the page | placeholder rows || fixed |
| `PortPage.qml` | `ports.detail` | dots, then menu and side panel | placeholder rows and panel (as SubPage) || fixed |
| `StoreGamePage.qml` | the other stores' offers | "Checking the other stores…" line under the menu; offers then push rows in | placeholder offer rows, the same height as the result || fixed |
| `ArtworkPage.qml` | artwork options | "Looking for artwork…", then the grid | placeholder tiles in the grid || fixed |
| `SignInPage.qml` | the sign-in request | dots, then the QR and code | placeholder of the QR panel || ok |
| `GameAboutPage.qml` | screenshots and video | dots over the preview | placeholder of the preview's shape (it has its size already) || ok |
| `ModDetailPage.qml` (2) | screenshots | dots over each image | the image's frame holds its size; shimmer instead of dots || fixed |
| `CompanionPage.qml` | pairing URL / QR | dots in the QR's square | placeholder square (already sized) || fixed |
| `PairingDialog.qml`, `RemoteKeyDialog.qml`, `PinEntry.qml`, `DiscordSignInPage.qml`, `FluxerSignInPage.qml` | a reply from a service | dots | short waits inside a fixed dialog: they do not move anything. Liquid's merging-drop dots (4.9) | ok |
| `LaunchScreen.qml`, `BootSplash.qml`, `NoControllerOverlay.qml`, `Main.qml` switch cover | launch stages, boot, a controller | dots | full-screen states with nothing to stand in for | ok |
| `QuickSettingsOverlay.qml`, `OnboardingPage.qml`, `TeletextHome.qml` | settings, setup | dots | checked: fixed panels, nothing moves when they fill | ok |

## Space that depends on data

| Where | What | Fix | Status |
|---|---|---|---|
| `StoreView.qml:171` unavailable note | `height: visible ? … : 0` above the spotlight: pushes everything down when a store fails | to the hint bar's line (it never takes room above the content) || fixed |
| `StoreView.qml:185` spotlight | `height: visible ? 340 : 0`: appears and pushes the grid down 372 px | always laid out; a placeholder until a spot exists || fixed |
| `StoreView.qml:283` category grid | `cellHeight: height / rows`: every arrival that adds a row resizes every card | fixed row height || fixed |
| `StoreView.qml:284` category model | a new JS array per arrival: every card rebuilt, its art reloaded and faded | a `ListModel` updated in place || fixed |
| `GameLinkPage.qml:135` link banner | `height: visible ? … : 0` at the top: pushes the page down when instructions arrive | checked: it is shown with the page's first reply, before the page shows | ok |
| `GameDetailPage.qml:545,557,609,629` | short text, Game Pass, warning and job lines in the panel | checked: from the game record the page opens with; `job` appears on install, a change the user made | ok |
| `StoreGamePage.qml` offers | rows added under the menu when the other stores answer | placeholder rows (above) || fixed |

## Art

| Where | What | Fix | Status |
|---|---|---|---|
| `GameArt.qml` (every card) | cover art loading | shows its tile at final size, art fades over it | ok |
| `LiquidBackdrop.qml` hero | hero art | double-buffered; liquid wipe | ok |
| `ModDetailPage.qml`, `GameAboutPage.qml` screenshots | images | sized frames (above) || fixed |
| `FriendsView.qml`, `FriendPage.qml`, `StatusRow.qml`, `Toasts.qml` avatars and icons | small images in sized boxes | checked: their boxes are sized; nothing moves | ok |

## Models rebuilt in place

| Where | What | Fix | Status |
|---|---|---|---|
| `StoreView.qml:284` | above | above || fixed |
| `LiquidRecent.qml:80` title words | a Repeater of words: rebuilt per selection | intended: the words rise in (4.14) | ok |
| `XmbHome.qml:115,116` | XMB columns | checked: built once per data change, off screen until shown | ok |
| `LibrarySetupPage.qml:106`, `ControllerMap.qml:357` | rows from the page's own data | checked: built when the page opens | ok |
| Library and Available shelves (`GroupedShelves`) on a library change | every shelf and card rebuilt (a JS array of shelves, a count of cards) | keyed `ListModel`s (`Ui.syncKeys`, `GameFilter.ids()`): only what changed moves, arrives or leaves; Liquid slides the rest over | fixed |
| Home's row (Liquid, Blades, default, aqua cover flow) | `HomeFeed.items` as the model: every card rebuilt on any library change | `HomeFeed.model`, keyed by game; the selection stays on its game | fixed |
| `FriendsView.qml` list | rebuilt whenever anyone's presence changed | keyed by friend; a friend moving section slides there | fixed |
| `HintBar.qml` | hints rebuilt whenever they changed | keyed by button; a new label rolls in (Liquid); Liquid Home shares one bar between spaces | fixed |
| `GameDetailPage.qml` menu | rows added as ports, achievements and saves replied (the panel grew; the RomM Super Mario 64 page gained four rows) | eight fixed rows, greyed with a reason when they do not apply, "Checking…" till their reply is in; ports and clients under Other versions | fixed |
| `SystemTab.qml` hub values (Network, Storage, Time zone, Performance overlay) | stand-ins before the replies ("UTC", "Off", blank), then the real value; seconds after a theme switch | `pending: true` draws a placeholder line in the value's place (`DetailPanel`, `MenuList`) | fixed |
| `ChipBar.qml` | chips rebuilt when counts change (an install): the list's currentIndex reset to 0, the lens on the wrong chip | keyed by name; binding re-asserted | fixed |

## Check

A slow-network run: `MUDOS_SLOW_REPLIES=<ms>` in the shell's environment
holds every daemon reply that long (development only; on a console, an
`export` line in `/etc/mudos/gamescope.env`, removed after).

2026-12-23, Steam Deck, Liquid, 1500 ms: System hub, Storage (empty rows and
panel, then the page in place), Store front (empty spotlight and cards in
their final grid; the stores then fill them without anything moving; the grid
keeps the remembered row count). Still to run: Blades, and the rest of the
screens above one by one.
