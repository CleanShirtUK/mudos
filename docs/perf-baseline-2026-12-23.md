# Performance baseline, 2026-12-23 (Steam Deck LCD, Liquid, Full motion)

A first measurement before the optimisation pass: a cold boot, then three
bursts of quick navigation (about 80 s each, the same script), with idle
gaps of 90 s and 120 s between them.

## How it was measured

- **Frames:** `QSG_RENDER_TIMING=1` with a timestamped `QT_MESSAGE_PATTERN`
  (set in `/etc/mudos/gamescope.env`, removed afterwards). It logs every frame
  from both threads: render-thread sync/render/swap, GUI-thread
  polish/animations/sync wait. A **missed frame** is a gap of 25–250 ms between
  rendered frames during continuous drawing (counted in 60 Hz vsyncs). Longer
  gaps are idle time, not drops.
- **CPU, GPU, memory:** a sampler reading `/proc` every 0.25 s: per process
  (shell, daemon, gamescope, Xwayland), per shell thread, shell RSS, and
  `gpu_busy_percent`. The GPU counter is noisy, so read it as a trend.
- **Hot spots:** `py-spy` (non-blocking, 100 Hz) on the daemon and `perf`
  (299 Hz, call graphs) on the shell, during one more burst.
- **The navigation** (`nav.sh`): Home row along and back (taps and held),
  every space right and left, Library chips, grid, a game's page and back,
  the Options sheet, Available chips, a long scroll, a game's page, the Store
  front, a category page, Friends, and System (moving only). Each step waits
  for the virtual pad to finish its presses, and is timestamped, so costs map
  to steps.
- Tools on the Deck: `perf` (pacman), `py-spy` (venv in `/root/pyspy`), the
  scripts and raw data in `/root/perf`.

## Findings, biggest first

### 1. Idle never stopped drawing (fixed, e8bf2f8)

Two minutes after the last input the shell still drew 60 frames a second:
shell about 13% CPU, GPU 36–46% busy. The ambient pause stopped the waves,
which halved the shell's CPU, but `CardSheen`'s slow glint on the chosen card
looped forever. It now pauses with the ambient motion. Measured after the
fix: no frames drawn, shell 0.6% CPU, GPU 0%.

### 2. The daemon blocks its event loop with matching work (not fixed)

In one 95 s burst the daemon used 22 s of CPU, all on its asyncio loop. While
it works, no other reply goes out. This is why the System tab took seconds to
get its values after a theme switch, although each call alone answers in
under 60 ms.

