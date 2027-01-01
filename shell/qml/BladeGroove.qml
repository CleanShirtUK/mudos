import QtQuick
import Mudos

// Blades: the line cut down the side of a list. It runs into the chosen
// row from above and out of it below, so the row opens onto what is beside it.
//   from, to: the chosen row's top and foot, in this item
Item {
    id: groove
    property real from: 0
    property real to: 0
    property bool open: true       // something is chosen
    ShaderEffect {
        anchors.fill: parent
        readonly property real w: width
        readonly property real h: height
        readonly property real from: groove.from
        readonly property real to: groove.to
        readonly property real open: groove.open ? 1 : 0
        fragmentShader: "qrc:/shaders/bladegroove.frag.qsb"
    }
}
