import QtQuick
import Mudos

// The selection material: glossy coloured "gel". Body lit lighter at the top
// and bottom, a darker edge, a white shine over the top half. How strong each
// is comes from the theme (Theme.gel); 1 / 0 everywhere gives flat colour.
Rectangle {
    id: gel
    property color tint: Theme.accent
    readonly property var style: Theme.gel
    radius: height / 2
    gradient: Gradient {
        GradientStop { position: 0.0; color: Qt.lighter(gel.tint, gel.style.lift) }
        GradientStop { position: 0.55; color: gel.tint }
        GradientStop { position: 1.0; color: Qt.lighter(gel.tint, gel.style.glow) }
    }
    border.width: gel.style.edge > 1 ? 1 : 0
    border.color: Qt.darker(gel.tint, gel.style.edge)

    Rectangle {   // the shine
        visible: gel.style.shine > 0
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
}
