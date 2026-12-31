import QtQuick
import Mudos

// BC-250 graphics cores, pair by pair: which of the 40 are on, on this board.
// Four groups (shader arrays) of five pairs (WGPs). A turns one on or off in
// the choice made here; nothing changes until X tests that choice
// (bc250.cuUnlockTest), which is kept only if it passes.
SubPage {
    id: page
    title: qsTr("Graphics cores")
    hints: !known ? [{ button: "b", text: qsTr("Back") }] : [
        { button: "a", text: isOn(row, column) ? qsTr("Turn off") : qsTr("Turn on") },
        { button: "x", text: qsTr("Test and use") },
        { button: "y", text: qsTr("Factory setting") },
        { button: "b", text: qsTr("Back") },
    ]

    property var cu: ({})
    property var masks: [0, 0, 0, 0]       // the choice: a bit per pair, for each group
    property int row: 0
    property int column: 0
    readonly property var factory: parse(cu.factory)
    readonly property var now: parse(cu.mask)
    readonly property var failed: parse(cu.failed) || [0, 0, 0, 0]
    readonly property bool known: !!factory
    readonly property bool changed: !!now && masks.some((m, i) => m !== now[i])
    readonly property int count: masks.reduce((sum, m) => sum + pairs(m), 0) * 2

    function parse(text) {
        const parts = String(text || "").split(",").map(p => parseInt(p, 16))
        return parts.length === 4 && parts.every(p => p >= 0 && p <= 31) ? parts : null
    }
    function pairs(mask) { let n = 0; for (let i = 0; i < 5; i++) if (mask & (1 << i)) n++; return n }
    function text(list) { return list.map(m => "0x" + ("0" + m.toString(16)).slice(-2)).join(",") }
    function isOn(r, c) { return !!(masks[r] & (1 << c)) }

    loading: !loaded
    onRetry: () => refresh()
    function refresh() {
        Backend.call("bc250.cuFactory", {}, (r, e) => {
            if (!page.answered(e || (r && r.cu ? "" : qsTr("no answer")))) return
            page.cu = r.cu
            page.masks = page.now || page.factory || [0, 0, 0, 0]
        })
    }
    Component.onCompleted: refresh()
    Connections {   // a test ended: what is in use now
        target: Backend
        function onNotification(method, params) {
            if (method === "bc250.changed" && params && params.cu && page.loaded) page.cu = params.cu
        }
    }

    function toggle(r, c) {
        const next = masks[r] ^ (1 << c)
        if (next === 0) {
            shell.toast(qsTr("Every group needs at least one pair"), "info")
            return
        }
        masks = masks.map((m, i) => i === r ? next : m)
    }
    function askTest() {
        if (!changed) { shell.toast(qsTr("These are the cores in use now"), "info"); return }
        const risky = masks.some((m, i) => m & failed[i])
        confirm.ask(qsTr("Test %1 graphics cores?").arg(Format.number(count)),
                    (risky ? qsTr("Your choice has cores that did not pass a test before.") + " " : "")
                    + qsTr("It takes about a minute, and they are kept only if they pass. If the picture freezes, turn the console off and on: it goes back to the cores in use now."),
                    qsTr("Test"),
                    () => Busy.run("bc250", qsTr("Starting the test…"), "bc250.cuUnlockTest",
                                   { durationSec: 60, targetMask: page.text(page.masks) }, null, { limit: 120000 }),
                    risky)
    }

    aside: ({
        title: qsTr("%1 of 40 cores").arg(Format.number(known ? count : cu.activeCus || 24)),
        about: !known ? "" : changed ? qsTr("Press %1 to test your choice. Nothing changes until then.").arg(Buttons.label("x"))
                                     : qsTr("These cores are in use now."),
        facts: !known ? [] : [
            { label: qsTr("In use now"), value: Format.number(cu.activeCus || 0) },
            { label: qsTr("On from the factory"), value: Format.number(factory.reduce((sum, m) => sum + pairs(m), 0) * 2) },
            { label: qsTr("Did not pass a test"), value: Format.number(failed.reduce((sum, m) => sum + pairs(m), 0) * 2),
              tone: failed.some(m => m > 0) ? "warn" : "" },
        ],
    })

    Text {
        visible: !page.known
        width: page.listWidth
        text: qsTr("Which cores this console has could not be read. Turn it fully off and on, then try again.")
        color: Theme.textDim
        font.family: Theme.font
        font.pixelSize: Theme.textLarge
        wrapMode: Text.WordWrap
    }
    FocusScope {
        id: grid
        objectName: "cores"
        focus: true
        visible: page.known
        width: page.listWidth
        height: parent.height
        readonly property int gap: 14
        readonly property real cell: (width - 4 * gap) / 5

        Keys.onPressed: (event) => {
            if (!page.known) return
            const k = event.key
            if (k === Qt.Key_Left) page.column = Math.max(0, page.column - 1)
            else if (k === Qt.Key_Right) page.column = Math.min(4, page.column + 1)
            else if (k === Qt.Key_Up) page.row = Math.max(0, page.row - 1)
            else if (k === Qt.Key_Down) page.row = Math.min(3, page.row + 1)
            else if (Buttons.is(event, Buttons.a)) page.toggle(page.row, page.column)
            else if (k === Buttons.x) page.askTest()
            else if (k === Buttons.y) page.masks = page.factory.slice()
            else return
            event.accepted = true
        }

        Column {
            width: parent.width
            spacing: 22
            Repeater {
                model: 4
                Column {
                    id: group
                    required property int index
                    width: parent.width
                    spacing: 8
                    Text {
                        text: qsTr("Group %1").arg(Format.number(group.index + 1))
                        color: Theme.textDim
                        font.family: Theme.font
                        font.pixelSize: Theme.textSmall
                        font.weight: Font.DemiBold
                    }
                    Row {
                        spacing: grid.gap
                        Repeater {
                            model: 5
                            Rectangle {
                                id: pair
                                required property int index
                                readonly property bool current: grid.activeFocus && page.row === group.index && page.column === index
                                readonly property bool on: page.isOn(group.index, index)
                                readonly property bool stock: page.known && !!(page.factory[group.index] & (1 << index))
                                readonly property bool bad: !!(page.failed[group.index] & (1 << index))
                                width: grid.cell
                                height: 104
                                radius: Theme.radius
                                color: on ? Theme.fade(Theme.accent, 0.32) : Theme.fade(Theme.surfaceHigh, 0.5)
                                border.width: 1
                                border.color: on ? Theme.accent : Theme.glassRim
                                FocusRing { anchors.fill: parent; radius: parent.radius; visible: pair.current }
                                Column {
                                    anchors.centerIn: parent
                                    width: parent.width - 12
                                    spacing: 2
                                    Text {
                                        width: parent.width
                                        horizontalAlignment: Text.AlignHCenter
                                        text: pair.on ? qsTr("On") : qsTr("Off")
                                        color: pair.on ? Theme.text : Theme.textDim
                                        font.family: Theme.font
                                        font.pixelSize: Theme.textBody
                                        font.weight: Font.DemiBold
                                    }
                                    Text {
                                        width: parent.width
                                        horizontalAlignment: Text.AlignHCenter
                                        text: pair.bad ? qsTr("Failed") : pair.stock ? qsTr("Factory") : qsTr("Spare")
                                        color: pair.bad ? Theme.warn : Theme.textDim
                                        font.family: Theme.font
                                        font.pixelSize: Theme.textSmall
                                        fontSizeMode: Text.HorizontalFit
                                        minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                                        elide: Text.ElideRight
                                    }
                                }
                                TapHandler {
                                    onTapped: {
                                        Ui.touchMode = true
                                        page.row = group.index
                                        page.column = pair.index
                                        grid.forceActiveFocus()
                                        page.toggle(group.index, pair.index)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    ConfirmDialog {
        id: confirm
        parent: page
        anchors.fill: parent
        returnFocus: grid
    }
}
