import QtQuick
import Mudos

// What is on the console, ready to play, by source: all, each store, one chip
// per emulated system (local ROMs and ROM libraries such as RomM together),
// then ports by kind (recompilations, PC ports, free games). Only sources
// with something installed get a chip.
GameBrowser {
    id: tab
    settingsKey: "library"
    chips: {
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
        // Ports by kind: recompilations, PC ports, free games.
        const kinds = Backend.games.kindCounts()
        for (const k of Format.portKinds)
            if (kinds[k] && kinds[k].installed)
                list.push({ id: "ports", platform: "", kind: k, name: Format.kindName(k) })
        for (const p of Backend.providers)
            if (p.kind !== "store" && p.kind !== "system" && p.id !== "ports" && counts["provider:" + p.id])
                list.push({ id: p.id, platform: "", name: p.name })
        return list
    }
}
