import QtQuick
import QtQuick.Shapes

// A darker band across the top (or, `footer`, the foot) of a blade, square
// along its left side. With a `bulge` its outer end follows the blade's curved
// edge (OBS-03) instead of stopping square beside it: the edge is
// x = width - bulge * t², t running from -1 at the top of the blade
// (`bladeHeight` tall, this band `bladeY` down it) to 1 at its foot, the
// same curve BladeEdge draws.
Item {
    id: band
    property bool footer: false
    property real bulge: 0
    property real bladeHeight: height
    property real bladeY: 0
    readonly property real r: Math.min(44, height / 2)
    // How far in from its curved end the bright line along its inner edge
    // stops: where the edge's strip starts (it is drawn over this end).
    property real lineInset: 40

    // Where the outer end is at y (in the band).
    function endX(y) {
        if (band.bulge <= 0 || band.bladeHeight <= 0) return width
        const t = (band.bladeY + y - band.bladeHeight / 2) / (band.bladeHeight / 2)
        return width - band.bulge * t * t
    }
    // The curve is a parabola in y, so one quadratic segment draws it
    // exactly: its control point is where the tangents at both ends meet.
    function slope(y) {
        if (band.bulge <= 0 || band.bladeHeight <= 0) return 0
        const t = (band.bladeY + y - band.bladeHeight / 2) / (band.bladeHeight / 2)
        return -2 * band.bulge * t / (band.bladeHeight / 2)
    }
    function controlX(y0, y1) { return endX(y0) + slope(y0) * (y1 - y0) / 2 }

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1
            fillGradient: LinearGradient {
                x1: 0; y1: 0; x2: 0; y2: band.height
                GradientStop { position: 0; color: band.footer ? "#523e4448" : "#8c2e3338" }
                GradientStop { position: 0.65; color: "#69383d42" }
                GradientStop { position: 1; color: band.footer ? "#9e23262b" : "#4d4d5257" }
            }
            // Square along x = 0, where the sheet meets the screen's left
            // edge (OBS-03), and along the blade's own top (or foot); only
            // the end beside the curve is rounded, then runs up (or down)
            // the curve to the square corner.
            startX: 0; startY: band.footer ? band.height : 0
            PathLine { x: 0; y: band.footer ? 0 : band.height }
            PathLine { x: band.endX(band.footer ? 0 : band.height) - band.r; y: band.footer ? 0 : band.height }
            PathQuad { controlX: band.endX(band.footer ? 0 : band.height); controlY: band.footer ? 0 : band.height
                       x: band.endX(band.footer ? band.r : band.height - band.r); y: band.footer ? band.r : band.height - band.r }
            PathQuad {   // along the curve, to the square corner
                readonly property real y0: band.footer ? band.r : band.height - band.r
                readonly property real y1: band.footer ? band.height : 0
                controlX: band.controlX(y0, y1); controlY: (y0 + y1) / 2
                x: band.endX(y1); y: y1
            }
            PathLine { x: 0; y: band.footer ? band.height : 0 }
        }
    }
    Rectangle {   // the bright line along its inner edge, meeting the edge's strip
        x: 0
        width: band.endX(band.footer ? 0 : band.height) - band.lineInset
        y: band.footer ? 0 : band.height - height
        height: 2
        color: "#88ffffff"
    }
}
