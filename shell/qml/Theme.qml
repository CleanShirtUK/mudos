pragma Singleton
import QtQuick
import QtCore

// One place for every colour, size and duration. Layout is authored at 1920x1080.
//
// The look: dark, colour-rich glass. Surfaces are frosted glass with a bright
// rim (Liquid Glass); what you act on, the focus above all, is glossy "gel"
// in the console's flavour (Aqua). Flavours are the iMac G3's fruit colours.
QtObject {
    // ---- flavour: the player's colour, chosen in System › Appearance ----------
    readonly property var flavours: [
        { id: "bondi", name: "Bondi Blue", color: "#00a4c7" },
        { id: "blueberry", name: "Blueberry", color: "#2c6fe0" },
        { id: "grape", name: "Grape", color: "#8b4fd6" },
        { id: "strawberry", name: "Strawberry", color: "#ea4a7f" },
        { id: "tangerine", name: "Tangerine", color: "#ff8a24" },
        { id: "lime", name: "Lime", color: "#6cc63a" },
    ]
    property Settings store: Settings { category: "appearance"; property string flavour: "bondi" }
    property string flavour: store.flavour
    onFlavourChanged: store.flavour = flavour
    function fade(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
    function flavourColor(id) { const f = flavours.find(x => x.id === id); return f ? f.color : flavours[0].color }
    readonly property color accent: flavourColor(flavour)
    // A second, neighbouring fruit for the background glow: colour, not monotone.
    readonly property color accent2: {
        const i = Math.max(0, flavours.findIndex(x => x.id === flavour))
        return flavours[(i + 2) % flavours.length].color
    }

    // ---- base: near-black, leaning towards the flavour ------------------------
    readonly property color background: Qt.tint("#07090f", fade(accent, 0.06))
    readonly property color backgroundRaised: Qt.tint("#10141d", fade(accent, 0.08))
    readonly property color surface: Qt.tint("#171d29", fade(accent, 0.10))
    readonly property color surfaceHigh: Qt.tint("#212a39", fade(accent, 0.14))
    readonly property color line: "#2b3647"
    readonly property color text: "#f2f5fa"
    readonly property color textDim: "#a3afc0"
    readonly property color textFaint: "#6a7890"
    readonly property color accentText: "#ffffff"
    readonly property color good: "#5ad88f"
    readonly property color warn: "#ffbf47"
    readonly property color bad: "#ff6b7a"
    readonly property color scrim: "#c005070b"

    // ---- glass ------------------------------------------------------------------
    readonly property color glass: Qt.rgba(0.11, 0.13, 0.18, 0.72)       // legible over anything
    readonly property color glassLight: Qt.rgba(1, 1, 1, 0.06)           // over our own backdrop
    readonly property color glassRim: Qt.rgba(1, 1, 1, 0.16)
    readonly property color glassShine: Qt.rgba(1, 1, 1, 0.10)

    readonly property string font: "Inter"
    readonly property int textSmall: 22
    readonly property int textBody: 26
    readonly property int textLarge: 34
    readonly property int textTitle: 48
    readonly property int textHero: 72

    readonly property int margin: 96          // TV-safe horizontal margin
    readonly property int gap: 24
    readonly property int radius: 16
    readonly property int radiusLarge: 28
    readonly property int focusWidth: 4

    readonly property int fast: 120
    readonly property int normal: 200
    readonly property int pulse: 1400         // the focus "breathes", like Aqua's default button

    function providerName(id) {
        return ({ steam: "Steam", epic: "Epic Games", gog: "GOG", ports: "Ports & Free Games",
                  emulation: "Retro Systems" })[id] || id
    }
    // Where a game comes from, as the player thinks of it.
    function sourceName(game) {
        return (game && game.source) || providerName((game && game.provider) || "")
    }
    // Placeholder tiles: each source its own fruit.
    function providerColor(id) {
        return ({ steam: "#2c6fe0", epic: "#5b6577", gog: "#8b4fd6", ports: "#4f9e2b",
                  emulation: "#e8731c", romm: "#ea4a7f" })[id] || "#00a4c7"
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
