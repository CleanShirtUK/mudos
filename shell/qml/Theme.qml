pragma Singleton
import QtQuick
import QtCore
import Mudos

// The look, as named properties. Every value comes from the current theme
// (Themes.tokens: the default aqua-glass theme with the chosen theme's values
// laid over it); screens and components read only these, never literals.
// See shell/themes/README.md for what a theme can set.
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
                                          || flavours.find(x => x.id === t.defaultFlavour) || flavours[0]
    readonly property color accent: currentFlavour.color
    // The flavour two along, for the backdrop's second light: colour, not monotone.
    readonly property color accent2: flavours[(flavours.indexOf(currentFlavour) + 2) % flavours.length].color

    function fade(col, a) { return Qt.rgba(col.r, col.g, col.b, a) }
    function lean(base, amount) { return Qt.tint(base, fade(accent, t.tint * amount)) }
    // A colour named by a theme: a colour, or "accent" / "accent2".
    function named(name) { return name === "accent" ? accent : name === "accent2" ? accent2 : name }

    // ---- colours: dark base leaning towards the flavour -------------------------
    readonly property color background: lean(c.background, 0.75)
    readonly property color backgroundRaised: lean(c.backgroundRaised, 1)
    readonly property color surface: lean(c.surface, 1.25)
    readonly property color surfaceHigh: lean(c.surfaceHigh, 1.75)
    readonly property color line: c.line
    readonly property color text: c.text
    readonly property color textDim: c.textDim
    readonly property color textFaint: c.textFaint
    readonly property color selectedText: c.selectedText            // text on gel
    readonly property color selectedTextDim: c.selectedTextDim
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
    readonly property color glassRim: surfaceStyle.rim
    readonly property color glassShine: surfaceStyle.shine
    readonly property var gel: t.gel
    readonly property var focus: t.focus
    readonly property var backdrop: t.backdrop
    readonly property var placeholder: t.placeholder
    function providerColor(id) { return placeholder.colors[id] || placeholder.colors.other }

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
    readonly property int radius: t.shape.radius
    readonly property int radiusLarge: t.shape.radiusLarge
    readonly property var shape: t.shape
    // Capsule-shaped things (chips, tabs, toasts): a pill, or the theme's corner.
    function pill(h) { return shape.pill ? h / 2 : radius }
    readonly property int focusWidth: focus.width

    // ---- motion -----------------------------------------------------------------
    readonly property int fast: t.motion.fast
    readonly property int normal: t.motion.normal
    readonly property int pulse: focus.pulse   // 0: the focus holds still
    readonly property real pageSwell: t.motion.pageSwell
}
