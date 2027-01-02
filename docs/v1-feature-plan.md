# Feature requests for v1

Reviewed 2 January 2027, after RC3. Source: the feature-requests channel on Discord.
The title decides: a request marked `[Post-v1]` in its title waits, everything else is in.
"Post-v1" in a body is out of date and was ignored.

Building started 2 January 2027, in table order. Sizes: **S** one subsystem, **M** several files across daemon and
shell, **L** a project of its own with real hardware or account tests.

## At a glance

| Order | Request | Size | Needs first |
|---|---|---|---|
| – | Square icons for messages and thumbnails (FR-2) | – | **Shipped in RC3** |
| 1 | Kyty menu from Guide › Game settings (FR-1) | S | **Built**, not tried on a console |
| 2 | Keyboard and mouse without a controller (FR-3) | S | **Built**, not tried on a console |
| 3 | Port ROMs in a visible folder | S | **Built**, not tried on a console |
| 4 | BC-250 graphics cores: finish the page (FR-5) | S | **Built**, not tried on a console |
| 5 | Hide adult games (FR-8) | S | **Built**, not tried on a console |
| 6 | Built-in web browser, shared sign-ins (FR-6) | M | **Built**, not tried on a console |
| 7 | MAKO post-processing & ReShade filters (FR-4) | M | **Built**, not tried on a console |
| 8 | PS4 `.pkg` unpacking in port setup & RomM | M | **Built**, not tried on a console |
| 9 | itch.io store | M | **Built**, not tried on a console |
| 10 | Amazon Games store | M | **Built**, not tried on a console |
| 11 | BC-250 sleep and hibernate (+ USB 3.0 controller wake) | L | **Built**, not tried on a console |
| 12 | Android apps | L | **Built**, not tried on a console |
| 13 | Apps section on Home (Web browser + media apps) | M | **Built**, not tried on a console |
| 14 | Mudos Desktop Big Picture (FR-7) | L | **Built**, not tried on a console |
| 15 | OpenBNet | L | **Built** (opt-in preview) |

Everything in the table is for v1 (decided 2 January 2027). 1–8 make a sensible RC4; the rest
follow in order, and the studies for 11, 12 and 14 can start alongside.

## Deferred (title says Post-v1)

- Community recipe repository and recipe authoring
- Shared known-good game settings
- One ISO for all hardware
- Restore save snapshots from the console
- Full translations

## Decisions (Josh, 2 January 2027)

1. **Android, Big Picture and OpenBNet are in v1.** The road map is filled out while testers are found.
2. **BC-250 hibernate is in v1**, opt-in and experimental, with a recovery mechanism (item 11).
3. **MAKO and lsfg-vk both ship.** Only one of them may load in a game.
4. **All web pages share one sign-in profile.** An existing browser may be used instead of our Qt
   view if it is more usable or compatible (item 6).
5. **Any key or click closes the no-controller screen.** No extra button.
6. **Adult games:** hide the adults-only category, using each store's own tag where it has one (item 5).

## The requests

### 1. Kyty menu from the Guide (FR-1)
- **Now:** Kyty opens its menu on Share + Options. `sdl_pads.py` keeps the Guide button from it.
- **Build:** "Emulator menu" in Game settings, shown for Kyty games only. It closes the Guide,
  then sends the two buttons together through the virtual pad.
- **Check:** a Kyty game on a console: menu opens, no button is left held.

### 2. Keyboard and mouse (FR-3)
- **Now:** the overlay closes on Esc or B only. Keyboard keys have no match for LB, RB, X and Y,
  and 16 places compare to those buttons directly.
- **Also seen:** on a PC with no Bluetooth the screen still offers the phone code "to pick your
  controller from a list", which cannot work there. Hide the code in that case.
- **Build:** key matches in `Buttons.is()`, the 16 places moved to it, the overlay dismissed by
  a key or click, and hints that show keys when a keyboard was used last.
- **Check:** every page reached and left with a keyboard alone; the controller hints return on
  the first pad press.

### 3. Port ROMs in a visible folder
- **Now:** files go to hidden `.mudos-roms` and `.mudos-fetch` folders (`ports.py`, `storage.py`),
  which a port's own file picker does not show.
- **Build:** a plainly named folder, and a move of the existing files that survives power loss.
  Storage, backup and uninstall must know both names until the move is done.
- **Check:** unit tests for the move, and one port with its own picker.

### 4. BC-250 graphics cores (FR-5)
- **Now:** mostly in RC3: the grid, the factory map, and a test that keeps a choice only if it passes.
- **Built:** one press puts the factory cores back or turns all on, leaving out pairs that failed.
  "Test" is not split from "Save": a choice is kept only after it passes, which is safer.
- **Check:** the saved choice after a restart has not been tested on the board yet. Do this first.

### 5. Hide adult games (FR-8, low priority)
- **Tags:** the Store shows Steam, GOG and Epic's free games.
  Steam: content descriptor 3, "adults only sexual content", in `appdetails`.
  GOG: the `nsfw` tag; the catalogue takes `excludeTags=in:nsfw` (checked live: 581 of 6,747 games).
  It is narrower than GOG's `mature` and `nudity` tags, which cover ordinary games.
  Epic: no equal tag found. Its rules ban pornography, so nothing is filtered there.
  itch.io has many adult games: find its marker when item 9 is built.
- **Build:** a setting, on by default, applied to lists and search in `store.py`.
  Owned games always stay in the library.
- **Check:** unit tests with fixed store replies.

