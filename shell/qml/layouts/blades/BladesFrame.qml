import QtQuick
import Mudos

// A settings page is one more blade, laid over the rest: the page's name
// across its top, its content on the panel.
Item {
    id: frame
    property var page
    readonly property color color: (Theme.t.blades || {}).page || "#7f8a96"
    readonly property rect area: Qt.rect(panel.x + 64, panel.y + 140, panel.width - 128, panel.height - 140 - 120)

    Backdrop { anchors.fill: parent }
    Text {
        x: 90; y: 44
        text: "Mudos"
        color: Theme.t.blades ? Theme.t.blades.ink : "#2a3138"
        font.family: Theme.displayFont
        font.pixelSize: Theme.textTitle
        font.weight: Font.Bold
    }
    BladesClock { anchors { right: parent.right; rightMargin: 90; top: parent.top; topMargin: 52 } }
    Rectangle {
        id: panel
        x: 48 + 58; y: 130
        width: parent.width - 96 - 58
        height: parent.height - 130 - 90
        radius: 6
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.lighter(frame.color, 1.22) }
            GradientStop { position: 0.35; color: frame.color }
            GradientStop { position: 1.0; color: Qt.darker(frame.color, 1.35) }
        }
        Rectangle {
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 2 }
            height: parent.height * 0.22
            radius: 6
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.28) }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0) }
            }
        }
        Rectangle {   // the edge of the blades it lies on
            x: -58; width: 58; height: parent.height; radius: 6; z: -1
            color: Qt.darker(frame.color, 1.5)
        }
        Text {
            x: 52; y: 26
            text: frame.page ? frame.page.title : ""
            color: "white"
            font.family: Theme.displayFont
            font.pixelSize: Theme.textTitle
            font.weight: Font.Bold
            style: Text.Raised; styleColor: Qt.rgba(0, 0, 0, 0.3)
        }
        HintBar {
            anchors { right: parent.right; bottom: parent.bottom; margins: 40 }
            hints: frame.page ? frame.page.hints : []
        }
    }
}
