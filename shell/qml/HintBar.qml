import QtQuick
import Mudos

// Bottom-right row of what each button does on the current screen.
// When floating over artwork/scrolling content (`pill: true`), draws a sleek,
// self-contained translucent capsule whose bounds match the HintBar itself (no
// negative-margin bleed past anchor edges). When seated inside an existing
// footer tray (e.g. Blades), set `pill: false` so hints align cleanly & flat.
// hints: [{button: "a", text: "Play"}, ...]
Item {
    id: bar
    property var hints: []
    property bool pill: true
    // On a panel already (a sheet, the Guide): there a hard-edged theme
    // draws no box within the box.
    property bool seated: false
    property color ink: seated && Theme.bladed ? Theme.text : Theme.textDim
    readonly property bool boxed: pill && !(seated && Theme.panes)
    // Drawn by a bar its page shares between spaces (its layout), not here:
    // hidden, keeping its size for what is laid out against it.
    property bool docked: false
    // Hard-edged it is the foot of the screen, from edge to edge, as the bar of
    // areas is its head; `rise`: how far from the corner its owner puts it.
    readonly property bool full: Theme.panes && boxed && !banded
    readonly property int rise: Theme.panes && boxed ? 0 : 56
    // Blades: the whole band across the foot of the screen (BladeHints).
    readonly property bool banded: Theme.bladed && boxed
    property real inset: Ui.laid(width) ? 56 : 120
    // Under the bar of areas the bumpers go along it, and say where to: the
    // screen it is on has a `zone` (Panes.areas). Anything over the screen (a
    // question, a test) has none, nor has one that can't be left.
    property bool areas: Theme.panes && boxed
    readonly property string zone: {
        if (!areas) return ""
        for (let p = parent; p; p = p.parent) {
            if (p.busyScreen === true || Ui.modals.includes(p)) return ""
            if (typeof p.zone === "string") return p.zone && Ui.onBlade ? Ui.bladeZone : p.zone
        }
        return ""
    }
    readonly property var sides: zone !== "" && hints.length ? Panes.beside(zone) : []
    readonly property var own: sides.length ? hints.filter(h => h.button !== "lb" && h.button !== "rb") : hints
    readonly property var all: full ? own : sides.concat(own)
    readonly property real padX: boxed ? 24 : 0
    readonly property real padY: boxed ? Theme.panes ? 16 : 8 : 0
    implicitWidth: (banded || full) && parent ? parent.width : row.width + 2 * padX
    implicitHeight: banded || full ? Theme.footHeight : row.height + 2 * padY
    width: implicitWidth
    height: implicitHeight
    visible: hints.length > 0 && !docked
    // A sheet or a question over this page is open: these buttons do nothing now.
    readonly property bool behind: Ui.modals.length > 0 && Ui.behindModal(bar)
    // Keyed by button (Ui.syncKeys): a hint that stays stays still, and only
    // new buttons arrive. They change at once with the selection.
    ListModel { id: hintModel }
    property var shownHints: []
    function hintFor(key) { return shownHints.find(h => h.button === key) || ({ button: key, text: "" }) }
    function keysOf(list) { return list.map(h => h.button) }
    function show() { shownHints = all; Ui.syncKeys(hintModel, keysOf(all)) }
    onAllChanged: show()
    Component.onCompleted: show()
    Rectangle {
        visible: bar.boxed && !bar.banded && !bar.full && !bar.behind
        anchors.fill: parent
        radius: Theme.pill(height)
        // It informs, it is not a thing to choose: solid, with no outline.
        // Light themes write in dark text: a light backing, not a dark one.
        readonly property bool darkText: Theme.text.hslLightness < 0.5
        color: Theme.glassy ? Theme.surfaceHigh : darkText ? Qt.rgba(1, 1, 1, 0.84) : Theme.fade(Theme.scrim, 0.54)
        border.width: Theme.glassy ? 0 : 1
        border.color: darkText ? Qt.rgba(0, 0, 0, 0.14) : Qt.rgba(1, 1, 1, 0.16)
    }
    Rectangle {
        visible: bar.full
        anchors.fill: parent
        color: Theme.background
        Rectangle { width: parent.width; height: Theme.edge; color: Theme.rule }
    }
    Row {   // along the areas, at the start of it
        visible: bar.full && !bar.behind
        x: 32
        anchors.verticalCenter: parent.verticalCenter
        spacing: 24
        Repeater {
            model: bar.full ? bar.sides : []
            ButtonHint { required property var modelData; button: modelData.button; text: modelData.text; ink: bar.ink }
        }
    }
    BladeHints { visible: bar.banded && !bar.behind; anchors.fill: parent; inset: bar.inset; hints: bar.banded ? bar.all : [] }
    Row {
        id: row
        x: bar.full ? bar.width - width - 32 : bar.padX
        anchors.verticalCenter: parent.verticalCenter
        visible: !bar.behind && !bar.banded
        spacing: 24
        Repeater {
            model: hintModel
            ButtonHint {
                required property string key
                button: key
                text: bar.hintFor(key).text
                ink: bar.ink
            }
        }
    }
}
