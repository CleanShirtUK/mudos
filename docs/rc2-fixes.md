# RC2 Fix List

Bugs and regressions found against **`v2026.12.30-rc.1`** (`a4a2ef85`) to fix in RC2. All seven are fixed on `dev` and none is in an image yet.

| ID | Summary | Severity | Area | Status |
|---|---|---|---|---|
| [RC2-1](#rc2-1-overlapping-friend-entries-after-cycling-friends-network-filter-x) | Overlapping friend entries after cycling Friends network filter (`X`) | High | `shell/qml/FriendsView.qml`, `shell/qml/Ui.qml` | Fixed (21473bcc) |
| [RC2-2](#rc2-2-x-filter-button-hint-disappears-when-friends-filter-lands-on-a-network-with-0-friends) | `X` filter button hint disappears when Friends filter lands on a network with 0 friends | Medium | `shell/qml/FriendsView.qml` | Fixed (21473bcc) |
| [RC2-3](#rc2-3-orphaned-game-folders-native-ports-and-wineproton-prefixes-accumulate-after-uninstall-cancel-or-failed-installs) | Orphaned game folders, native ports, and Wine/Proton prefixes accumulate after uninstall, cancel, or failed installs | High | `daemon/mudosd/providers/xodus.py`, `daemon/mudosd/providers/ports.py`, `daemon/mudosd/providers/steam.py`, `daemon/mudosd/library.py`, `daemon/mudosd/storage.py` | Fixed (4288c1d1) |
| [RC2-4](#rc2-4-downloads-queue-and-achievements-list-scrolls-selection-offscreen-in-liquid-theme) | Downloads queue (and Achievements list) scrolls selection offscreen in Liquid theme | High | `shell/qml/DownloadsPage.qml`, `shell/qml/AchievementsPage.qml`, `shell/qml/RowLens.qml` | Fixed (20715eee) |
| [RC2-5](#rc2-5-port-installs-reject-multi-file-romm-folders-eg-mk8dx-without-explaining-why) | Port installs reject multi-file RomM folders (e.g. MK8DX) without explaining why | High | `daemon/mudosd/providers/ports.py` | Fixed (b83bed49) |
| [RC2-6](#rc2-6-failed-installs-look-like-completion-and-lose-tmpmudos-installlog-on-reboot) | Failed installs look like completion (no distinct error state) and lose `/tmp/mudos-install.log` on reboot | Medium | `builds/common/mudos-installer-ui`, `builds/common/mudos-live-installer` | Fixed (5f7c73df) |
| [RC2-7](#rc2-7-bc-250-cu-unlock-hardcodes-0x07-stock-mask-enabling-defective-wgps-on-some-boards) | BC-250 CU unlock hardcodes `0x07` stock mask, enabling defective WGPs on some boards | High | `daemon/mudosd/hardware/bc250.py`, `builds/bc250/bc250-cu-apply`, `shell/qml/HardwarePage.qml` | Fixed (969ce4d9) |
| **Display** | Expose refresh rate picker in **System › Display & sleep** (live Gamescope switching + persistence) | Feature (RC2) | `shell/src/gamescope.{h,cpp}`, `daemon/mudosd/system.py`, `shell/qml/DisplaySleepPage.qml`, `shell/qml/SystemTab.qml`, `shell/qml/Main.qml` | Fixed (64759c67) |

---

## RC2-1: Overlapping friend entries after cycling Friends network filter (`X`)

- **Status:** Fixed (21473bcc)
- **Severity:** High
- **Area:** `shell/qml/FriendsView.qml`, `shell/qml/Ui.qml`
- **Baseline:** `v2026.12.30-rc.1` (`a4a2ef85`)

### Environment & Repro

Confirmed live on BC-250 (`mudos-bc250`, Liquid theme, 118 friends across Steam [60], Epic [32], Discord [26]; 0 on Fluxer and GOG) and reproduced deterministically in Qt 6.8 offscreen QML.

1. Open **Friends**.
2. Scroll down (`contentY > 0`).
3. Press `X` repeatedly to cycle through network filters (including 0-friend networks such as Fluxer/GOG) and back to `Everyone` (`""`).

### Observed Symptoms

1. On empty filtered views (Fluxer/GOG, 0 friends), a stray teal placeholder avatar (`Theme.providerColor("")`) remains visible clipped at the bottom-left edge of `list`, even though `rowModel.count === 0` and `Backing` is hidden.
2. After cycling back to `Everyone`, offline friends from earlier filtered views (`Ghostorm4404`, `Glooseboy`, `IgorBrooZ`, `Bobby`, `DawnScythe`, `Colonel_Dumont`, `adxmcox`) render directly on top of the live rows (`sana rockeira`, `this is greg`, `Colonel Dumont`, `Nath`, `TatsnCats`, `BartAttackkk`), each stamped with a duplicate `OFFLINE` section heading overlapping the avatars.

### Root Cause (verified in Qt 6.8)

- `FriendsView.qml:77` updates `rowModel` via `Ui.syncKeys(rowModel, rows.map(rowKey))` (`shell/qml/Ui.qml:163-174`), which removes non-matching entries one by one from the back in a synchronous loop (`model.remove(i)`) before moving/inserting the new keys.
- When `filter` changes, `view.rows` and `view.rowsByKey` switch to the new filtered set *before* `Ui.syncKeys` removes old entries from `rowModel`. In `FriendsView.qml:223-232`, each delegate computes `modelData` (`view.rowsByKey[key] || ({ kind: "network", network: ({ id: "" }) })`), `heading`, and `height: 96 + (heading ? 56 : 0)` dynamically.
- Removing entries one by one from a scrolled `QQuickListView` whose delegates mutate `height` mid-batch causes Qt 6 `QQuickListView` to leak **orphaned ("zombie") delegate items** parented to `list.contentItem` with `index === -1`.

#### Qt 6.8 Offscreen A/B Verification

| Variant | Live delegates | Zombie delegates (`index === -1`) |
|---|---|---|
| Baseline (`FriendsView.qml` + `Ui.syncKeys` + `displaced`) | 12 | **12** |
| Without `displaced` transition | 12 | **11** (rules out `displaced` as primary cause) |
| Without `highlightRangeMode` | 10 | **3** |
| Fixed delegate height (`height: 96`) | 13 | **0** |
| Coalesced range removals (`model.remove(start, count)`) | 13 | **0** |
| `rowModel.clear()` + append on filter switch | 12 | **0** |

#### Why the two symptoms appear

- **Stray teal circle on empty filters:** With `index === -1`, the leaked delegate stays parented to `list.contentItem`. `view.rowsByKey[key]` misses on the empty filtered view and falls back to `{ kind: "network", network: ({ id: "" }) }`, rendering the placeholder avatar with `Theme.providerColor("")`.
- **Overlapping rows with duplicate `OFFLINE` headings:** When `filter` cycles back to `""` (`Everyone`), `view.rowsByKey[key]` matches each leaked delegate's retained `key` again, resurrecting it at its frozen `y` coordinate over the live rows. Because `index === -1`, `prev = index > 0 ? view.rows[index - 1] : null` evaluates to `null`, so `heading` evaluates to `modelData.section` (`"Offline"`) on **every** zombie delegate.

### RC2 Fix (21473bcc)

1. In `shell/qml/FriendsView.qml`, when `filter` changes, reset `rowModel` cleanly (`rowModel.clear()` then append) and reset `list.currentIndex = 0` / `list.positionViewAtBeginning()` instead of running element-by-element `Ui.syncKeys` across disjoint network filters.
2. In `shell/qml/Ui.qml`, harden `Ui.syncKeys()` to coalesce contiguous removals into batched `model.remove(start, count)` calls (and use `model.clear()` when `want.size === 0` or zero keys overlap).
3. Defense-in-depth in the `FriendsView.qml` delegate: add `visible: index >= 0` and guard `heading` with `index >= 0`.

### Evidence

Captured from BC-250 (kept outside git to avoid committing large PNGs; `docs/uat-screens` is not gitignored):

- Overlapping friend entries after filter cycle: `/home/josh/.gemini/antigravity/brain/0213cb29-07b5-4143-a2a0-94ae3288f7fd/scratch/rc2-bc250-bug-now.png`
- Stray teal placeholder avatar on empty filtered view: `/home/josh/.gemini/antigravity/brain/0213cb29-07b5-4143-a2a0-94ae3288f7fd/scratch/rc2-bc250-fc1.png`

---

## RC2-2: `X` filter button hint disappears when Friends filter lands on a network with 0 friends

- **Status:** Fixed (21473bcc)
- **Severity:** Medium
- **Area:** `shell/qml/FriendsView.qml`
- **Baseline:** `v2026.12.30-rc.1` (`a4a2ef85`)

### Observed Symptoms

Filtering Friends (`X`) to a signed-in network with 0 friends (Fluxer, GOG) removes the bottom-right `X Show <next> only` / `Show everyone` button hint completely. Only `"None of your friends are here yet."` is shown, leaving no visual cue that a filter is active or how to exit it (pressing `X` still works).

### Root Cause

`FriendsView.qml:19-21` short-circuits `hints` when `rows.length === 0`:

```qml
readonly property var hints: rows.length === 0 ? (signedOut && !compact ? [{ button: "a", text: qsTr("Sign in") }] : [])
    : [{ button: "a", text: selected && selected.kind === "network" && selected.network.state !== "error" ? qsTr("Sign in") : qsTr("Open") }]
      .concat(ready.length > 1 ? [{ button: "x", text: nextFilterName() }] : [])
```

So whenever a filter matches 0 rows, `{ button: "x", text: nextFilterName() }` is omitted even though `ready.length > 1`.

### RC2 Fix (21473bcc)

1. Always append `{ button: "x", text: nextFilterName() }` whenever `ready.length > 1`, even when `rows.length === 0`.
2. Include the active network name in the empty-state `Notice` (`FriendsView.qml:405`) when `filter !== ""` (e.g., `"None of your %1 friends are here yet."`).

---

## RC2-3: Orphaned game folders, native ports, and Wine/Proton prefixes accumulate after uninstall, cancel, or failed installs

- **Status:** Fixed (4288c1d1)
- **Severity:** High
- **Area:** `daemon/mudosd/providers/xodus.py`, `daemon/mudosd/providers/ports.py`, `daemon/mudosd/providers/steam.py`, `daemon/mudosd/library.py`, `daemon/mudosd/storage.py`
- **Baseline:** `v2026.12.30-rc.1` (`a4a2ef85`)

### Observed Symptoms (BC-250 RC1 Audit)

Over **105 GB** of orphaned game data accumulated on a 1 TB NVMe with only 18 installed games:

- **36.0 GB** of uninstalled/failed Xbox/Xodus folders in `Games/xodus/` (6 games + 6 stub dirs + 4 stale `.xodus-mounts-*` locks).
- **26.0 GB** of orphaned Steam game folders in `Games/steam/steamapps/common/` with no `.acf` manifest (`Crash Bandicoot - N Sane Trilogy`, `Indie Game The Movie`).
- **23.6 GB** across **63** orphaned Steam `compatdata/` Proton prefixes.
- **9.6 GB** across **29** orphaned per-game Wine prefixes in `Games/prefixes/`.
- **9.4 GB** across **26** uninstalled, non-pending native port/recomp folders in `Games/ports/`.
- **3.3 GB** of leftover port/launcher data (`~/.local/share/WiiCompiled`, `~/.cache/tnrp-*`, `~/.paradoxlauncher`).

### Root Cause (verified in daemon source)

1. **`daemon/mudosd/providers/xodus.py:748-770`:** When `xodus-cli streaming` fails, is cancelled, or exits without `.xodus-streaming.msixvc`, `install()` raises `ProviderError` without removing the partial `target` directory (`/home/mudos/Games/xodus/<productId>`).
2. **`daemon/mudosd/providers/steam.py:802-805`, `xodus.py:794-800`, `epic.py:213`, `gog.py:439`, `library.py:1599-1608`:** Steam uninstalls intentionally omit `--delete-prefix` (to protect saves) and non-Steam providers delete only the game directory. Neither `compatdata/<appId>` nor `Games/prefixes/<provider>-<id>` is reclaimed after `saves.after_uninstall()` completes or when an install fails before launch.
3. **`daemon/mudosd/providers/ports.py:1533-1553`:** `uninstall()` returns silently when a port slug is absent from `ports.json`, and cancelled/failed installs or port-data directories (`~/.local/share/<port>`) are not swept on removal.
4. **`daemon/mudosd/storage.py`:** No orphan reconciliation sweep or **Settings → Storage** cleanup action exists for partial downloads, stale mount locks, or unreferenced prefixes.

### RC2 Fix (4288c1d1)

1. Clean up partial `target` directories on failed/cancelled Xodus and port installs (retaining resumable state only while actively queued/paused).
2. After `saves.after_uninstall()` succeeds (or when a prefix has no unsynced saves / the game was never launched), remove the game's `Games/prefixes/<provider>-<id>` and Steam `compatdata/<appId>` (or offer a toggle/storage sweep).
3. Add a safe orphan-reconciliation sweep in `daemon/mudosd/storage.py` (strictly skipping installed, active, and `pending-installs.json` entries) exposed in **Settings → Storage**.

**As built:** *Storage › Clean up leftover files* lists what it found and asks before removing it. It is on the console only, not in Mudos Desktop. A Windows prefix whose saves are not known to be safe elsewhere is kept and counted, and so is a port's data folder with anything in it, since saves live there.

---

## RC2-4: Downloads queue (and Achievements list) scrolls selection offscreen in Liquid theme

- **Status:** Fixed (20715eee)
- **Severity:** High
- **Area:** `shell/qml/DownloadsPage.qml`, `shell/qml/AchievementsPage.qml`, `shell/qml/RowLens.qml`
- **Baseline:** `v2026.12.30-rc.1` (`f17fcf34`)

### Observed Symptoms

When the **Downloads** queue holds more items than fit inside the visible panel in the Liquid theme, pressing D-pad down/up moves the selection (and `RowLens`) past the bottom/top edge of the panel without scrolling the list to keep the selected row in view. The same defect exists on **Achievements**.

### Root Cause

Both `ListView`s disable Qt Quick's automatic scroll-to-current-item behavior when using `RowLens`:

- `shell/qml/DownloadsPage.qml:71-74`:
  ```qml
  readonly property bool flowing: Theme.gel.material === "liquid"
  highlightFollowsCurrentItem: !flowing
  highlight: flowing ? rowLens : null
  Component { id: rowLens; RowLens { view: list } }
  ```
- `shell/qml/AchievementsPage.qml:91-94`: identical pattern.

Unlike `FriendsView.qml` (which sets `preferredHighlightBegin` / `preferredHighlightEnd` and `highlightRangeMode: ListView.ApplyRange`) or `MenuList.qml` (which calls `positionViewAtIndex` / `reveal()` on `onCurrentIndexChanged`), neither page configures highlight range clamping or scrolls in `onCurrentIndexChanged`. With `highlightFollowsCurrentItem: false` and `keyNavigationEnabled: true`, `currentIndex` advances offscreen while `contentY` stays frozen.

### RC2 Fix (20715eee)

1. Add `preferredHighlightBegin` / `preferredHighlightEnd` + `highlightRangeMode: ListView.ApplyRange` (or explicit `positionViewAtIndex(currentIndex, ListView.Contain)` in `onCurrentIndexChanged`, preserving scroll on in-place progress updates) to `shell/qml/DownloadsPage.qml` and `shell/qml/AchievementsPage.qml`.
2. Audit all other `ListView`s setting `highlightFollowsCurrentItem: false` (e.g. any other `RowLens` consumer) to ensure selection never leaves the viewport.

**As built:** the test for it could fail on a busy machine; it waits for the list to come to rest since c2cf1fae.

---

## RC2-5: Port installs reject multi-file RomM folders (e.g. MK8DX) without explaining why

- **Status:** Fixed (b83bed49)
- **Severity:** High
- **Area:** `daemon/mudosd/providers/ports.py`
- **Baseline:** `v2026.12.30-rc.1` (`f17fcf34`)

### Observed Symptoms (BC-250)

Installing **Racing 8 DX Recomp** (`ports:mario-kart-8-deluxe-racing-8-dx-recomp`, `v0.2.9`) on BC-250 failed with:

> `Racing 8 DX Recomp v0.2.9 — Setting up the game: Needs Mario Kart 8 Deluxe: send it from your phone (the Store shows a link), or add it to RomM.`

However, **Mario Kart 8 Deluxe** *is* present on the connected RomM server (`id: 366`, `platform: "switch"`, `file: "Mario Kart 8"`, `folder: true`, `12,067,292,358` bytes). The error gives no indication that the game was found in RomM and rejected.

### Root Cause (verified in daemon source)

1. **`daemon/mudosd/providers/ports.py:335-355` (`_romm_match()`):**
   ```python
   sheets = {"cue", "gdi"} & {e.lower() for e in setup.get("extensions") or []}
   candidates = [r for r in index if r["platform"] in slugs
                 and (_right_kind(setup, r["file"]) or ((sheets or allow_send) and r.get("folder")))]
   ```
   When `_provide()` calls `self.romm_match(entry, setup, romm.rom_index())` (`ports.py:1394`), `allow_send` defaults to `False`. Because Racing 8 DX Recomp's `game` setup expects `extensions: ["nsp"]`, `sheets` is empty, so RomM entries stored as `folder: true` are silently dropped from `candidates` and `_romm_match()` returns `None`.
2. **`daemon/mudosd/providers/ports.py:1395-1397` (`_provide()`):**
   Whenever `romm_match()` returns `None`, `_provide()` always raises the same generic `"Needs <label>: send it from your phone (the Store shows a link), or add it to RomM."` error — hiding whether the game was absent from RomM, stored as a multi-file folder, had the wrong file extension, or failed SHA-1/CRC32 matching (another revision/region).

### RC2 Fix (b83bed49)

1. Update `_romm_match()` (and the download/unpack path if needed) so multi-file RomM folders are accepted when they match a title on the target platform and can contain the required extension(s) (not only `cue`/`gdi` disc sheets or `allow_send`).
2. Have `_romm_match()` (or a companion diagnostic helper) report *why* RomM matching failed (not connected vs. not found vs. folder/multi-file mismatch vs. wrong extension vs. checksum/revision mismatch), and surface that reason in the `ProviderError` raised by `_provide()`.

---

## RC2-6: Failed installs look like completion and lose `/tmp/mudos-install.log` on reboot

- **Status:** Fixed (5f7c73df)
- **Severity:** Medium
- **Area:** `builds/common/mudos-installer-ui`, `builds/common/mudos-live-installer`
- **Baseline:** `v2026.12.30-rc.1` (`fc161f25`)
- **Discord:** https://discord.com/channels/1585910682686070857/1588015354507034727

### Observed Symptoms

During RC1 testing on BC-250 (`mircoho`), when `install.sh` failed mid-install, Screen 4 stayed at ~80–90% progress with muted error styling and only `Back to Drive Selection` (no reboot or shut-down button). The tester mistook it for a completed install with a missing reboot button, backed out to page 1 to power off, and booted into a half-installed Arch TTY. Because `keep_log()` only runs after a successful install, `/tmp/mudos-install.log` was lost on reboot instead of being preserved on `/mnt/var/log/mudos-install.log`.

### Root Cause

1. **`builds/common/mudos-installer-ui:1619-1628` (`_finish_install(ok=False)`):** mutates `inst_stage` / `inst_detail` in place on Screen 4 without an unmistakable error banner/icon or direct power/log actions, leaving the partially filled progress bar visible.
2. **`builds/common/mudos-live-installer:934, 1160-1165`:** `keep_log()` is only called at the end of `install_system()`; the `except BaseException:` block immediately calls `release_target()` (`umount -R /mnt`) without saving `/tmp/mudos-install.log` to `/mnt/var/log/mudos-install.log` first.

### RC2 Fix (5f7c73df)

1. Make the failure state visually unmistakable (red alert icon/heading, explicit `"Installation did not finish — Mudos is not installed yet"` copy, prominent error line + scrollable log, and direct **Try Again** / **Shut Down** buttons).
2. Write `/mnt/var/log/mudos-install.log` (via a `keep_failed_log()` helper that does **not** mark the install finished for `dualboot.finished_install`) *before* calling `release_target()` whenever `/mnt/var/log` is mounted.

**As built:** `dualboot.finished_install` went by the log's name alone, so a kept log now ends in "install did not finish", and a log that ends so does not count as a finished install.

---

## RC2-7: BC-250 CU unlock hardcodes `0x07` stock mask, enabling defective WGPs on some boards

- **Status:** Fixed (969ce4d9)
- **Severity:** High
- **Area:** `daemon/mudosd/hardware/bc250.py`, `builds/bc250/bc250-cu-apply`, `shell/qml/HardwarePage.qml`
- **Baseline:** `v2026.12.30-rc.1` (`fc161f25`)
- **Discord:** https://discord.com/channels/1585910682686070857/1588019655212269588

### Observed Symptoms

During Guided Tuning on a real BC-250 (`mircoho`), the **stock 24 CUs** baseline check (`memtest_vulkan`) panicked the GPU. Different BC-250 dies have different factory-harvested (defective) WGPs fused off — the 3 good WGPs per shader array are not always bits 0–2 (`0x07`). Even `linux-cachyos-bc250`'s `modinfo amdgpu` example uses `bc250_cc_wgp_mask: 0x1d,0x1f,0x0f,0x1f` (WGP 1 defective; WGPs 0, 2, 3, 4 good).

### Root Cause (verified in source)

1. **`daemon/mudosd/hardware/bc250.py:65-72, 671`:** hardcodes `CU_LADDER[0]` to `(24, "0x07,0x07,0x07,0x07")` and calls `bc250-cu-apply:0x07,0x07,0x07,0x07` even during the Step 0 stock baseline check.
2. **`builds/bc250/bc250-cu-apply:45, 63, 114-125`:** clears `mmCC_GC_SHADER_ARRAY_CONFIG = 0` (wiping the board's factory harvest mask) and writes hardcoded `0x07` to `mmSPI_PG_ENABLE_STATIC_WGP_MASK` in every shader array — turning off a good WGP and turning on a factory-defective one on boards whose good WGPs aren't bits 0–2. Line 63 also rejects valid custom masks like `0x1d` because `STOCK` is hardcoded to `0x07`.

### RC2 Fix (969ce4d9)

1. Run the stock baseline check unmodified without calling `bc250-cu-apply`.
2. Read each shader array's true factory WGP harvest mask before clearing `mmCC_GC_SHADER_ARRAY_CONFIG`.
3. Probe spare WGPs individually/per-array on top of the board's real factory mask (skipping defective WGPs cleanly instead of falling back to 24 CUs).
4. Remove the hardcoded `m & 0x07 != 0x07` restriction in `bc250-cu-apply` and expose an optional per-WGP enable/disable table in **Settings › BC-250 Hardware**.

**As built:** the per-WGP choice is *BC-250 hardware › Choose graphics cores* (`shell/qml/Bc250CoresPage.qml`; there is no `HardwarePage.qml`). A WGP the console hung on is left out of the next run. The factory's masks come from bits 16 and up of `mmCC_GC_SHADER_ARRAY_CONFIG` and are kept in `/var/lib/mudos/bc250-factory-wgp.json`. **Not yet run on a real BC-250:** check first that `bc250-cu-apply --factory` gives a plausible mask after a full power-off, on a board other than `0x07` if there is one.

---

## Feature Requests

### FR-1: Trigger KytyPS5-Native menu directly from Guide › Game settings

- **Status:** Built on `dev` (6f3ea755), not tried on a console
- **Area:** `shell/qml/GuideOverlay.qml`, `daemon/mudosd/emulator_settings.py`, `daemon/mudosd/providers/kyty_ps5.py`
- **Discord:** https://discord.com/channels/1585910682686070857/1587984627811754036
- **Summary:** Because `daemon/mudosd/sdl_pads.py` strips the `Guide` button from KytyPS5-Native's SDL mapping (preventing both overlays from opening at once), Kyty's in-game menu is only accessible via the non-obvious `Share + Options` (`Back + Start`) combo. Add an **Open Kyty menu** action inside **Guide → Game settings** while a `kyty_ps5` game is running to close Mudos's Guide and trigger Kyty's native in-game menu cleanly.

### FR-2: Use SteamGridDB square icons for game toasts and small thumbnails

- **Status:** Built (RC3): square icons are fetched, used in Blades' lists and game notices, and can be changed on the Artwork page
- **Area:** `daemon/mudosd/metadata.py`, `shell/qml/Toasts.qml`, `shell/qml/Main.qml`
- **Discord:** https://discord.com/channels/1585910682686070857/1587986677895536903
- **Summary:** Game-related toasts (e.g. `"is ready to play"` in `Main.qml:1555` / `Toasts.qml`) and other small thumbnail slots currently display portrait `cover` art, which crops poorly at square sizes. `daemon/mudosd/metadata.py:66-68` already defines `SGDB_PATHS["icon"] = "icons"` and `SGDB_QUERY["icon"] = "types=static"` — add `"icon"` to `ART_KINDS`, persist/expose it with fallback to `cover`, and prefer square icons in `Toasts.qml` and other compact game-image slots.

### FR-3: Keyboard & mouse detection and dismissible "No controller connected" overlay

- **Status:** Built on `dev` (6f3ea755), not tried on a console
- **Area:** `shell/qml/NoControllerOverlay.qml`, `shell/qml/Main.qml`
- **Discord:** https://discord.com/channels/1585910682686070857/1588015356126175375
- **Summary:** During first-boot onboarding, testers who want to use a keyboard & mouse are blocked by the full-screen **No controller connected** overlay. `shell/qml/NoControllerOverlay.qml:98-105` already has an undocumented `Esc`/`Backspace` (`Buttons.b`) escape hatch — detect attached keyboard/mouse devices, show an explicit on-screen hint when KB/M is present, allow dismissing cleanly on keypress or click, and optionally auto-hide or remember a Settings preference to suppress the prompt when KB/M is connected (while keeping controller auto-pairing as the default experience).
- **Addendum (keyboard tab switching & Steam Controller 2):** Also expose keyboard tab-switching aliases (e.g. `F15`/`F16` aliases in `Buttons.qml` and `Buttons.is()` in Home layouts) for users navigating with a keyboard or Lizard Mode input. For **Steam Controller 2** (*Triton* / *Ibex*; public VID/PIDs `28de:1302` wired USB, `28de:1303` Bluetooth LE, `28de:1304` 2.4 GHz Puck dongle), testers confirmed holding **Start** switches out of Lizard Mode into Gamepad mode and LB/RB tab switching works out of the box.

### FR-4: Replace standalone `lsfg-vk` frame generation with MAKO (with optional `lsfg-vk` wiring)

- **Status:** Planned
- **Area:** `daemon/mudosd/framegen.py`, `shell/qml/GuideOverlay.qml`, `shell/qml/SystemTab.qml`
- **Discord:** https://discord.com/channels/1585910682686070857/1588026265779048499
- **Summary:** Swap the current standalone `lsfg-vk` frame-generation integration for a more comprehensive **MAKO** Vulkan layer build, with optional `lsfg-vk` wiring kept inside it.

### FR-5: BC-250 Hardware — Visual 4×5 WGP grid, factory CU map & live test-before-save

- **Status:** Built on `dev` (6f3ea755): the grid, live test and custom set came with RC3; the presets since
- **Area:** `shell/qml/Bc250CoresPage.qml`, `daemon/mudosd/hardware/bc250.py`, `builds/bc250/bc250-cu-apply`
- **Discord:** https://discord.com/channels/1585910682686070857/1588028146572329141
- **Summary:** Post-RC2 upgrade building on `RC2-7` using `WinnieLV/bc250-cu-live-manager`'s UX as a blueprint (native MIT implementation — we do not bundle the upstream bash script because it has no licence): (1) show the board's real `amdgpu` factory topology with per-WGP live state (`D+` factory-active, `S+` unlocked spare, `D!` disabled factory, `--` off), (2) render an interactive 4×5 WGP grid (`SE0.SH0`..`SE1.SH1` × `WGP0`..`WGP4` = `CU0–1`..`CU8–9`) with a live `Active & routed: X / 40 CUs` readout and **Factory 24 CUs** / **Full 40 CUs** / **Custom** presets, and (3) separate temporary **Test live** (with confirmation/revert) from **Save for boot** (`/etc/bc250-cu-live-manager.conf`).

### FR-6: Expose a built-in web browser

- **Status:** Built on `dev`, not tried on a console. Decided since: pages and store sign-ins share one profile
- **Area:** `shell/qml/WebSignIn.qml`, `shell/qml/SystemTab.qml`, new browser page QML
- **Discord:** https://discord.com/channels/1585910682686070857/1588043070518333440
- **Summary:** Expose a general-purpose console web browser reusing `WebSignIn.qml`'s controller-friendly `QtWebEngine` surface (D-pad spatial navigation, `X` virtual pointer + right-stick scroll, on-screen keyboard on text fields) with its own isolated `WebEngineProfile` (separate from store OAuth/SSO credentials), an address/search bar, Back/Forward/Reload controls, basic bookmarks/quick links, and optional download handoff into Mudos's file manager / manual-install flow.

### FR-7: Mudos Desktop expansion with Steam-style Big Picture Mode

- **Status:** Planned
- **Area:** `desktop/mudos_desktop/`, `daemon/mudosd/__main__.py`, `shell/qml/Main.qml`, `shell/qml/SystemTab.qml`
- **Discord:** https://discord.com/channels/1585910682686070857/1588616359087050843
- **Summary:** Expand Mudos Desktop into a full desktop gaming hub with a Steam-style **Big Picture Mode**, reusing `mudosd --mode desktop` (`mudos-desktop.sock`) and `mudos-shell` fullscreen (or optionally inside `gamescope`) to carry over the core controller-first experience (unified multi-store library, themes, mods, cloud saves, achievements/RetroAchievements, friends, controller profiles) while abstracting/gating out OS/appliance-only controls behind `mode === "desktop"` (OS updates, factory reset, remote SSH/admin, Wi-Fi/Bluetooth system management, BC-250/handheld hardware tuning, and power-off/reboot replaced with **Exit Big Picture** / **Quit Mudos**).

### FR-8: Hide adult games from the store by default

- **Status:** Built on `dev` (6f3ea755), not tried on a console
- **Area:** `daemon/mudosd/store.py`, Settings
- **Discord:** https://discord.com/channels/1585910682686070857/1588715307768479764
- **Summary:** The store's shelves show Steam's lists unfiltered (`_steam_featured` in `store.py`), so adult-only games appear in **New releases**. Hide them from shelves and search by default, with a setting to show them; games already owned stay in the library. Not checked yet: which field marks them. Steam's content descriptors are the likely one, and GOG and Epic need their own answer.
