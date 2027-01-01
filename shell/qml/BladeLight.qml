import QtQuick
import Mudos

// Blades: what is chosen, a wash of white light across its row. Bright
// where the words are and on to the far side; the page shows at its start.
Item {
    id: light
    property bool tile: false      // a button or a tile, with a frame of its own
    property real radius: 0
    Rectangle {
        anchors.fill: parent
        radius: light.tile ? light.radius : 0
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, light.tile ? 0.55 : 0.16) }
            GradientStop { position: 0.3; color: Qt.rgba(1, 1, 1, 0.84) }
            GradientStop { position: 0.72; color: Qt.rgba(1, 1, 1, 0.80) }
            GradientStop { position: 1.0; color: Qt.rgba(1, 1, 1, light.tile ? 0.62 : 0.42) }
        }
    }
    Rectangle {   // a gloss along its lower half
        width: parent.width; height: parent.height / 2
        anchors.bottom: parent.bottom
        radius: light.tile ? light.radius : 0
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.20) }
            GradientStop { position: 1.0; color: Qt.rgba(1, 1, 1, 0.02) }
        }
    }
    Rectangle {
        visible: light.tile
        anchors.fill: parent
        radius: light.radius
        color: "transparent"
        border.width: 2
        border.color: Qt.rgba(0, 0, 0, 0.5)
    }
}
