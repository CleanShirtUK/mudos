import QtQuick
import QtQuick.Effects
import Mudos

// One of the shell's line icons (icons/<name>.svg, drawn in white), in any
// colour and at any size.
Item {
    id: icon
    property string name: ""
    property color color: Theme.text
    property int size: 32
    implicitWidth: size
    implicitHeight: size
    width: size
    height: size
    visible: name !== ""
    // White is how they are drawn: only another colour needs the effect.
    readonly property bool plain: color.r > 0.94 && color.g > 0.94 && color.b > 0.94
    Image {
        id: drawn
        anchors.fill: parent
        source: icon.name ? "qrc:/qt/qml/Mudos/icons/" + icon.name + ".svg" : ""
        sourceSize: Qt.size(icon.size * 2, icon.size * 2)
        mipmap: true
        visible: icon.plain
        opacity: icon.color.a
    }
    MultiEffect {
        anchors.fill: parent
        source: drawn
        visible: !icon.plain && icon.name !== ""
        colorization: 1
        colorizationColor: icon.color
        opacity: icon.color.a
    }
}
