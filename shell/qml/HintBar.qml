import QtQuick
import Mudos

// Bottom-right row of what each button does on the current screen, on a soft
// backing so it stays readable over artwork scrolling underneath.
// hints: [{button: "a", text: "Play"}, ...]
Item {
    id: bar
    property var hints: []
    implicitWidth: row.width
    implicitHeight: row.height
    width: implicitWidth
    height: implicitHeight
    visible: hints.length > 0

    Rectangle {
        anchors { fill: parent; leftMargin: -24; rightMargin: -24; topMargin: -12; bottomMargin: -12 }
        radius: height / 2
        // Light themes write in dark text: a light backing, not a dark one.
        readonly property bool darkText: Theme.text.hslLightness < 0.5
        color: darkText ? Qt.rgba(1, 1, 1, 0.82) : Theme.fade(Theme.scrim, 0.55)
        border.width: darkText ? 1 : 0
        border.color: Qt.rgba(0, 0, 0, 0.12)
    }
    Row {
        id: row
        spacing: 40
        Repeater {
            model: bar.hints
            ButtonHint {
                required property var modelData
                button: modelData.button
                text: modelData.text
            }
        }
    }
}
