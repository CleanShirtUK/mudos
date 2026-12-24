import QtQuick
import Mudos

// The edge of one blade: curved metal (or the open blade's colour) bowing in
// towards the middle, its name down a channel cut into it. `inner` is where
// the edge is at its middle, where it bows in furthest; the item reaches far
// past it on the outer side, under the blades beyond.
Item {
    id: edge
    property bool rightSide: false
    property real inner: 0
    property real strip: 72
    property real bulge: 26
    property real grooveTop: 80
    property color tint: "#cfd5d9"
    property bool coloured: false
    property string label: ""
    property real labelSize: 34
    readonly property real shadowW: 22
    property real reach: 640
    // Paint only the strip (a sheet's own edge, OBS-03): what lies inside it
    // shows through, meeting it along the same curve. Off for the blades
    // stacked one under another, which are solid all the way under.
    property bool clipInner: false
    // Where the strip's inner boundary is at y, in this item.
    function innerX(y) {
        const t = (y - height / 2) / (height / 2)
        return rightSide ? shadowW + bulge * t * t + strip : width - shadowW - bulge * t * t - strip
    }
    x: rightSide ? inner - shadowW : inner + shadowW - reach
    width: reach

    ShaderEffect {
        anchors.fill: parent
        readonly property color tint: edge.tint
        readonly property real w: width
        readonly property real h: height
        readonly property real side: edge.rightSide ? 1 : 0
        readonly property real strip: edge.strip
        readonly property real bulge: edge.bulge
        readonly property real shadowW: edge.shadowW
        readonly property real grooveTop: edge.grooveTop
        readonly property real g0: 0.14
        readonly property real g1: 0.80
        readonly property real coloured: edge.coloured ? 1 : 0
        readonly property real clipInner: edge.clipInner ? 1 : 0
        fragmentShader: "qrc:/shaders/bladeedge.frag.qsb"
    }
    Text {
        id: name
        // Down the channel, reading from the top (turned a quarter clockwise
        // about its top left corner, so it hangs to the left of x).
        width: Math.min(implicitWidth, edge.height - edge.grooveTop - 90)   // a long title ends in "…", on the blade
        elide: Text.ElideRight
        readonly property real mid: edge.grooveTop + 30 + width / 2
        readonly property real t: (mid - edge.height / 2) / (edge.height / 2)
        readonly property real edgeX: edge.rightSide ? edge.shadowW + edge.bulge * t * t
                                                 : edge.width - edge.shadowW - edge.bulge * t * t
        readonly property real centre: edge.rightSide ? edgeX + 0.47 * edge.strip : edgeX - 0.47 * edge.strip
        x: centre + height / 2
        y: edge.grooveTop + 30
        rotation: 90
        transformOrigin: Item.TopLeft
        text: edge.label.toLowerCase()
        textFormat: Text.PlainText
        color: edge.coloured ? Qt.darker(edge.tint, 1.9) : "#5b6368"
        font.family: Theme.displayFont
        font.pixelSize: edge.labelSize
        style: Text.Raised
        styleColor: Qt.rgba(1, 1, 1, edge.coloured ? 0.25 : 0.55)
    }
}
