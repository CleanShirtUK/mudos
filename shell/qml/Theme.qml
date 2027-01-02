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
    // Blades: a page is the colour of the blade it was opened from, which the
    // layout's Home says as the player turns to it.
    property color blade: bladed ? t.blades.colors[0] : c.background
    readonly property color background: bladed ? Qt.tint(blade, Qt.rgba(1, 1, 1, 0.3)) : lean(c.background, 0.75)
    readonly property color backgroundRaised: lean(c.backgroundRaised, 1)
    readonly property color surface: lean(c.surface, 1.25)
    readonly property color surfaceHigh: lean(c.surfaceHigh, 1.75)
    readonly property color line: hard ? c.line : Qt.tint(c.line, fade(lineHighContrast, 0.55))
    readonly property color text: c.text
    readonly property color textDim: c.textDim
    readonly property color textFaint: c.textFaint
    // Words on the selection. gel.autoText: dark or light, whichever reads on
    // the accent the player picked, for a selection that is a solid block of it.
    readonly property color selectedText: t.gel.autoText ? on(accent) : c.selectedText
    readonly property color selectedTextDim: hard ? neutralButton : t.gel.autoText ? fade(on(accent), 0.82) : c.selectedTextDim
    readonly property color emboss: c.emboss                // shadow under text on gel
    readonly property color good: c.good
    readonly property color warn: c.warn
    readonly property color bad: c.bad
    // A label on a cover (Recomp, Native port): the accent, unless the theme
    // keeps that for what is chosen.
    readonly property color badge: c.badge || accent
    readonly property color scrim: c.scrim                  // behind dialogs
    readonly property color dim: c.dim                      // over art: "not installed"
    readonly property real cardDim: 0.28                    // slight darkening on unselected game cards
    readonly property color neutralButton: c.neutralButton  // glyphs for non-face buttons
    readonly property color glyph: c.glyph                  // letters on controller button glyphs

    // ---- materials ------------------------------------------------------------
    readonly property var surfaceStyle: t.surface
    // Hard-edged blocks (surface.material "brutal"): one outline, on what you
    // act on; what only informs (a side panel, the button hints) has none.
    readonly property bool hard: surfaceStyle.material === "brutal"
    // Glass over flat, solid pages: what is chosen is the one piece of glass on
    // the screen, or the dialog, sheet or menu that floats over it.
    readonly property bool glassy: panes && surfaceStyle.material === "liquid"
    // Coloured pages with dark words, between the blades or, once one is gone
    // into, with the screen to themselves; what is chosen is a wash of white.
    readonly property bool bladed: layout === "blades"
    // A cross of icons: a page is a folder's list, in line with the cross, and
    // what is chosen is always in the same place, its words alight.
    readonly property bool crossed: layout === "xmb"
    // Pages are laid beside what they were opened from, which stays (Ui.openBlade).
    readonly property bool layered: bladed || crossed
    // Words on the bands across the top and foot of a screen.
    readonly property color barText: bladed ? "#ffffff" : text
    // A line between two parts of a screen (Theme.edge wide).
    readonly property color rule: hard ? text : fade(text, 0.12)
    // Flat, behind where you are or what is in use (ChosenBlock).
    readonly property color resting: neutralButton
    // The outline of something small that can be chosen (a chip, a key).
    readonly property int edge: hard ? surfaceStyle.rimWidth : 1
    readonly property int chosenLift: hard ? 6 : 0      // how far the solid shadow of a chosen block falls (ChosenBlock)
    readonly property color glass: surfaceStyle.fill        // legible over anything
    readonly property color glassLight: surfaceStyle.fillLight
    readonly property color glassRim: hard ? surfaceStyle.rim : Qt.tint(surfaceStyle.rim, fade(lineHighContrast, 0.42))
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
    // Panel titles, shelf headings, tabs and chips; empty: `font`.
    readonly property string headingFont: t.type.heading || t.type.font
    // Small capitals over a group of rows; empty: `font`.
    readonly property string labelFont: t.type.label || t.type.font
    readonly property int displayWeight: t.type.displayWeight
    // The one big name on a screen, over its art (a game, Welcome).
    readonly property string heroFont: t.type.heroFont || displayFont
    readonly property int heroWeight: t.type.heroWeight || displayWeight
    // Anything you can highlight or open, and the names of things.
    readonly property int labelWeight: t.type.labelWeight || Font.DemiBold
    // Over a group of rows: small capitals, unless the theme writes them plainly.
    readonly property int labelCaps: panes ? Font.MixedCase : Font.AllUppercase
    readonly property real labelSpacing: panes ? 0 : 1.5
    // A game's title at the size it is given, or a step down where a wide
    // display face would break it over lines: one face throughout, whatever
    // the title's length.
    function titleSize(name, width) {
        const n = (name || "").length
        return !panes && n > 34 ? textTitle : textHero
    }
    readonly property int headingWeight: t.type.headingWeight
    readonly property int displayCaps: t.type.displayCaps ? Font.AllUppercase : Font.MixedCase
    readonly property real displaySpacing: t.type.displaySpacing
    readonly property int textSmall: t.type.small
    readonly property int textBody: t.type.body
    // The words on a cover's small badge, and the badge round them.
    readonly property int textBadge: panes ? textSmall : textSmall - 5
    readonly property int badgeHeight: Math.round(textBadge * 1.42)
    readonly property int textLarge: t.type.large
    readonly property int textTitle: t.type.title
    readonly property int textHero: t.type.hero

    // ---- shape and layout -------------------------------------------------------
    readonly property int margin: 96          // TV-safe horizontal margin: not the theme's to change
    readonly property int listWidth: panes ? 1776 : 1000   // menus and settings lists, on every page
    readonly property int hubListWidth: panes ? 746 : 760 // a list with a detail panel beside it (Tools, System)
    readonly property int gap: 24
    // From a panel's edge to its words, whatever the panel: a list's rows sit
    // 16 in and their words 24 further, and everything else lines up with them.
    readonly property int inset: 40
    // The two heights a list's rows come in, on every page: one line, or a
    // line with another under it.
    readonly property int row: 84
    readonly property int footHeight: bladed ? 176 : panes ? 76 : 0    // the band across the foot, with the buttons (HintBar)
    readonly property int barHeight: bladed ? 128 : 92     // the bar across the top of every screen (TopBar)
    readonly property int rowTall: 96
    // Between two covers, side by side and one above the other.
    readonly property int cardGap: panes ? 36 : 32
    readonly property int radius: t.shape.radius
    readonly property int radiusLarge: t.shape.radiusLarge
    readonly property var shape: t.shape
    // Capsule-shaped things (chips, tabs, toasts): a pill, or the theme's corner.
    function pill(h) { return shape.pill ? h / 2 : radius }
    // A corner of its own size (a key, a picture's frame): square where the
    // theme's corners are.
    function corner(r) { return radius > 0 ? r : 0 }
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
        blades:    { file: "Blades",    parts: ["Home", "Guide", "Backdrop"] },
        xmb:       { file: "Xmb",       parts: ["Home", "Frame", "Guide", "Backdrop"] },
        teletext:  { file: "Teletext",  parts: ["Home", "Frame", "Guide", "Backdrop"] },
        liquid:    { file: "Liquid",    parts: ["Backdrop"] },
    })
    readonly property string layout: layouts[t.layout] ? t.layout : "tabs"
    // The console as one bar, categories on the left and choices on the right,
    // lists that open in place: every theme whose Home is that of "tabs". How
    // those look is the theme's (`hard`, `glassy`, `bladed`).
    readonly property bool panes: layout === "tabs" || layout === "blades" || !layouts[layout].parts.includes("Home")
    // Layouts whose pages float on the wallpaper, with no panel of their own
    // under what they show. There nothing to read is drawn straight on the
    // wallpaper (docs/themes/README.md, "Nothing on the bare wallpaper"): menus,
    // loading and empty messages get a panel behind them (Backing.qml).
    readonly property bool bareWallpaper: layout === "liquid" || layout === "tabs"
    // Whether a panel behind words (Backing) draws a box there: with panes,
    // words are on the plain background, in line with the title.
    readonly property bool boxed: bareWallpaper && !panes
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
