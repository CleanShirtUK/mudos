import QtQuick

// Smooth bottom alpha mask for scrolling views so cards dissolve softly above
// the button hints instead of hard-clipping or sitting behind an opaque slab.
Rectangle {
    property Item target
    property real fadeHeight: 110
    anchors.fill: target
    visible: false
    layer.enabled: true
    gradient: Gradient {
        GradientStop { position: 0.0; color: "white" }
        GradientStop { position: Math.max(0.0, 1.0 - fadeHeight / Math.max(1, height)); color: "white" }
        GradientStop { position: Math.max(0.0, 1.0 - (fadeHeight * 0.35) / Math.max(1, height)); color: Qt.rgba(1, 1, 1, 0.45) }
        GradientStop { position: 1.0; color: "transparent" }
    }
}