### 6. Built-in browser (FR-6)
- **Now:** `WebSignIn.qml` is already a web view, but some sign-ins use a throwaway profile.
- **Build:** one shared profile for every web view, then a browser page with address, back,
  reload and controller pointer. Sharing comes first: it is what shortens onboarding.
- **Which browser:** start with the Qt view. It is Chromium underneath, and a separate browser keeps
  its own cookies, so it would lose the shared sign-ins. Try the sites people want first; if they
  fail or are awkward with a controller, offer an installed browser as well.
- **Risk:** signing out of a store must clear that store's cookies, or the next person is
  signed straight back in. Two accounts at one store also need thought.

### 7. MAKO (FR-4)
- **Found:** github.com/eugeniosegala/MAKO, GPL-3.0-or-later, built from lsfg-vk. Its own model
  is bundled, so Lossless Scaling is no longer required. It also has scaling and shaders, and
  ships an Arch package. Developed on AMD with Mesa, including the Deck.
- **Overlap:** MAKO can run the Lossless Scaling model itself from the player's own copy, so
  lsfg-vk is a fallback, not something MAKO needs.
- **Concern:** the project dates from August 2026 and releases often (5.8.0 and 5.9.0 were three
  days apart in December). The licence of the bundled model was not confirmed.
- **Build:** pin one version by checksum, move `framegen.py` to its profiles, keep lsfg-vk
  installed as a second choice (never both in one game), and add scaling to `FrameGenPage.qml`. Shaders can wait.
- **Check:** frame times and input delay against lsfg-vk on the Deck and BC-250, and that the
  Guide still opens over the game.

### 8. PS4 `.pkg` unpacking
- **Found:** shadPS4 removed its own installer. Two small Linux tools look usable: `Antti/orbis`
  (Apache-2.0, merges base and update, active) and `ps4-unpkg` (GPL-2.0, two weeks old). Neither
  has been run or audited.
- **Checked since (2 January 2027):** Orbis 0.6.0 reads dumps and fake packages, runs no other
  program and uses no network; its Linux build is pinned by sha256. Not run on a console yet.
- **Wider than ports:** shadPS4 starts an unpacked `eboot.bin`, so a PS4 package from RomM installs
  and then can't be played. Unpacking has to serve the emulator and the port, with one copy of the
  files between them.
- **Limit:** only packages that are already decryptable can be opened. Retail packages copied
  from a console cannot, and the page must say so plainly.
- **Build:** pin `orbis`, run it in a confined process on the chosen files, check free space
  for package and result together, and keep the original until the result is verified.

### 9. itch.io
- **Now:** the `post-v1/itchio` branch has the provider and tests (1,145 lines). It is 160
  commits behind and conflicts in `base.py` and `DownloadsPage.qml`.
- **Butler:** no stable release has `Launch.External` yet (15.32.0, October 2026). It was added
  to its main branch on 12 December 2026; no version or date is announced. Without it Mudos cannot close or overlay a game.
- **Decided:** use Butler's development builds (`linux-amd64-head`), pinned by checksum, and move to
  the stable release when it has `Launch.External`. The OAuth app is registered (public client ID
  `280210ca48b7e3c1aae4abc8f95b37ca`).
- **Build:** bring the branch up to date, fetch and check the pinned Butler, and offer itch.io in Accounts.

### 10. Amazon Games
- Nothing built. Reuses the download, sign-in and launch shape settled by itch.io. Needs a
  choice of client library and a licence check before a size can be trusted.

### 11. BC-250 sleep and hibernate
- **Now:** blocked on purpose in `setup-bc250.sh`, and `system.py` reports no suspend.
- **Found:** `superkeka/bc250-sleep` and `movacx/bc250-native-sleep` (both GPL-2.0-only). Both use
  kernel modules and write a BIOS setting. An open report describes hibernate hanging on 1.2.5,
  the newest version. A tester here had sleep hang, and hibernate work in under two minutes.
- **Build:** hibernate only, never falling back to sleep. Requires a matching BIOS
  version, a backup of the setting, enough disk swap, resume in the boot image, and the fan,
  clock and graphics core services started again after waking.
- **Recovery:**
  - Save the BIOS setting before changing it; restore it from Settings and when the feature is removed.
  - Mark each attempt on disk before it starts and clear it after a good wake. A mark found at a
    normal start means it failed: turn hibernate off and say so.
  - Discard a saved session that does not resume, so the console always reaches a normal start.
  - A start menu entry that skips resume and leaves the sleep modules out.
  - A hang still needs the power cut by hand, so save games are flushed first and the page says so.
- **Check:** many cycles on more than one board, including power loss during each half.

### 12. Android apps
- **Now:** `post-v1/android` is a study and a small read-only provider (385 lines).
- **First step:** three questions from the study, answered on hardware: do wanted games run
  without Google services, does a pad session work from start to quit, and can root access stay
  small. Build only if all three are yes.

### 13. Media section
- Was meant to use Android TV apps. The browser (6) could carry YouTube, Jellyfin and Plex sooner,
  without Android. Protected services such as Spotify need a content-protection module; its
  terms need checking.

### 14. Mudos Desktop Big Picture (FR-7)
- **Now:** the daemon has a desktop mode; the shell does not.
- **First step:** a list of every console-only page and action (power, network, storage,
  updates, controllers) and what each does on a desktop. Then a mode switch in the shell.

### 15. OpenBNet
- **Now:** an offline prototype with made-up data (332 lines). It talks to nothing.
- **Concern:** no upstream project has been chosen, and the study lists publisher permission,
  ownership checks and game launch as open. A wrong step could risk a player's account.
- **First step:** choose an upstream and check its licence and what it can do. Keep the current
  Battle.net route as the default until installs and launches are proven on a test account.
