pragma Singleton
import QtQuick
import Mudos

// Where games come from, as lists every layout shows its own way (chips,
// folders, shelves, pages). Read inside a binding: they follow the library.
//
// The order everywhere: the PC stores first (Steam, Epic, GOG, Flatpak: the
// order the daemon lists them), then the emulated systems, newest first by
// when the system was first launched (Switch before PS2), whether the games
// come from RomM or are on the console already.
QtObject {
    function newestFirst(a, b) {
        return (b.released || "").localeCompare(a.released || "") || a.name.localeCompare(b.name)
    }
    // PC ports are not a source of games: each is a way to play one (Store,
    // and the game's own page).
    function isStore(p) { return p.kind === "store" && p.id !== "romm" && p.id !== "ports" }

    // Installed games by source: all, each PC store, then one per system.
    // Only sources with something installed. [{id, platform, name}]
    function library() {
        Backend.games.revision
        const counts = Backend.games.installedCounts()
        const list = [{ id: "", platform: "", name: "All" }]
        const systems = {}
        for (const p of Backend.providers) {
            if (isStore(p) && counts["provider:" + p.id])
                list.push({ id: p.id, platform: "", name: p.name })
            for (const pl of p.platforms || [])
                if (counts["platform:" + pl.id]) systems[pl.id] = systems[pl.id] || pl
        }
        Object.values(systems).sort(newestFirst)
            .forEach(pl => list.push({ id: "", platform: pl.id, name: pl.name }))
        return list
    }

    // What can be installed: a shelf per PC store, then one per system and
    // source (RomM's, then what is on the console without its emulator).
    // A ROM source not signed in is one shelf, after the stores.
    // [{provider, platform, first}]
    // Stores with something left to install, as "provider:<id>" keys. A
    // string, so shelves rebuild only when the set changes, not on every
    // library update (which would reset Available's focus).
    readonly property string storesWithGames: {
        Backend.games.revision
        return Object.keys(Backend.games.availableCounts())
            .filter(k => k.startsWith("provider:")).sort().join(",")
    }
    function available() {
        const left = storesWithGames.split(",")
        const list = [], perSystem = []
        for (const p of Backend.providers) {
            if (isStore(p)) {
                // OBS-07: a store with everything installed has no shelf,
                // like a system with nothing left (below). Signed out,
                // unavailable, updating or failing stores keep theirs: it
                // carries the action that fixes it.
                const settled = p.available && !(p.needsAccount && !p.account) && !p.refreshing && !p.error
                if (settled && !left.includes("provider:" + p.id)) continue
                list.push({ provider: p, platform: null, first: true })
                continue
            }
            const platforms = p.platforms || []
            if (p.needsAccount && !p.account || !platforms.length) {
                if (p.needsAccount) list.push({ provider: p, platform: null, first: true })
                continue
            }
            // A system with nothing left to install has no shelf (B19: PS5,
            // its one game installed); it is back when a new game appears.
            // ROMs on the console are installed once their emulator is.
            platforms.filter(pl => pl.games > pl.installed)
                .forEach(pl => perSystem.push({ provider: p, platform: pl }))
        }
        perSystem.sort((a, b) => newestFirst(a.platform, b.platform))
        perSystem.forEach((s, i) => list.push(Object.assign(s, { first: i === 0 })))
        return list
    }
    // Available as chips, like the Library's: all, each PC store with
    // something to install (or something to fix: signed out, failing,
    // updating, not available), each ROM source not signed in, then one per
    // system with games left to install, newest first. [{id, platform, name, provider?}]
    function availableChips() {
        const left = storesWithGames.split(",")
        const list = [{ id: "", platform: "", name: "All" }]
        const systems = {}
        for (const p of Backend.providers) {
            if (isStore(p)) {
                const settled = p.available && !(p.needsAccount && !p.account) && !p.refreshing && !p.error
                if (settled && !left.includes("provider:" + p.id)) continue
                list.push({ id: p.id, platform: "", name: p.name, provider: p })
                continue
            }
            if (p.needsAccount && !p.account) {
                list.push({ id: p.id, platform: "", name: p.name, provider: p })
                continue
            }
            for (const pl of p.platforms || [])
                if (pl.games > pl.installed) systems[pl.id] = systems[pl.id] || pl
        }
        Object.values(systems).sort(newestFirst)
            .forEach(pl => list.push({ id: "", platform: pl.id, name: pl.name }))
        return list
    }
    // A shelf's name, as Available titles it.
    function shelfName(shelf) {
        return shelf.platform ? shelf.platform.name : shelf.provider.name
    }
}