- **Ports, 13.5 s:** `PortsProvider.sections` → `rom_state` → `romm_match` →
  `metadata.best_match`. For each port it fuzzy-matches titles against the
  whole RomM index (`norm`, `norm_loose` and `clean_title` regexes for every
  candidate, then `difflib`), and nothing is cached between calls.
  `rpc_ready` (Available's shelf) runs all of `sections()` again.
- **Store front, 8.1 s:** every `store.home` snapshot runs `Store._mark_owned`
  → `_owned` → `Database.games`, which loads and JSON-decodes every game of
  every PC store, for each offer.
- **Suggested fixes:**
  - `functools.lru_cache` on the pure normalisers (`norm`, `norm_loose`,
    `clean_title`).
  - Cache the per-port match results until the RomM index or the catalogue
    changes.
  - Load the owned games once per snapshot, keyed by the database's change
    count.
  - Move the remaining matching off the event loop (`asyncio.to_thread`).
- **Fixed (2026-12-23):** the first three of those. `romm_match` remembers
  each port's answer for as long as RomM's index is the same object, the
  normalisers are `lru_cache`d, `best_match` skips candidates whose quick
  ratios are already under 0.88 (same results), and `_owned()` is read once
  per `store.home` call. Measured on the Deck: `store.home` went from 5.2 to
  8.9 s to 0.35 to 0.4 s once warm, and 2.6 s for the first call after a
  daemon restart (network included). The Store's tiles now fill in about
  0.5 s instead of over 3 s. Moving work off the loop is not done yet.

### 3. Changing chip in Available drops frames (not fixed)

`av-chips` missed 34–42 frames in every burst, with frames up to 240 ms and
GUI polish up to 220 ms. The shell's CPU sat at about 100% during it and
145% while scrolling the long grid. A chip change re-filters thousands of
games (All: 3,930) and rebuilds the grid's delegates. It is the worst spot on
the console, and it does not improve with use. Next step: profile it with the
QML profiler (the profiling build is ready; it needs a session where the Deck
is free).

**Profiled and improved (2026-12-23).** QML profiler over 14 chip changes
(7 right, 7 back), the same scripted run before and after each change:

| | Card creation (total) | Frames over 100 ms | Worst frames |
|---|---|---|---|
| Before | 507 ms | 6 | 186 to 232 ms |
| Single-pass corners, ring and sheen on demand | 377 ms | 4 | 143 to 178 ms |
| Plus card reuse | 112 ms | 3 | 116 to 140 ms |

- The long frames were the grid making a new set of cards in one frame:
  each chip change resets the filter model, and every card built a content
  layer, a second layer for its corner mask and a MultiEffect (`Rounded`),
  plus a focus ring and a sheen shader only the chosen card shows.
- `Rounded` now masks in one small shader (`roundmask.frag`): no mask layer
  and no MultiEffect. Every card in every theme uses it, so it also saves a
  layer per card on the GPU on every frame.
- `GameCard` makes its `FocusRing` and `CardSheen` only when chosen.
- The grid reuses its cards (`reuseItems`); a reused card replays its
  entrance on the beat (`CardMotion.replay`).
- Left: the filter itself (`GameBrowser.qml:165`, 75 to 97 ms when moving
  to a large chip, in `GameFilter`), and `LiquidGlass.place` (about 2% of a
  core while cards in a layer are on screen: it maps every bezel each frame).

### 4. A game's page, first time only (not fixed)

On the first burst, moving in a game's page right after it opened missed 55
frames (up to 198 ms). Later bursts: none. It coincides with the daemon at
100% (item 2). GUI polish was 0, so the frames waited on something else:
first-use shader or pipeline setup for the page's art, or uploading its
textures. The Store's first category page also cost 12 missed frames and
87 ms of polish the first time, and about 3 later.

### 5. Space changes: a few frames each (not fixed)

Each space change misses 1–5 frames (33–90 ms), the same in every burst. The
worst are the wrap from System to Home and back (5, about 90 ms), and Friends
to System (5–6). Polish is 0, so this is likely the incoming space building
its first frame, or the GPU (two spaces and the glass drawn at once while they
slide).

### 6. Cold start

The first frame is logged as the session starts. Over the first 40 s: 71
missed frames, one 3.1 s polish (the first layout of Home), and about 10 fps
for a few seconds while the shell (111% CPU) and the daemon (up to 73%) both
build. It settles to 60 fps about 20 s after the first frame. Shell RSS
starts at 683 MB, reaches 884 MB after the first burst, then levels off
(915–916 MB after the second and third).

### 7. Settling

Missed frames per burst: 156 (first after boot), then 68, then 70. The first
burst pays for first-time page builds, art decoding (`QQuickPixmapReader` at
8% CPU in bursts) and the daemon's first matches. After that the cost is
steady: Available's chips and space changes.

### Measurement overhead

Logging five lines per frame costs something: system writes and event posting
show up in `perf`. The numbers above are slightly pessimistic for the shell's
CPU, not for missed frames.

## Seen on the way

On the first of two cold boots, maxima-cli (EA) opened EA's sign-in page on
screen by itself, about 8 s after boot, through `$BROWSER` → `mudos-open-url`
(log: `console opened a page on accounts.ea.com`; `list-games` also timed
out). A background library refresh should never bring a page to the front.
The second boot did not do it.

## Rerun after the fixes (2026-12-23, 16:40)

The same method: a cold boot with frame timing on, the sampler from boot,
three bursts of `nav.sh` with the same idle gaps.

| | Baseline missed frames | Rerun missed frames | Worst frame | Daemon CPU |
|---|---|---|---|---|
| Burst 1 (cold) | 156 | 99 | 198 → 204 ms | 35% → 2% |
| Burst 2 | 68 | 19 | 177 → 66 ms | 24% → 2% |
| Burst 3 | 70 | 24 | 239 → 88 ms | 24% → 2% |

- Available's chips: 42, 34 and 42 missed frames → 7, 0 and 0.
- The daemon no longer blocks: 2% CPU through every burst. Shell CPU in a
  burst went from about 50% to 33%, polish peaks from 158–220 ms to 3–48 ms.
- Idle stops drawing once the ambient pause starts (about a minute after the
  last input), where the baseline drew 60 frames a second for good.
- Burst 1's worst frames (about 200 ms) were moving to Friends just after
  the Store's category page: a binding loop in the new on-demand sheen
  Loader fired then. It is fixed; a replay of those steps after the fix
  missed 2 frames moving to Friends.
- Left, first visit only: the Store's front (20 missed, one frame about
  190 ms; it was spread over seconds before, while the daemon was slow) and
  System (11 missed, about 100 ms). Store progress now carries only the
  shelves that changed (the ports shelves, 640 KB, once instead of with every
  store); that took the Store's first visit from 26 to 20 missed frames, and
  the rest needs profiling.

