import QtQuick
import Mudos

// The surface material: translucent, lit from above, with a rim. Dense enough
// to read text on over any artwork; `light` for over the plain backdrop.
// From the theme (Theme.surfaceStyle, Theme.shape): colours, shine, rim,
// rounded or chamfered corners, corner brackets, an accent line on top.
Item {
    id: glass
    property bool light: false
    // Opaque underneath: for dialogs over busy screens, where text behind the
    // panel would otherwise show through its glass.
    property bool solid: false
    property real radius: Theme.radiusLarge
    readonly property var style: Theme.surfaceStyle
    readonly property bool chamfer: Theme.shape.corner === "chamfer"
    readonly property color fill: light ? style.fillLight : style.fill

    // Liquid glass (surface.material "liquid"): refracts the scene behind.
    readonly property bool liquid: style.material === "liquid"
    LiquidGlass {
        visible: glass.liquid
        anchors.fill: parent
        radius: glass.radius
        frost: 9
        refraction: 30
        tint: glass.solid ? Qt.rgba(0.04, 0.05, 0.08, 0.62) : Qt.rgba(0.04, 0.05, 0.08, 0.30)
    }
    Rectangle {
        visible: glass.solid && !glass.chamfer && !glass.liquid
        anchors.fill: parent
        radius: glass.radius
        color: Theme.background
    }
    ChamferRect {
        visible: glass.solid && glass.chamfer && !glass.liquid
        anchors.fill: parent
        cut: glass.radius
        fill: Theme.background
    }
    Rectangle {
        id: round
        visible: !glass.chamfer && !glass.liquid
        anchors.fill: parent
        radius: glass.radius
        color: glass.fill
        border.width: glass.style.rimWidth
        border.color: glass.style.rim
        Rectangle {   // light falling on the top edge
            visible: glass.style.shineDepth > 0
            anchors.fill: parent
            anchors.margins: round.border.width
            radius: Math.max(0, round.radius - round.border.width)
            gradient: Gradient {
                GradientStop { position: 0.0; color: glass.style.shine }
                GradientStop { position: glass.style.shineDepth; color: "transparent" }
            }
        }
    }
    ChamferRect {
        visible: glass.chamfer && !glass.liquid
        anchors.fill: parent
        cut: glass.radius
        stops: [Qt.tint(glass.fill, glass.style.shine), glass.fill, glass.fill, glass.fill]
        positions: [0, Math.max(0.01, glass.style.shineDepth), 0.5, 1]
        stroke: glass.style.rim
        strokeWidth: glass.style.rimWidth
    }
    Rectangle {   // accent line along the top
        visible: glass.style.accentLine > 0
        anchors { left: parent.left; right: parent.right; top: parent.top
                  leftMargin: glass.chamfer ? glass.radius + 8 : glass.radius; rightMargin: glass.radius }
        height: glass.style.accentLine
        color: Theme.accent
    }
    Brackets {
        visible: glass.style.brackets > 0
        anchors { fill: parent; margins: -4 }
        size: glass.style.brackets
        color: Theme.fade(Theme.accent, 0.9)
    }
}
