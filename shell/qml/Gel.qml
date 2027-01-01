import QtQuick
import Mudos

// The selection material. Theme.gel.material picks it:
//   "gel"    glossy colour: lit top and bottom, darker edge, a white shine
//   "chrome" polished metal (gel.chrome: four colours, a specular break at
//            the middle) with an accent edge underneath (gel.accentEdge)
//   "brutal" a flat block of colour with a hard edge (gel.border)
// Corners follow the theme (Theme.shape.corner); `material` and `chamfer`
// can be set where the look must not change (controller button glyphs).
Item {
    id: gel
    property color tint: Theme.accent
    property real radius: Theme.pill(height)
    readonly property var style: Theme.gel
    property string material: style.material
    property bool chamfer: Theme.shape.corner === "chamfer"
    readonly property bool chrome: material === "chrome"
    readonly property var stops: chrome ? style.chrome
        : [Qt.lighter(tint, style.lift), tint, tint, Qt.lighter(tint, style.glow)]
    readonly property var positions: chrome ? [0, 0.48, 0.52, 1] : [0, 0.55, 0.56, 1]

    // "liquid": a flat block of the colour (the glass is the panel's, not
    // the choice's).
    LiquidGlass {
        flat: true
        visible: gel.material === "liquid"
        anchors.fill: parent
        radius: gel.radius
        refraction: 24
        aberration: 0.25
        frost: 2
        shine: 1.1
        tint: Theme.fade(gel.tint, 0.5)
    }
    // "brutal": a solid block of the colour with a hard edge (gel.border), in
    // the theme's own corner.
    Rectangle {
        visible: gel.material === "brutal"
        anchors.fill: parent
        radius: gel.radius
        color: gel.tint
        border.width: gel.style.border
        border.color: gel.style.borderColor
    }
    // "flat": a solid block of the colour, square (teletext).
    Rectangle {
        visible: gel.material === "flat"
        anchors.fill: parent
        color: gel.tint
    }
    // "glow": a soft band of light with a bright rim (the cross bar's selection).
    Rectangle {
        visible: gel.material === "glow"
        anchors.fill: parent
        anchors.margins: -6
        radius: Math.min(gel.radius, 8) + 6
        color: "transparent"
        border.width: 6
        border.color: Qt.rgba(1, 1, 1, 0.10)
    }
    Rectangle {
        visible: gel.material === "glow"
        anchors.fill: parent
        radius: Math.min(gel.radius, 8)
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.55)
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.30) }
            GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, 0.16) }
            GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.24) }
        }
    }
    Rectangle {
        id: body
        visible: !gel.chamfer && gel.material === "gel" || !gel.chamfer && gel.chrome
        anchors.fill: parent
        radius: gel.radius
        gradient: Gradient {
            GradientStop { position: gel.positions[0]; color: gel.stops[0] }
            GradientStop { position: gel.positions[1]; color: gel.stops[1] }
            GradientStop { position: gel.positions[2]; color: gel.stops[2] }
            GradientStop { position: gel.positions[3]; color: gel.stops[3] }
        }
        border.width: gel.chrome || gel.style.edge > 1 ? 1 : 0
        border.color: gel.chrome ? Qt.darker(gel.style.chrome[3], 1.6) : Qt.darker(gel.tint, gel.style.edge)
    }
    ChamferRect {
        visible: gel.chamfer && (gel.material === "gel" || gel.chrome)
        anchors.fill: parent
        cut: Math.min(gel.height / 3, 14)
        stops: gel.stops
        positions: gel.positions
        stroke: gel.chrome ? Qt.darker(gel.style.chrome[3], 1.6) : Qt.darker(gel.tint, gel.style.edge)
        strokeWidth: 1
    }
    Rectangle {   // the shine (gel only)
        visible: gel.material === "gel" && !gel.chamfer && gel.style.shine > 0
        anchors { left: parent.left; right: parent.right; top: parent.top
                  // inset so the shine stays inside the curve, whether pill, row or sphere
                  leftMargin: Math.max(10, gel.radius * 0.5); rightMargin: anchors.leftMargin
                  topMargin: Math.max(2, gel.radius * 0.06) }
        height: parent.height * 0.46
        radius: Math.min(gel.radius, height / 2)
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, gel.style.shine) }
            GradientStop { position: 1.0; color: Qt.rgba(1, 1, 1, gel.style.shineEnd) }
        }
    }
    Rectangle {   // accent edge (chrome): the selection's colour, glowing underneath
        visible: gel.chrome && gel.style.accentEdge > 0
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom
                  leftMargin: gel.chamfer ? 4 : gel.radius; rightMargin: gel.chamfer ? Math.min(gel.height / 3, 14) + 2 : gel.radius }
        height: gel.style.accentEdge
        color: gel.tint
        Rectangle { anchors { fill: parent; margins: -3 } radius: 3; color: Theme.fade(gel.tint, 0.35); z: -1 }
    }
}