## First visits warmed behind the boot screen (2026-12-23, 17:00)

- The daemon builds the Store's front and the ports matching at start
  (`Store.warm`); the matching runs in a worker thread; `Database.games`
  is remembered until a write. Loop busy in the first 10 s: 4.7 → 3.5 s.
- The shell draws each of Home's other spaces once behind the boot screen
  (LiquidHome's warming, 600 ms each, at an opacity nobody can see), and the
  boot screen waits for it (up to 15 s; boot time matters less than a smooth
  first visit). A shell start now takes about 10.7 s to Home, from 6–8 s.
- The same Store → Friends → System replay from a fresh shell start:

| First visit | Before | After |
|---|---|---|
| To the Store | 20–26 missed, 180–190 ms | 1 missed |
| To System | 11 missed, about 100 ms | 7 missed, about 90 ms |
| A Store category page | 8 missed, about 155 ms | 8 (a page, not a space: not warmed) |
| The whole replay | 49 missed | 21 missed |

- System's first visit is not its data (loaded while warming too, no
  change): it is what happens on its first focus, which warming does not
  give (the boot screen keeps focus for the recovery buttons).

## A Store category page opening (2026-12-23, 17:40)

- Its cards are made asynchronously (a Loader per cell), each showing its
  placeholder until it is there; the sheen and focus ring of every card type
  are made only on the chosen card (CardChosen). Opening Deals: 8–10 missed
  frames, worst about 150 ms → 2 missed, worst about 55 ms. The cards come
  about 0.3 s after the page, fading in from their placeholders.
- A larger slice of each frame for asynchronous creation (a custom
  incubation controller) was tried: 9 ms dropped every other frame while
  cards were made (7 missed, 26–46 ms gaps); 6 ms was no better than Qt's
  own (about 5 ms). Not kept.
- Choreo: a card made on the beat is hidden at once, not only when its
  entrance starts a moment later; made asynchronously, it was drawn once at
  rest (its stand-in art) and then vanished to enter.

## Chip changes on Available (2026-12-23, 17:55)

Measured with `perf` on the shell's GUI thread (an unstripped build), cut to
the frames of the longest stall (wall-clock frame log against perf's
monotonic stamps). The sequence: from All, right 7 chips, left 7.

| | Missed frames (sequence) | Onto Recomps & Ports | An ordinary chip |
|---|---|---|---|
| Before | 51 | 396–433 ms | 50–65 ms |
| Sort keys | 43 | 246 ms | |
| Filter held under item chips, plain JS ports list | 30 | 152–193 ms | |
| Item grid keeps its list, its cards made asynchronously | 21 | 79–121 ms | 50–60 ms |
| Card texts laid out only when shown | 12–15 | 62–95 ms | 30–45 ms |

- GameFilter's sort read each value from the game's QVariantMap by name,
  twice per comparison (about 94,000 for 4,000 games): 58% of the stall.
  GameModel now keeps each game's sort keys (a collation key for the title,
  the numbers) as it arrives.
- Recomps & Ports (its own cards) re-filtered and re-sorted every game under
  its grid; the filter now keeps the last games chip. Its 815 ports were a
  wrapped QVariantList, converted at every read.
- GameArt's placeholder title (fitted to the card, several layouts each) is
  set only when there is no art or the art is slow (250 ms); a card's
  caption title only while the caption shows.

## A space's first visit: lenses finding their panel (2026-12-23, 18:05)

- Every Liquid lens found the panel it sits on by searching the items
  around each of its parents, reading a panel's properties from items that
  have none (QML's slowest property lookup). Any panel coming or going
  (Ui.liquidPanels) re-ran this in every lens: most of System's first visit.
  The panels shown are now listed (Ui.liquidPanelList), and a lens checks
  only those against its parents.
- The replay from a fresh start: moving to System 5–7 missed (about 90 ms)
  → 2 (33 ms); the whole replay 49 missed this morning → 7.
