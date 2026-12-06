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
        color: Theme.fade(Theme.scrim, 0.55)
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
