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
    // Hard-edged it is a box of its own, this far from the corner of the screen
    // (`rise`), and the bumpers, which go along the bar at the top of every
    // screen, come first. `areas`: off where that bar hides the areas.
    readonly property int rise: banded ? 0 : Theme.panes && boxed ? 32 : 56
    // Blades: the whole band across the foot of the screen (BladeHints).
    readonly property bool banded: Theme.bladed && boxed
    property real inset: Ui.laid(width) ? 56 : 120
    property bool areas: Theme.panes && boxed
    readonly property var all: areas && hints.length ? [{ button: "bumpers", text: qsTr("Switch area") }].concat(hints.filter(h => h.button !== "lb" && h.button !== "rb")) : hints
    readonly property real padX: boxed ? 24 : 0
    readonly property real padY: boxed ? Theme.panes ? 16 : 8 : 0
    implicitWidth: banded && parent ? parent.width : row.width + 2 * padX
    implicitHeight: banded ? Theme.footHeight : row.height + 2 * padY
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
        visible: bar.boxed && !bar.banded && !bar.behind && !Theme.hard
        anchors.fill: parent
        radius: Theme.pill(height)
        // It informs, it is not a thing to choose: solid, with no outline.
        // Light themes write in dark text: a light backing, not a dark one.
        readonly property bool darkText: Theme.text.hslLightness < 0.5
        color: Theme.glassy ? Theme.surfaceHigh : darkText ? Qt.rgba(1, 1, 1, 0.84) : Theme.fade(Theme.scrim, 0.54)
        border.width: Theme.glassy ? 0 : 1
        border.color: darkText ? Qt.rgba(0, 0, 0, 0.14) : Qt.rgba(1, 1, 1, 0.16)
    }
    Rectangle {   // hard-edged: a box of its own, which grids and lists pass behind
        visible: bar.boxed && !bar.behind && Theme.hard
        anchors.fill: parent
        color: Theme.background
        border.width: Theme.edge
        border.color: Theme.text
    }
    BladeHints { visible: bar.banded && !bar.behind; anchors.fill: parent; inset: bar.inset; hints: bar.banded ? bar.all : [] }
    Row {
        id: row
        anchors.centerIn: parent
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
