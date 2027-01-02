import QtQuick
import Mudos

// One blade standing beside the open one, its name down the tab in it. `inner`
// is where its inner side is at the middle, where it bows in furthest; it
// reaches far past it on the outer side, under the blades beyond.
Item {
    id: edge
    property bool rightSide: false
    property real inner: 0
    property real strip: 58
    property real bulge: 44
    property real tabTop: 180
    property real tabEnd: height * 0.62
    property color tint: "#b4b7bf"
    property color glow: Theme.blade
    property bool coloured: false
    property bool plain: false        // no tab let into it
    property bool alone: false        // only the strip: a sheet's own edge
    property string label: ""
    property real labelSize: 32
    property real labelOpacity: 1
    readonly property real shadowW: 26
    property real reach: 640
    x: rightSide ? inner - shadowW : inner + shadowW - reach
    width: reach

    ShaderEffect {
        anchors.fill: parent
        readonly property color tint: edge.tint
        readonly property color glow: edge.glow
        readonly property real w: width
        readonly property real h: height
        readonly property real side: edge.rightSide ? 1 : 0
        readonly property real strip: edge.strip
        readonly property real bulge: edge.bulge
        readonly property real shadowW: edge.shadowW
        readonly property real tabTop: edge.plain ? height * 2 : edge.tabTop
        readonly property real tabEnd: edge.plain ? height * 2 : edge.tabEnd
        readonly property real coloured: edge.coloured ? 1 : 0
        readonly property real alone: edge.alone ? 1 : 0
        fragmentShader: "qrc:/shaders/bladeedge.frag.qsb"
    }
    Text {
        id: name
        // Down the tab from its top, set along the blade's curve.
        width: Math.min(implicitWidth, edge.tabEnd - edge.tabTop - 30)
        elide: Text.ElideRight
        readonly property real mid: edge.tabTop + 26 + width / 2
        readonly property real t: (mid - edge.height / 2) / (edge.height / 2)
        readonly property real in_: edge.shadowW + edge.bulge * t * t + edge.strip * 0.43
        x: (edge.rightSide ? in_ : edge.width - in_) - width / 2
        y: mid - height / 2
        // Leaning with the edge there.
        rotation: 90 + (edge.rightSide ? -1 : 1) * Math.atan(2 * edge.bulge * t / (edge.height / 2)) * 180 / Math.PI
        opacity: edge.labelOpacity
        text: edge.label.toLowerCase()
        textFormat: Text.PlainText
        color: edge.coloured ? Qt.darker(edge.tint, 2.3) : "#3f444a"
        font.family: Theme.displayFont
        font.pixelSize: edge.labelSize
    }
}
