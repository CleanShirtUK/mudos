import QtQuick
import QtQuick.Effects
import Mudos

// A window: title bar with the gel buttons and a centred title, in pinstripe
// or brushed metal, a soft shadow under it. Content goes in `body`.
Item {
    id: win
    property string title: ""
    property string material: "pinstripe"
    property bool active: true
    default property alias content: body.data
    readonly property real barHeight: material === "metal" ? 64 : 52

    RectangularShadow {
        anchors.fill: frame
        offset.y: 18
        blur: 60
        spread: 0
        radius: 10
        color: Qt.rgba(0, 0, 0, 0.55)
    }
    Item {
        id: frame
        anchors.fill: parent
        layer.enabled: true
        layer.effect: MultiEffect { maskEnabled: true; maskSource: mask; maskThresholdMin: 0.5; maskSpreadAtMin: 0.5 }
        AquaSurface { anchors.fill: parent; material: win.material }
        Rectangle {   // title bar: its own sheen over the material
            visible: win.material !== "metal"
            width: parent.width; height: win.barHeight
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#f3f3f3" }
                GradientStop { position: 0.5; color: "#dcdcdc" }
                GradientStop { position: 1.0; color: "#c4c4c4" }
            }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: "#8e8e8e" }
        }
        Item {
            id: body
            x: win.material === "metal" ? 14 : 0
            y: win.barHeight
            width: parent.width - 2 * x
            height: parent.height - win.barHeight - (win.material === "metal" ? 14 : 0)
            clip: true
        }
    }
    Item {
        id: mask
        anchors.fill: parent
        visible: false
        layer.enabled: true
        Rectangle { anchors.fill: parent; radius: 10; color: "black" }
        Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom } height: 20; color: "black"
                    visible: win.material !== "metal" }
    }
    Rectangle {   // hairline round the frame
        anchors.fill: parent
        radius: 10
        color: "transparent"
        border.color: Qt.rgba(0, 0, 0, 0.35)
    }
    AquaLights {
        x: 18
        anchors.verticalCenter: parent.top
        anchors.verticalCenterOffset: win.barHeight / 2
        active: win.active
    }
    Text {
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.top; verticalCenterOffset: win.barHeight / 2 }
        text: win.title
        color: win.active ? "#1b1b1b" : "#7b7b7b"
        font.family: Theme.font
        font.pixelSize: Theme.textBody
        font.weight: Font.Bold
        style: Text.Raised; styleColor: Qt.rgba(1, 1, 1, 0.7)
    }
}
