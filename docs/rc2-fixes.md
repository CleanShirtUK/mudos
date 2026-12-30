# RC2 Fix List

Bugs and regressions found against **`v2026.12.30-rc.1`** (`a4a2ef85`) to fix in RC2. Nothing in this log is patched yet on `dev`.

| ID | Summary | Severity | Area | Status |
|---|---|---|---|---|
| [RC2-1](#rc2-1-overlapping-friend-entries-after-cycling-friends-network-filter-x) | Overlapping friend entries after cycling Friends network filter (`X`) | High | `shell/qml/FriendsView.qml`, `shell/qml/Ui.qml` | Open |
| [RC2-2](#rc2-2-x-filter-button-hint-disappears-when-friends-filter-lands-on-a-network-with-0-friends) | `X` filter button hint disappears when Friends filter lands on a network with 0 friends | Medium | `shell/qml/FriendsView.qml` | Open |

---

## RC2-1: Overlapping friend entries after cycling Friends network filter (`X`)

- **Status:** Open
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

### Planned RC2 Fix (not yet applied)

1. In `shell/qml/FriendsView.qml`, when `filter` changes, reset `rowModel` cleanly (`rowModel.clear()` then append) and reset `list.currentIndex = 0` / `list.positionViewAtBeginning()` instead of running element-by-element `Ui.syncKeys` across disjoint network filters.
2. In `shell/qml/Ui.qml`, harden `Ui.syncKeys()` to coalesce contiguous removals into batched `model.remove(start, count)` calls (and use `model.clear()` when `want.size === 0` or zero keys overlap).
3. Defense-in-depth in the `FriendsView.qml` delegate: add `visible: index >= 0` and guard `heading` with `index >= 0`.

### Evidence

Captured from BC-250 (kept outside git to avoid committing large PNGs; `docs/uat-screens` is not gitignored):

- Overlapping friend entries after filter cycle: `/home/josh/.gemini/antigravity/brain/0213cb29-07b5-4143-a2a0-94ae3288f7fd/scratch/rc2-bc250-bug-now.png`
- Stray teal placeholder avatar on empty filtered view: `/home/josh/.gemini/antigravity/brain/0213cb29-07b5-4143-a2a0-94ae3288f7fd/scratch/rc2-bc250-fc1.png`

---

## RC2-2: `X` filter button hint disappears when Friends filter lands on a network with 0 friends

- **Status:** Open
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

### Planned RC2 Fix (not yet applied)

1. Always append `{ button: "x", text: nextFilterName() }` whenever `ready.length > 1`, even when `rows.length === 0`.
2. Include the active network name in the empty-state `Notice` (`FriendsView.qml:405`) when `filter !== ""` (e.g., `"None of your %1 friends are here yet."`).
