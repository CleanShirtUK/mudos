pragma Singleton
import QtQuick
import Mudos

// Where games come from, as lists every layout shows its own way (chips,
// folders, shelves, pages). Read inside a binding: they follow the library.
QtObject {
    // Installed games by source: all, each store, one per emulated system
    // (local ROMs and ROM libraries such as RomM together), then ports by kind.
    // Only sources with something installed. [{id, platform, kind?, name}]
    function library() {
        Backend.games.revision
        const counts = Backend.games.installedCounts()
        const list = [{ id: "", platform: "", name: "All" }]
        const systems = {}
        for (const p of Backend.providers) {
            if (p.kind === "store" && p.id !== "romm" && counts["provider:" + p.id])
                list.push({ id: p.id, platform: "", name: p.name })
            for (const pl of p.platforms || [])
                if (counts["platform:" + pl.id]) systems[pl.id] = systems[pl.id] || pl.name
        }
        Object.keys(systems).sort((a, b) => systems[a].localeCompare(systems[b]))
            .forEach(id => list.push({ id: "", platform: id, name: systems[id] }))
        const kinds = Backend.games.kindCounts()
        for (const k of Format.portKinds)
            if (kinds[k] && kinds[k].installed)
                list.push({ id: "ports", platform: "", kind: k, name: Format.kindName(k) })
        for (const p of Backend.providers)
            if (p.kind !== "store" && p.kind !== "system" && p.id !== "ports" && counts["provider:" + p.id])
                list.push({ id: p.id, platform: "", name: p.name })
        return list
    }

    // What can be installed, one shelf per provider; a ROM library (RomM)
    // one per system, ports one per kind. [{provider, platform, kind?, first}]
    function available() {
        const list = []
        for (const p of Backend.providers) {
            if (p.id === "ports") {
                Format.portKinds.forEach((k, i) => list.push({ provider: p, platform: null, kind: k, first: i === 0 }))
                continue
            }
            const perSystem = p.id === "romm" && p.account && (p.platforms || []).length
            if (!perSystem) { list.push({ provider: p, platform: null, first: true }); continue }
            p.platforms.forEach((pl, i) => list.push({ provider: p, platform: pl, first: i === 0 }))
        }
        return list
    }
    // A shelf's name, as Available titles it.
    function shelfName(shelf) {
        return shelf.kind ? Format.kindName(shelf.kind)
             : shelf.platform ? shelf.platform.name : shelf.provider.name
    }
}
