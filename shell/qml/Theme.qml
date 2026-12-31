pragma Singleton
import QtQuick
import QtCore
import Mudos

// The look, as named properties. Every value comes from the current theme
// (Themes.tokens: the base theme, aqua-glass, with the chosen theme's values
// laid over it); screens and components read only these, never literals.
// See docs/themes/README.md for what a theme can set.
//
// Materials are drawn in one place each: Glass (surfaces), Gel (selection),
// FocusRing (focus), Backdrop (background), GameArt (placeholder tiles).
QtObject {
    id: theme
    readonly property var t: Themes.tokens
    readonly property var c: t.colors

    // ---- flavour: the theme's accent colours, the player picks one --------------
    readonly property var flavours: t.flavours
    property Settings store: Settings { category: "appearance"; property string flavour: "" }
    property string flavour: store.flavour
    onFlavourChanged: store.flavour = flavour
    readonly property var currentFlavour: flavours.find(x => x.id === flavour)
                                          || flavours.find(x => x.id === t.defaultFlavour)
                                          // "month": the flavours are the months, this one the default
                                          || (t.defaultFlavour === "month" && flavours.length === 12 ? flavours[new Date().getMonth()] : null)
                                          || flavours[0]
    readonly property color accent: currentFlavour.color
    // Dynamic harmonious colour palette derived from the chosen Appearance core colour (#26).
    function _wrapHue(h) { let x = h % 1.0; return x < 0 ? x + 1.0 : x }
    readonly property real _hue: accent.hslHue >= 0 ? accent.hslHue : 0.08
    readonly property real _sat: Math.max(0.58, accent.hslSaturation)
    readonly property color palettePrimary: Qt.hsla(_hue, Math.min(0.95, _sat), Math.max(0.48, Math.min(0.64, accent.hslLightness)), 1.0)
    readonly property color paletteAnalogous: Qt.hsla(_wrapHue(_hue + 0.075), Math.min(0.95, _sat * 0.96), 0.62, 1.0)
    readonly property color paletteComplementary: Qt.hsla(_wrapHue(_hue - 0.085), Math.min(0.92, _sat * 0.92), 0.50, 1.0)
    readonly property color paletteHighlight: Qt.hsla(_hue, Math.min(0.85, _sat * 0.72), 0.86, 1.0)
    readonly property color paletteDeep: Qt.hsla(_hue, Math.min(0.62, _sat * 0.55), 0.055, 1.0)
    readonly property color lineHighContrast: Qt.hsla(_hue, Math.min(0.90, _sat * 0.88), 0.78, 0.92)
    // The accent as words. A theme whose panels are themselves strongly
    // coloured names another colour: the accent cannot be read on them.
    readonly property color accentText: c.accentText || accent
    // Words on a fill of this colour (a badge): dark on a bright one.
    function on(col) {
        const lin = v => v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)
        return 0.2126 * lin(col.r) + 0.7152 * lin(col.g) + 0.0722 * lin(col.b) > 0.22 ? "#0d1216" : "#ffffff"
    }
    // Secondary backdrop light harmonised with the chosen core colour.
    readonly property color accent2: paletteAnalogous

    function fade(col, a) { return Qt.rgba(col.r, col.g, col.b, a) }
    function lean(base, amount) { return Qt.tint(base, fade(accent, t.tint * amount)) }
    // A colour named by a theme: a colour, or "accent" / "accent2" / "line"
    // (the accent, lightened to stand out on anything).
    function named(name) { return name === "accent" ? accent : name === "accent2" ? accent2 : name === "line" ? lineHighContrast : name }

    // ---- colours: dark base leaning towards the flavour -------------------------
    readonly property color background: lean(c.background, 0.75)
    readonly property color backgroundRaised: lean(c.backgroundRaised, 1)
    readonly property color surface: lean(c.surface, 1.25)
    readonly property color surfaceHigh: lean(c.surfaceHigh, 1.75)
    readonly property color line: Qt.tint(c.line, fade(lineHighContrast, 0.55))
    readonly property color text: c.text
    readonly property color textDim: c.textDim
    readonly property color textFaint: c.textFaint
    // Words on the selection. gel.autoText: dark or light, whichever reads on
    // the accent the player picked, for a selection that is a solid block of it.
    readonly property color selectedText: t.gel.autoText ? on(accent) : c.selectedText
    readonly property color selectedTextDim: t.gel.autoText ? fade(on(accent), 0.82) : c.selectedTextDim
    readonly property color emboss: c.emboss                // shadow under text on gel
    readonly property color good: c.good
    readonly property color warn: c.warn
    readonly property color bad: c.bad
    readonly property color scrim: c.scrim                  // behind dialogs
    readonly property color dim: c.dim                      // over art: "not installed"
    readonly property color neutralButton: c.neutralButton  // glyphs for non-face buttons
    readonly property color glyph: c.glyph                  // letters on controller button glyphs

    // ---- materials ------------------------------------------------------------
    readonly property var surfaceStyle: t.surface
    readonly property color glass: surfaceStyle.fill        // legible over anything
    readonly property color glassLight: surfaceStyle.fillLight
    readonly property color glassRim: Qt.tint(surfaceStyle.rim, fade(lineHighContrast, 0.42))
    readonly property color glassShine: surfaceStyle.shine
    readonly property var gel: t.gel
    readonly property var focus: t.focus
    readonly property var backdrop: t.backdrop
    readonly property var placeholder: t.placeholder
    function providerColor(id) {
        if (id === "xodus") return "#107c10"
        if (id === "kyty_ps5") return "#00439c"
        return placeholder.colors[id] || placeholder.colors.other
    }

    // ---- type -------------------------------------------------------------------
    readonly property string font: t.type.font
    // Headings, tabs and titles; body text stays in `font`.
    readonly property string displayFont: t.type.display || t.type.font
    readonly property int displayCaps: t.type.displayCaps ? Font.AllUppercase : Font.MixedCase
    readonly property real displaySpacing: t.type.displaySpacing
    readonly property int textSmall: t.type.small
    readonly property int textBody: t.type.body
    readonly property int textLarge: t.type.large
    readonly property int textTitle: t.type.title
    readonly property int textHero: t.type.hero

    // ---- shape and layout -------------------------------------------------------
    readonly property int margin: 96          // TV-safe horizontal margin: not the theme's to change
    readonly property int listWidth: 1000   // menus and settings lists, on every page
    readonly property int hubListWidth: 760 // a list with a detail panel beside it (Tools, System)
    readonly property int gap: 24
    // Between two covers, side by side and one above the other: glass has a
    // bezel round each card, so it needs more to leave the same air.
    readonly property int cardGap: surfaceStyle.material === "liquid" ? 40 : 32
    readonly property int radius: t.shape.radius
    readonly property int radiusLarge: t.shape.radiusLarge
    readonly property var shape: t.shape
    // Capsule-shaped things (chips, tabs, toasts): a pill, or the theme's corner.
    function pill(h) { return shape.pill ? h / 2 : radius }
    readonly property int focusWidth: focus.width

    // ---- layout: how the console is arranged -------------------------------------
    // Built in; a theme names one ("layout"). Each lives in layouts/<id>/ and
    // provides some of the parts below; what it leaves out comes from "tabs".
    //   Home      the top level, reaching the five spaces (see HomePage)
    //   Frame     the chrome around every settings page (see SubPage)
    //   Guide     the in-game menu
    //   Backdrop  behind screens without game art
    readonly property var layouts: ({
        tabs:      { file: "Tabs",      parts: ["Home", "Frame", "Guide", "Backdrop"] },
        aqua:      { file: "Aqua",      parts: ["Home", "Frame", "Guide", "Backdrop"] },
        blades:    { file: "Blades",    parts: ["Home", "Frame", "Guide", "Backdrop"] },
        xmb:       { file: "Xmb",       parts: ["Home", "Frame", "Guide", "Backdrop"] },
        teletext:  { file: "Teletext",  parts: ["Home", "Frame", "Guide", "Backdrop"] },
        liquid:    { file: "Liquid",    parts: ["Home", "Frame", "Guide", "Backdrop"] },
    })
    readonly property string layout: layouts[t.layout] ? t.layout : "tabs"
    // Layouts whose pages float on the wallpaper, with no panel of their own
    // under what they show. There nothing to read is drawn straight on the
    // wallpaper (docs/themes/README.md, "Nothing on the bare wallpaper"): menus,
    // loading and empty messages get a panel behind them (Backing.qml).
    readonly property bool bareWallpaper: layout === "liquid" || layout === "tabs"
    function part(name) {
        const id = layouts[layout].parts.includes(name) ? layout : "tabs"
        return Qt.resolvedUrl("layouts/" + id + "/" + layouts[id].file + name + ".qml")
    }

    // ---- motion -----------------------------------------------------------------
    readonly property int fast: t.motion.fast
    readonly property int normal: t.motion.normal
    readonly property int pulse: focus.pulse   // 0: the focus holds still
    // How much the console moves (Motion.qml reads these): "full" choreography
    // (things settle into place, the backdrop answers the big moments) or
    // "none"; how far the backdrop reacts.
    readonly property string choreography: t.motion.choreography
    readonly property var waves: t.motion.waves
    // Pages drawn this many times larger than their pixels (1: smooth).
    readonly property real pixelate: t.pixelate > 1 ? t.pixelate : 1
}
