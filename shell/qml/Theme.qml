pragma Singleton
import QtQuick

// One place for every colour, size and duration. Layout is authored at 1920x1080.
QtObject {
    readonly property color background: "#0b0e14"
    readonly property color backgroundRaised: "#121721"
    readonly property color surface: "#18202c"
    readonly property color surfaceHigh: "#222c3b"
    readonly property color line: "#2b3647"
    readonly property color text: "#eef2f8"
    readonly property color textDim: "#9aa7b8"
    readonly property color textFaint: "#627085"
    readonly property color accent: "#5aa9ff"
    readonly property color accentText: "#06121f"
    readonly property color good: "#4fd18b"
    readonly property color warn: "#ffbf47"
    readonly property color bad: "#ff6b6b"
    readonly property color scrim: "#cc05070b"

    readonly property string font: "Inter"
    readonly property int textSmall: 22
    readonly property int textBody: 26
    readonly property int textLarge: 34
    readonly property int textTitle: 48
    readonly property int textHero: 72

    readonly property int margin: 96          // TV-safe horizontal margin
    readonly property int gap: 24
    readonly property int radius: 14
    readonly property int focusWidth: 4

    readonly property int fast: 120
    readonly property int normal: 200

    function providerName(id) {
        return ({ steam: "Steam", epic: "Epic Games", gog: "GOG", ports: "Ports & Free Games",
                  emulation: "Retro Systems" })[id] || id
    }
    // Where a game comes from, as the player thinks of it.
    function sourceName(game) {
        return (game && game.source) || providerName((game && game.provider) || "")
    }
    function providerColor(id) {
        return ({ steam: "#1b2838", epic: "#2a2a2a", gog: "#5c2a86", ports: "#1f4f3a",
                  emulation: "#5a2f1f" })[id] || surfaceHigh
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
