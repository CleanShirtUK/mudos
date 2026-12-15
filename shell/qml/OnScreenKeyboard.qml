import QtQuick
import Mudos

// Controller keyboard. D-pad moves, A types, X deletes, Y space, LT shift,
// RT symbols, Menu enters, B closes. Emits text; the owner decides where it goes.
FocusScope {
    id: kb
    signal typed(string text)
    signal backspace()
    signal enter()
    signal closed()

    property bool shift: false
    property bool symbols: false
    property int row: 1
    property int col: 0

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
    readonly property var rows: symbols ? symbolKeys : letters

    function label(key) {
        if (key.length === 1 && shift && !symbols) return key.toUpperCase()
        return key === "space" ? "Space" : key
    }
    function press(key) {
        if (key === "⇧") shift = !shift
        else if (key === "?123" || key === "abc") symbols = !symbols
        else if (key === "⌫") backspace()
        else if (key === "Done") enter()
        else if (key === "space") typed(" ")
        else {
            typed(label(key))
            if (shift && key.length === 1) shift = false
        }
    }
    function clampCol() { col = Math.min(col, rows[row].length - 1) }

    // Returns true when the key was used.
    function handle(key) {
        switch (key) {
        case Qt.Key_Up: row = (row + rows.length - 1) % rows.length; clampCol(); break
        case Qt.Key_Down: row = (row + 1) % rows.length; clampCol(); break
        case Qt.Key_Left: col = (col + rows[row].length - 1) % rows[row].length; break
        case Qt.Key_Right: col = (col + 1) % rows[row].length; break
        case Buttons.a: press(rows[row][col]); break
        case Buttons.x: backspace(); break
        case Buttons.y: typed(" "); break
        case Buttons.lt: shift = !shift; break
        case Buttons.rt: symbols = !symbols; break
        case Buttons.start: enter(); break
        case Buttons.b: closed(); break
        default: return false
        }
        return true
    }
    Keys.onPressed: (event) => { event.accepted = handle(event.key) }
    Keys.onReleased: (event) => { event.accepted = true }

    width: 1360
    height: 610   // keys, then the button hints, all inside the panel

    PanelSurface { anchors.fill: parent; solid: true }
    Column {
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 30 }
        spacing: 12
        Repeater {
            model: kb.rows
            Row {
                id: keyRow
                required property var modelData
                required property int index
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 12
                Repeater {
                    model: keyRow.modelData
                    Rectangle {
                        required property string modelData
                        required property int index
                        readonly property bool on: kb.row === keyRow.index && kb.col === index
                        readonly property bool wide: modelData.length > 1 && modelData !== "⇧" && modelData !== "⌫"
                        width: modelData === "space" ? 380 : wide ? 170 : 112
                        height: 84
                        radius: 12
                        color: (modelData === "⇧" && kb.shift) ? Theme.surfaceHigh : Theme.fade(Theme.surfaceHigh, 0.75)
                        border.width: 1
                        border.color: Theme.glassRim
                        Gel { anchors.fill: parent; radius: parent.radius; visible: parent.on }
                        Text {
                            anchors.centerIn: parent
                            text: kb.label(parent.modelData)
                            color: parent.on ? Theme.selectedText : Theme.text
                            font.family: Theme.font
                            font.pixelSize: parent.wide ? Theme.textSmall : Theme.textLarge
                            font.weight: Font.DemiBold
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
        // Inside the panel: below it, the hints ran off the bottom of the screen.
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 26 }
        hints: [{ button: "x", text: "Delete" }, { button: "y", text: "Space" }, { button: "lt", text: "Shift" },
                { button: "rt", text: "Symbols" }, { button: "start", text: "Enter" }, { button: "b", text: "Close" }]
    }
}
