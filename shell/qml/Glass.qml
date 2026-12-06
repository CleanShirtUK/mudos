import QtQuick
import Mudos

// A frosted glass surface: translucent, lit from above, with a bright rim.
// Dense enough to read text on over any artwork; lighter over our own backdrop.
Rectangle {
    id: glass
    property bool light: false          // over the plain backdrop: show more of it
    radius: Theme.radiusLarge
    color: light ? Theme.glassLight : Theme.glass
    border.width: 1
    border.color: Theme.glassRim

    Rectangle {   // light falling on the top edge
        anchors.fill: parent
        anchors.margins: 1
        radius: glass.radius - 1
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.glassShine }
            GradientStop { position: 0.35; color: "transparent" }
        }
    }
}
