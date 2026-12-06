import QtQuick
import Mudos

// Glossy coloured "gel": the fill for whatever is selected or pressed.
// Saturated body, a white shine over the top half, a deeper base.
Rectangle {
    id: gel
    property color tint: Theme.accent
    radius: height / 2
    gradient: Gradient {
        GradientStop { position: 0.0; color: Qt.lighter(gel.tint, 1.25) }
        GradientStop { position: 0.55; color: gel.tint }
        GradientStop { position: 1.0; color: Qt.lighter(gel.tint, 1.45) }   // light through the bottom of the gel
    }
    border.width: 1
    border.color: Qt.darker(gel.tint, 1.35)

    Rectangle {   // the shine
        anchors { left: parent.left; right: parent.right; top: parent.top
                  // inset so the shine stays inside the curve, whether pill, row or sphere
                  leftMargin: Math.max(10, gel.radius * 0.5); rightMargin: anchors.leftMargin
                  topMargin: Math.max(2, gel.radius * 0.06) }
        height: parent.height * 0.46
        radius: Math.min(gel.radius, height / 2)
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(1, 1, 1, 0.55) }
            GradientStop { position: 1.0; color: Qt.rgba(1, 1, 1, 0.06) }
        }
    }
}
