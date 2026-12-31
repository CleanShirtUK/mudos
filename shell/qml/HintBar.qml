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
    // Drawn by a bar its page shares between spaces (LiquidHome), not here:
    // hidden, keeping its size for what is laid out against it.
    property bool docked: false
    readonly property real padX: pill ? 24 : 0
    readonly property real padY: pill ? 8 : 0
    implicitWidth: row.width + 2 * padX
    implicitHeight: row.height + 2 * padY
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
    function show() { shownHints = hints; Ui.syncKeys(hintModel, keysOf(hints)) }
    onHintsChanged: show()
    Component.onCompleted: show()
    Rectangle {
        visible: bar.pill && !bar.behind
        anchors.fill: parent
        radius: Theme.pill(height)
        readonly property bool hard: Theme.surfaceStyle.material === "brutal"
        // Light themes write in dark text: a light backing, not a dark one.
        readonly property bool darkText: Theme.text.hslLightness < 0.5
        color: hard ? Theme.glass : darkText ? Qt.rgba(1, 1, 1, 0.84) : Theme.fade(Theme.scrim, 0.54)
        border.width: hard ? Theme.surfaceStyle.rimWidth : 1
        border.color: hard ? Theme.surfaceStyle.rim : darkText ? Qt.rgba(0, 0, 0, 0.14) : Qt.rgba(1, 1, 1, 0.16)
    }
    Row {
        id: row
        anchors.centerIn: parent
        visible: !bar.behind
        spacing: 24
        Repeater {
            model: hintModel
            ButtonHint {
                required property string key
                button: key
                text: bar.hintFor(key).text
            }
        }
    }
}
