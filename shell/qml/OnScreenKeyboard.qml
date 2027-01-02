import QtQuick
import Mudos

// Controller keyboard. D-pad / left stick moves, A types, X deletes, Y space,
// LT shift, RT symbols, Menu enters, B closes. Registers itself with Gamepad so
// no controller input leaks to the underlying browser or page while open.
FocusScope {
    id: kb
    signal typed(string text)
    signal backspace()
    signal enter()
    signal tab()
    signal closed()

    property bool shift: false
    property bool symbols: false
    property bool canFlipDock: false
    property bool dockTop: false
    property int row: 1
    property int col: 0

    // Claim modal gamepad priority globally whenever effectively visible.
    Component.onCompleted: Gamepad.registerKeyboard(kb)
    Component.onDestruction: { Gamepad.unregisterKeyboard(kb); Ui.modalShown(kb, false) }
    onVisibleChanged: { revealed = false; Gamepad.syncKeyboard(); Ui.modalShown(kb, visible) }

    readonly property var letters: [
        ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
        ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
        ["a", "s", "d", "f", "g", "h", "j", "k", "l", "@"],
        ["z", "x", "c", "v", "b", "n", "m", ".", "-", "_"],
        ["⇧", "?123", "space", ".com", "⌫", "Done"],
    ]
    readonly property var symbolKeys: [
        ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
        ["!", "#", "$", "%", "&", "*", "+", "=", "/", "\\"],
        ["(", ")", "[", "]", "{", "}", "<", ">", "'", "\""],
        [":", ";", ",", "?", "~", "^", "|", "`", "-", "_"],
        ["⇧", "abc", "space", ".com", "⌫", "Done"],
    ]
    // For a password: a Show key where ".com" is (never in one), and what the
    // field reads to show it.
    property bool password: false
    property bool revealed: false
    readonly property var rows: {
        const keys = symbols ? symbolKeys : letters
        return !password ? keys : keys.map(r => r.map(k => k === ".com" ? "show" : k))
    }

    function label(key) {
        if (key.length === 1 && shift && !symbols) return key.toUpperCase()
        return key === "show" ? (revealed ? qsTr("Hide") : qsTr("Show")) : key === "space" ? qsTr("Space") : key === "Done" ? qsTr("Done") : key
    }
    function press(key) {
        Sounds.play(key === "⌫" ? "key-delete" : key === "Done" ? "key-submit" : "key")
        if (key === "⇧") shift = !shift
        else if (key === "?123" || key === "abc") symbols = !symbols
        else if (key === "show") revealed = !revealed
        else if (key === "⌫") backspace()
        else if (key === "Done") enter()
        else if (key === "space") typed(" ")
        else {
            typed(label(key))
            if (shift && key.length === 1) shift = false
        }
    }
    function clampCol() { col = Math.min(col, rows[row].length - 1) }

    // Returns true when the key was handled.
    function handle(key) {
        switch (key) {
        case Qt.Key_Up: row = (row + rows.length - 1) % rows.length; clampCol(); break
        case Qt.Key_Down: row = (row + 1) % rows.length; clampCol(); break
        case Qt.Key_Left: col = (col + rows[row].length - 1) % rows[row].length; break
        case Qt.Key_Right: col = (col + 1) % rows[row].length; break
        case Buttons.a: press(rows[row][col]); break
        case Buttons.x: Sounds.play("key-delete"); backspace(); break
        case Buttons.y: Sounds.play("key"); typed(" "); break
        case Buttons.lt: shift = !shift; break
        case Buttons.rt: symbols = !symbols; break
        case Buttons.lb:
        case Buttons.rb:
            if (canFlipDock) dockTop = !dockTop
            break
        case Buttons.start: enter(); break
        case Buttons.select: tab(); break
        case Buttons.b: closed(); break
        default: return false
        }
        return true
    }
    // A real keyboard types straight in. Only its keys carry text: the pad's don't.
    function typeKey(event) {
        const t = event.text
        if (!t) return false
        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) enter()
        else if (event.key === Qt.Key_Backspace) backspace()
        else if (event.key === Qt.Key_Tab) tab()
        else if (event.key === Qt.Key_Escape) closed()
        else if (t.charCodeAt(0) >= 32 && t.charCodeAt(0) !== 127) typed(t)
        else return false
        return true
    }
    // Modal: consume every key press and release so nothing leaks beneath the keyboard.
    Keys.onPressed: (event) => { if (!typeKey(event)) handle(event.key); event.accepted = true }
    Keys.onReleased: (event) => { event.accepted = true }

    // Compact height so the active input field and page stay clearly visible.
    width: 1120
    height: keyRows.y + keyRows.height + 2 * 18 + keyHints.height   // the hints as far from the keys as from the edge
    readonly property real visualHeight: height * scale
    z: 20

    readonly property int keyGap: 6
    readonly property int keyHeight: 46
    readonly property int keyUnit: Math.max(56, Math.min(96, Math.floor((width - 48 - 9 * keyGap) / 10)))

    PanelSurface { anchors.fill: parent; solid: true }
    // Swallow pointer/touch clicks on the keyboard surface so they never reach a page underneath.
    MouseArea { anchors.fill: parent; z: -1 }

    // The last row ends where the others do: what is spare goes to Space and
    // the keys with words on them.
    readonly property int gridWidth: 10 * keyUnit + 9 * keyGap
    function widthOf(row, i) {
        const key = row[i], wide = k => k.length > 1 && k !== "⇧" && k !== "⌫"
        if (!wide(key)) return keyUnit
        const word = Math.round(keyUnit * 1.5)
        return key !== "space" ? word : gridWidth - (row.length - 1) * keyGap - row.reduce((n, k) => n + (k === "space" ? 0 : wide(k) ? word : keyUnit), 0)
    }
    Column {
        id: keyRows
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 18 }
        spacing: kb.keyGap
        Repeater {
            model: kb.rows
            Row {
                id: keyRow
                required property var modelData
                required property int index
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: kb.keyGap
                Repeater {
                    model: keyRow.modelData
                    Rectangle {
                        required property string modelData
                        required property int index
                        readonly property bool on: kb.row === keyRow.index && kb.col === index
                        readonly property bool wide: modelData.length > 1 && modelData !== "⇧" && modelData !== "⌫"
                        width: kb.widthOf(keyRow.modelData, index)
                        height: kb.keyHeight
                        radius: Theme.corner(10)
                        color: (modelData === "⇧" && kb.shift) ? Theme.surfaceHigh : Theme.fade(Theme.surfaceHigh, 0.75)
                        // (Hard-edged: whole pixels at every size of screen, never a hair
                        // that is there on one side and not on another.)
                        border.width: Theme.glassy ? 0 : Theme.hard ? Theme.edge : 1
                        border.color: Theme.hard ? Theme.text : Theme.glassRim
                        Gel { anchors.fill: parent; radius: parent.radius; visible: parent.on && !Theme.panes }
                        ChosenBlock { anchors.fill: parent; radius: parent.radius; flat: true; lift: Math.min(3, Theme.chosenLift); visible: Theme.panes; chosen: parent.on; inUse: parent.modelData === "⇧" && kb.shift }
                        Text {
                            anchors.centerIn: parent
                            text: kb.label(parent.modelData)
                            color: parent.on ? Theme.selectedText : Theme.text
                            font.family: Theme.headingFont
                            font.pixelSize: parent.wide ? Theme.textSmall : Theme.textBody
                            font.weight: Theme.panes ? Theme.labelWeight : Font.DemiBold
                        }
                        TapHandler {
                            onTapped: {
                                Ui.touchMode = true
                                kb.row = keyRow.index
                                kb.col = parent.index
                                kb.press(parent.modelData)
                            }
                        }
                    }
                }
            }
        }
    }
    HintBar {
        id: keyHints
        seated: true
        scale: implicitWidth > kb.width - 48 ? Math.max(0, kb.width - 48) / implicitWidth : 1
        transformOrigin: Item.Bottom
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 18 }
        hints: [
            { button: "x", text: qsTr("Delete") },
            { button: "y", text: qsTr("Space") },
            { button: "lt", text: qsTr("Shift") },
            { button: "rt", text: qsTr("Symbols") },
            { button: "start", text: qsTr("Enter") },
            { button: "b", text: qsTr("Close") },
        ].concat(kb.canFlipDock ? [{ button: "rb", text: kb.dockTop ? qsTr("Move down") : qsTr("Move up") }] : [])
    }
}
