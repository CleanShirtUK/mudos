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
    readonly property real padX: pill ? 20 : 0
    readonly property real padY: pill ? 10 : 0
    implicitWidth: row.width + 2 * padX
    implicitHeight: row.height + 2 * padY
    width: implicitWidth
    height: implicitHeight
    // While the buttons change over, the pill eases to its new width.
    Behavior on width { enabled: swap.running; NumberAnimation { duration: Motion.ms(200); easing.type: Easing.OutCubic } }
    visible: hints.length > 0 && !docked
    // A sheet or a question over this page is open: these buttons do nothing now.
    readonly property bool behind: Ui.modals.length > 0 && Ui.behindModal(bar)
    // Keyed by button (Ui.syncKeys): a hint that stays stays still, a new
    // label for its button rolls in, and only new buttons arrive.
    // A different set of buttons (another space, page or row) changes over
    // the same way every time: the row fades out, the pill eases to its new
    // width, the new row fades in. The same buttons keep their places and
    // only a changed label rolls.
    ListModel { id: hintModel }
    property var shownHints: []
    function hintFor(key) { return shownHints.find(h => h.button === key) || ({ button: key, text: "" }) }
    function keysOf(list) { return list.map(h => h.button) }
    function show() { shownHints = hints; Ui.syncKeys(hintModel, keysOf(hints)) }
    onHintsChanged: {
        const same = keysOf(hints).join("|") === keysOf(shownHints).join("|")
        const animated = Theme.surfaceStyle.material === "liquid" && Motion.full && visible && shownHints.length > 0
        if (same || !animated) { if (!swap.running) show(); return }
        // One on its way shows whatever the hints are by then. Starting it over
        // each time would leave the pill empty while they keep changing.
        if (swap.running && !swapped) return
        swapped = false
        swap.restart()
    }
    property bool swapped: true
    Component.onCompleted: show()
    SequentialAnimation {
        id: swap
        NumberAnimation { target: row; property: "opacity"; to: 0; duration: Motion.ms(90); easing.type: Easing.InQuad }
        ScriptAction { script: { bar.swapped = true; bar.show() } }
        PauseAnimation { duration: Motion.ms(60) }
        NumberAnimation { target: row; property: "opacity"; to: 1; duration: Motion.ms(200); easing.type: Easing.OutCubic }
    }

    Rectangle {
        visible: bar.pill && !bar.behind
        anchors.fill: parent
        radius: height / 2
        // Light themes write in dark text: a light backing, not a dark one.
        readonly property bool darkText: Theme.text.hslLightness < 0.5
        color: darkText ? Qt.rgba(1, 1, 1, 0.84) : Theme.fade(Theme.scrim, 0.54)
        border.width: 1
        border.color: darkText ? Qt.rgba(0, 0, 0, 0.14) : Qt.rgba(1, 1, 1, 0.16)
    }
    Row {
        id: row
        anchors.centerIn: parent
        visible: !bar.behind
        spacing: 28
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
