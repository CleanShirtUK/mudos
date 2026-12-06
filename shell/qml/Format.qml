pragma Singleton
import QtQuick

// How things are said: store names, sizes, durations, dates. Nothing here is
// about the look (that is Theme), so themes never need to touch it.
QtObject {
    function providerName(id) {
        return ({ steam: "Steam", epic: "Epic Games", gog: "GOG", ports: "Ports & Free Games",
                  emulation: "Retro Systems" })[id] || id
    }
    // Ports & free games, by kind, in the order they are listed.
    readonly property var portKinds: ["recomp", "port", "game"]
    function kindName(kind) {
        return ({ recomp: "Recompilations", port: "PC Ports", game: "Free Games" })[kind] || kind
    }
    // Where a game comes from, as the player thinks of it.
    function sourceName(game) {
        if (game && game.kind) return ({ recomp: "Recompilation", port: "PC port", game: "Free game" })[game.kind] || ""
        return (game && game.source) || providerName((game && game.provider) || "")
    }
    function bytes(n) {
        if (!n || n <= 0) return ""
        const units = ["B", "KB", "MB", "GB", "TB"]
        let i = 0
        while (n >= 1024 && i < units.length - 1) { n /= 1024; i++ }
        return (n >= 10 || i === 0 ? Math.round(n) : n.toFixed(1)) + " " + units[i]
    }
    function duration(seconds) {
        if (!seconds || seconds < 60) return ""
        const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60)
        return h > 0 ? h + " h " + m + " min" : m + " min"
    }
    // Lower case: it always follows "Played".
    function ago(epoch) {
        if (!epoch) return ""
        const s = Date.now() / 1000 - epoch
        if (s < 3600) return "just now"
        if (s < 86400) return Math.floor(s / 3600) + " h ago"
        if (s < 86400 * 2) return "yesterday"
        if (s < 86400 * 30) return Math.floor(s / 86400) + " days ago"
        return new Date(epoch * 1000).toLocaleDateString(Qt.locale(), Locale.ShortFormat)
    }
}
