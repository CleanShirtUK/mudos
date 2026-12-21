import QtQuick
import Mudos

// A 6-digit PIN with the controller: the d-pad moves over a keypad, A types
// the key, X (or B with digits typed) takes one back. The sixth digit sends
// it. A keyboard's number keys type too.
FocusScope {
    id: root
    property int length: 6
    property string pin: ""
    property bool busy: false
    property string busyText: qsTr("Unlocking…")
    property string message: ""
    property bool messageBad: false
    signal submitted(string pin)
    implicitWidth: keypadRow.width
    implicitHeight: column.implicitHeight

    readonly property var keys: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "back", "0", "ok"]
    property int cursor: 4   // "5": the middle of the pad
    function clear() { pin = ""; cursor = 4 }
    function type(k) {
        if (busy) return
        if (k === "back") { pin = pin.slice(0, -1); return }
        if (k === "ok") { if (pin.length === length) submitted(pin); return }
        if (pin.length >= length) return
        pin += k
        if (pin.length === length) submitted(pin)
    }

    Keys.onPressed: (event) => {
        const col = cursor % 3, row = Math.floor(cursor / 3)
        if (event.key === Qt.Key_Left) { cursor = row * 3 + (col + 2) % 3; event.accepted = true }
        else if (event.key === Qt.Key_Right) { cursor = row * 3 + (col + 1) % 3; event.accepted = true }
        else if (event.key === Qt.Key_Up) { cursor = ((row + 3) % 4) * 3 + col; event.accepted = true }
        else if (event.key === Qt.Key_Down) { cursor = ((row + 1) % 4) * 3 + col; event.accepted = true }
        else if (event.key >= Qt.Key_0 && event.key <= Qt.Key_9) { type(String(event.key - Qt.Key_0)); event.accepted = true }
        else if (Buttons.is(event, Buttons.x)) { type("back"); event.accepted = true }
        else if (Buttons.is(event, Buttons.b) && pin.length > 0) { type("back"); event.accepted = true }
        else if (Buttons.is(event, Buttons.a)) { type(keys[cursor]); event.accepted = true }
    }

    Column {
        id: column
        spacing: 28

        Row {
            spacing: 14
            Repeater {
                model: root.length
                Rectangle {
                    required property int index
                    width: 64
                    height: 80
                    radius: Theme.radius
                    color: Theme.surface
                    border.width: index === root.pin.length && !root.busy && root.activeFocus ? 3 : 1
                    border.color: index === root.pin.length && root.activeFocus ? Theme.accent : Theme.textDim
                    Text {
                        anchors.centerIn: parent
                        // Typed digits show as dots: someone may be watching the screen.
                        text: index < root.pin.length ? "•" : ""
                        color: Theme.text
                        font.family: Theme.font
                        font.pixelSize: Theme.textHero
                        font.weight: Font.Bold
                    }
                }
            }
        }

        Row {
            id: keypadRow
            spacing: 28

            Grid {
                id: pad
                columns: 3
                spacing: 12
                Repeater {
                    model: root.keys
                    Rectangle {
                        required property int index
                        required property string modelData
                        readonly property bool current: root.cursor === index && root.activeFocus
                        width: 128
                        height: 72
                        radius: Theme.radius
                        color: current ? Theme.accent : Theme.surface
                        opacity: root.busy ? 0.5 : 1
                        Text {
                            anchors.centerIn: parent
                            text: modelData === "back" ? "⌫" : modelData === "ok" ? qsTr("OK") : Format.number(Number(modelData))
                            color: parent.current ? Theme.selectedText : Theme.text
                            font.family: Theme.font
                            font.pixelSize: Theme.textLarge
                            font.weight: Font.DemiBold
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: { root.cursor = index; root.forceActiveFocus(); root.type(modelData) }
                        }
                    }
                }
            }

            // Beside the keypad: below it, it would reach the hint bar.
            Text {
                width: 300
                wrapMode: Text.WordWrap
                visible: text !== ""
                text: root.busy ? root.busyText : root.message
                color: root.messageBad && !root.busy ? Theme.bad : Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textBody
            }
        }
    }
}
