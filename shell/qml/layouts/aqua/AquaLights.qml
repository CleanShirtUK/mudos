import QtQuick
import Mudos

// The three gel buttons at the top left of a window: close, minimise, zoom.
// Here they say what the controller does: B closes (shrinks the window back
// into the dock), so the first one glows while the window has the controller.
Row {
    id: lights
    property bool active: true
    spacing: 10
    Repeater {
        model: ["#ec4c46", "#f4b33a", "#4fc341"]
        Rectangle {
            required property string modelData
            width: 26; height: 26; radius: 13
            border.color: Qt.darker(lights.active ? modelData : "#b8bec5", 1.45)
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.darker(lights.active ? modelData : "#c5cbd2", 1.25) }
                GradientStop { position: 0.5; color: lights.active ? modelData : "#d6dbe0" }
                GradientStop { position: 1.0; color: Qt.lighter(lights.active ? modelData : "#e6eaee", 1.35) }
            }
            Rectangle {   // the shine
                anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 2 }
                width: 16; height: 10; radius: 5
                gradient: Gradient {
                    GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.9) }
                    GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.1) }
                }
            }
        }
    }
}
