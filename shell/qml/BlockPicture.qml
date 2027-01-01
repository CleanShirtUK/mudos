import QtQuick
import Mudos

// A picture in a hard-edged grid, with a strip along its foot for one short
// `label`. Chosen, it is a little larger, on a solid shadow of the accent
// (BlockCard, for a picture that is not a game).
Item {
    id: card
    property string source: ""
    property bool whole: false       // all of it, on a plain ground (a logo)
    property string label: ""
    property bool selected: false
    signal activated()
    z: selected ? 2 : 1
    Rectangle {
        visible: card.selected && Theme.hard
        anchors.fill: face
        anchors { leftMargin: 12; topMargin: 12; rightMargin: -12; bottomMargin: -12 }
        color: Theme.accent
    }
    Rectangle {
        id: face
        x: card.selected ? -3 : 0
        y: card.selected ? -6 : 0
        width: card.width - 2 * x
        height: card.height - 2 * y
        // Cut to the theme's corner, where it has one.
        layer.enabled: Theme.radius > 0
        layer.effect: ShaderEffect {
            property size size: Qt.size(width, height)
            property real radius: Theme.radius
            property real cut: 0
            property real saturation: 0
            property real brightness: 0
            fragmentShader: "qrc:/shaders/roundmask.frag.qsb"
        }
        color: Theme.surfaceHigh
        Image {
            id: picture
            anchors { fill: parent; margins: card.whole ? 24 : 0 }
            source: card.source
            fillMode: card.whole ? Image.PreserveAspectFit : Image.PreserveAspectCrop
            asynchronous: true
            sourceSize: Qt.size(card.width, card.height)
        }
        Text {
            visible: picture.status === Image.Error
            anchors.centerIn: parent
            width: parent.width - 24
            text: qsTr("Preview unavailable")
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }
        Rectangle {
            visible: card.label !== ""
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 48
            color: Theme.surface
            Rectangle { visible: Theme.hard; width: parent.width; height: Theme.edge; color: Theme.text }
            Text {
                x: 15
                anchors.verticalCenter: parent.verticalCenter
                text: card.label
                color: Theme.text
                font.family: Theme.labelFont
                font.pixelSize: Theme.textSmall
                font.weight: Theme.labelWeight
            }
        }
        Rectangle { visible: Theme.hard; anchors.fill: parent; color: "transparent"; border.width: Theme.edge; border.color: Theme.text }
    }
    CoverGlass { anchors.fill: face; picture: face; shown: card.selected }
    TapHandler { onTapped: { Ui.touchMode = true; card.activated() } }
}
