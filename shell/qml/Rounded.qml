import QtQuick
import Mudos

// Clips its children to the theme's corner: rounded at `radius`, or cut at
// 45° for chamfer themes. (Item.clip only ever cuts a plain rectangle.)
// One layer for the content and one small shader (roundmask.frag) for the
// corner: every card has one, and a mask layer and a MultiEffect each made
// it slow to create (a chip change makes a grid's worth at once).
Item {
    id: root
    property real radius: Theme.radius
    readonly property bool chamfer: Theme.shape.corner === "chamfer"
    default property alias content: inner.data
    // Greyed out (e.g. a game that cannot be installed yet): -1 is greyscale.
    property real saturation: 0
    property real brightness: 0

    Item {
        id: inner
        anchors.fill: parent
        layer.enabled: true
        visible: false
    }
    ShaderEffect {
        anchors.fill: parent
        property var source: inner
        property size size: Qt.size(width, height)
        property real radius: root.radius
        property real cut: root.chamfer ? Math.min(height / 3, 14) : 0
        property real saturation: root.saturation
        property real brightness: root.brightness
        fragmentShader: "qrc:/shaders/roundmask.frag.qsb"
    }
}
