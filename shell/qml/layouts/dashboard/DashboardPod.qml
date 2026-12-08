import QtQuick
import Mudos

// A menu button: a capsule of brushed silver holding a window of blue glass
// that lights up when chosen.
Item {
    id: pod
    property string text: ""
    property string detail: ""
    property bool chosen: false
    width: 560; height: 92
    scale: chosen ? 1.04 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

    Rectangle {   // glow when chosen
        anchors { fill: parent; margins: -14 }
        radius: height / 2
        color: "transparent"
        border.width: 14
        border.color: Theme.fade(Theme.accent, 0.35)
        visible: pod.chosen
    }
    Rectangle {   // silver shell
        anchors.fill: parent
        radius: height / 2
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#f4f7fa" }
            GradientStop { position: 0.45; color: "#9aa5b2" }
            GradientStop { position: 0.55; color: "#7b8794" }
            GradientStop { position: 1.0; color: "#d5dbe1" }
        }
        border.color: "#3b4450"
    }
    Rectangle {   // glass window
        anchors { fill: parent; margins: 9 }
        radius: height / 2
        border.color: Qt.rgba(0, 0, 0, 0.5)
        gradient: Gradient {
            GradientStop { position: 0.0; color: pod.chosen ? Qt.lighter(Theme.accent, 1.45) : "#1a2a3d" }
            GradientStop { position: 0.5; color: pod.chosen ? Theme.accent : "#0d1826" }
            GradientStop { position: 1.0; color: pod.chosen ? Qt.darker(Theme.accent, 1.5) : "#060c15" }
        }
        Rectangle {   // highlight on the glass
            anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: parent.radius * 0.6; rightMargin: parent.radius * 0.6; topMargin: 3 }
            height: parent.height * 0.42
            radius: height / 2
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, pod.chosen ? 0.55 : 0.18) }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.02) }
            }
        }
    }
    Text {
        anchors { left: parent.left; leftMargin: 48; verticalCenter: parent.verticalCenter }
        text: pod.text
        color: pod.chosen ? "white" : "#b9c6d4"
        font.family: Theme.displayFont
        font.capitalization: Theme.displayCaps
        font.letterSpacing: Theme.displaySpacing
        font.pixelSize: Theme.textLarge
        font.weight: Font.Bold
        style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.5)
    }
    Text {
        anchors { right: parent.right; rightMargin: 48; verticalCenter: parent.verticalCenter }
        text: pod.detail
        color: pod.chosen ? Qt.rgba(1, 1, 1, 0.85) : "#7f8fa0"
        font.family: Theme.font
        font.pixelSize: Theme.textSmall
    }
}
