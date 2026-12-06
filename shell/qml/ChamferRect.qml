import QtQuick
import QtQuick.Shapes
import Mudos

// A panel with two corners cut at 45° (top left, bottom right): the angular
// alternative to rounded corners (shape.corner "chamfer"). Solid or a
// four-stop vertical gradient (stops: [c0, c1, c2, c3] at positions p).
Shape {
    id: root
    property real cut: 12
    property color fill: "transparent"
    property var stops: null            // four colours, or null for solid fill
    property var positions: [0, 0.45, 0.5, 1]
    property color stroke: "transparent"
    property real strokeWidth: 0
    readonly property var s: stops || [fill, fill, fill, fill]
    readonly property real h: strokeWidth / 2     // keep the stroke inside the item
    preferredRendererType: Shape.CurveRenderer

    ShapePath {
        strokeColor: root.strokeWidth > 0 ? root.stroke : "transparent"
        strokeWidth: root.strokeWidth > 0 ? root.strokeWidth : -1
        joinStyle: ShapePath.MiterJoin
        fillGradient: LinearGradient {
            x1: 0; y1: 0; x2: 0; y2: root.height
            GradientStop { position: root.positions[0]; color: root.s[0] }
            GradientStop { position: root.positions[1]; color: root.s[1] }
            GradientStop { position: root.positions[2]; color: root.s[2] }
            GradientStop { position: root.positions[3]; color: root.s[3] }
        }
        startX: root.cut + root.h; startY: root.h
        PathLine { x: root.width - root.h; y: root.h }
        PathLine { x: root.width - root.h; y: root.height - root.cut - root.h }
        PathLine { x: root.width - root.cut - root.h; y: root.height - root.h }
        PathLine { x: root.h; y: root.height - root.h }
        PathLine { x: root.h; y: root.cut + root.h }
        PathLine { x: root.cut + root.h; y: root.h }
    }
}
