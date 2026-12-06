import QtQuick
import Mudos

// The surface material: translucent, lit from above, with a rim. Dense enough
// to read text on over any artwork; `light` for over the plain backdrop.
// Colours and depth come from the theme (Theme.surfaceStyle).
Rectangle {
    id: glass
    property bool light: false
    readonly property var style: Theme.surfaceStyle
    radius: Theme.radiusLarge
    color: light ? style.fillLight : style.fill
    border.width: style.rimWidth
    border.color: style.rim

    Rectangle {   // light falling on the top edge
        visible: glass.style.shineDepth > 0
        anchors.fill: parent
        anchors.margins: glass.border.width
        radius: Math.max(0, glass.radius - glass.border.width)
        gradient: Gradient {
            GradientStop { position: 0.0; color: glass.style.shine }
            GradientStop { position: glass.style.shineDepth; color: "transparent" }
        }
    }
}
