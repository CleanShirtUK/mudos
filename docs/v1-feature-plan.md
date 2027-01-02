# Feature requests for v1

Reviewed 2 January 2027, after RC3. Source: the feature-requests channel on Discord.
The title decides: a request marked `[Post-v1]` in its title waits, everything else is in.
"Post-v1" in a body is out of date and was ignored.

Nothing here is started. Sizes: **S** one subsystem, **M** several files across daemon and
shell, **L** a project of its own with real hardware or account tests.

## At a glance

| Order | Request | Size | Needs first |
|---|---|---|---|
| – | Square icons for messages and thumbnails (FR-2) | – | **Shipped in RC3** |
| 1 | Kyty menu from Guide › Game settings (FR-1) | S | – |
| 2 | Keyboard and mouse without a controller (FR-3) | S | Decision 2 |
| 3 | Port ROMs in a visible folder | S | – |
| 4 | BC-250 graphics cores: finish the page (FR-5) | S | – |
| 5 | Hide adult games (FR-8) | S | Decision 3 |
| 6 | Built-in web browser, shared sign-ins (FR-6) | M | Decision 4 |
| 7 | MAKO for frame generation (FR-4) | M | Decision 5 |
| 8 | PS4 `.pkg` unpacking in port setup | M | 3 |
| 9 | itch.io store | M | A Butler release, an itch.io app ID |
| 10 | Amazon Games store | M | 9 |
| 11 | BC-250 sleep and hibernate | L | Decision 6, board tests |
| 12 | Android apps | L | Decision 1 |
| 13 | Media section on Home | M | 12, or 6 |
| 14 | Mudos Desktop Big Picture (FR-7) | L | Decision 1 |
| 15 | OpenBNet | L | Decision 1, a real upstream |

Recommendation: 1–8 make a sensible RC4. 9–11 follow when what they wait for is ready.
12–15 are each big enough to move v1's date; see decision 1.

## Deferred (title says Post-v1)

- Community recipe repository and recipe authoring
- Shared known-good game settings
- One ISO for all hardware
- Restore save snapshots from the console
- Full translations

## Decisions for Josh

1. **Do Android, Big Picture and OpenBNet hold up v1?** Their titles bring them in. I would
   ship v1 without them and add them in 1.x, because each needs a study or hardware work
   before its size is known.
2. **No-controller screen.** The sweep cut it to the error, QR code, guidance and status.
   FR-3 asks for a way to dismiss it. I suggest it goes away by itself on any key press or
   mouse click, with no extra button.
3. **Adult games.** What counts as adult: Steam's "adults only sexual content" only, or also
   "frequent nudity" and "frequent violence"? I suggest the first only.
4. **Shared sign-ins.** You asked for all web views to share cookies. That means a page in the
   browser is signed in to your stores as well. I suggest one shared profile, with "Clear
   browsing data" in Settings and the browser closed to `mudos://` links.
5. **MAKO as the default?** See item 7. I suggest shipping it beside lsfg-vk for one RC
   before removing anything.
6. **BC-250 hibernate writes a BIOS setting and has known hangs.** Is an opt-in, clearly
   marked experimental, acceptable for v1, or should it wait?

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
- **Build:** the remaining wording and presets, and "Test" apart from "Save".
- **Check:** the saved choice after a restart has not been tested on the board yet. Do this first.

### 5. Hide adult games (FR-8, low priority)
- **Build:** a setting, on by default, applied to Steam's lists and search in `store.py`.
  Owned games always stay in the library.
- **Check:** unit tests with fixed store replies.

### 6. Built-in browser (FR-6)
- **Now:** `WebSignIn.qml` is already a web view, but some sign-ins use a throwaway profile.
- **Build:** one shared profile for every web view, then a browser page with address, back,
  reload and controller pointer. Sharing comes first: it is what shortens onboarding.
- **Risk:** signing out of a store must clear that store's cookies, or the next person is
  signed straight back in. Two accounts at one store also need thought.

### 7. MAKO (FR-4)
- **Found:** github.com/eugeniosegala/MAKO, GPL-3.0-or-later, built from lsfg-vk. Its own model
  is bundled, so Lossless Scaling is no longer required. It also has scaling and shaders, and
  ships an Arch package. Developed on AMD with Mesa, including the Deck.
- **Concern:** the project dates from August 2026 and releases often (5.8.0 and 5.9.0 were three
  days apart in December). The licence of the bundled model was not confirmed.
- **Build:** pin one version by checksum, move `framegen.py` to its profiles, keep lsfg-vk as the
  second choice, and add scaling to `FrameGenPage.qml`. Shaders can wait.
- **Check:** frame times and input delay against lsfg-vk on the Deck and BC-250, and that the
  Guide still opens over the game.

### 8. PS4 `.pkg` unpacking
- **Found:** shadPS4 removed its own installer. Two small Linux tools look usable: `Antti/orbis`
  (Apache-2.0, merges base and update, active) and `ps4-unpkg` (GPL-2.0, two weeks old). Neither
  has been run or audited.
- **Limit:** only packages that are already decryptable can be opened. Retail packages copied
  from a console cannot, and the page must say so plainly.
- **Build:** pin `orbis`, run it in a confined process on the chosen files, check free space
  for package and result together, and keep the original until the result is verified.

### 9. itch.io
- **Now:** the `post-v1/itchio` branch has the provider and tests (1,145 lines). It is 160
  commits behind and conflicts in `base.py` and `DownloadsPage.qml`.
- **Waiting for:** `Launch.External` is in Butler's main branch but not in its latest release,
  15.32.0 (October 2026). Without it Mudos cannot close or overlay a game.
- **From Josh:** register an itch.io OAuth app with the redirect `mudos://itchio/oauth`.
- **Build:** bring the branch up to date now, off by default; turn on after the Butler release.

### 10. Amazon Games
- Nothing built. Reuses the download, sign-in and launch shape settled by itch.io. Needs a
  choice of client library and a licence check before a size can be trusted.

### 11. BC-250 sleep and hibernate
- **Now:** blocked on purpose in `setup-bc250.sh`, and `system.py` reports no suspend.
- **Found:** `superkeka/bc250-sleep` and `movacx/bc250-native-sleep` (both GPL-2.0-only). Both use
  kernel modules and write a BIOS setting. An open report describes hibernate hanging on 1.2.5,
  the newest version. A tester here had sleep hang, and hibernate work in under two minutes.
- **Build, if approved:** hibernate only, never falling back to sleep. Requires a matching BIOS
  version, a backup of the setting, enough disk swap, resume in the boot image, and the fan,
  clock and graphics core services started again after waking.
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
- **Recommendation:** leave under review and keep the current Battle.net route for v1.
