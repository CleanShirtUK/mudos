import QtQuick
import Mudos

// Every game, by source: all, each store, one chip per emulated system (local
// ROMs and ROM libraries such as RomM together), then the rest (ports).
GameBrowser {
    id: tab
    settingsKey: "library"
    chips: {
        const list = [{ id: "", platform: "", name: "All" }]
        const systems = {}
        for (const p of Backend.providers) {
            if (p.kind === "store" && p.id !== "romm") list.push({ id: p.id, platform: "", name: p.name })
            for (const pl of p.platforms || [])
                systems[pl.id] = systems[pl.id] || pl.name
        }
        Object.keys(systems).sort((a, b) => systems[a].localeCompare(systems[b]))
            .forEach(id => list.push({ id: "", platform: id, name: systems[id] }))
        for (const p of Backend.providers)
            if (p.kind !== "store" && p.kind !== "system") list.push({ id: p.id, platform: "", name: p.name })
        return list
    }
}
