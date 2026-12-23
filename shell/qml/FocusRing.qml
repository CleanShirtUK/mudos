import QtQuick
import Mudos

// The focus: a ring in the accent with a glow that gently breathes, so the
// selected thing is findable from across the room. anchors.fill the item; it
// draws just outside. Width, glow and pulse come from the theme (Theme.focus).
Item {
    id: ring
    property real radius: Theme.radius
    property color tint: Theme.accent
    readonly property var style: Theme.focus
    anchors.margins: -style.gap

    ShaderEffect {   // glow: fading smoothly out from the ring, no edge of its own
        id: glow
        visible: ring.style.glowWidth > 0
        anchors.fill: parent
        anchors.margins: -spread
        readonly property real spread: ring.style.glowWidth * 1.8
        property size size: Qt.size(width, height)
        property real radius: ring.radius + ring.style.gap
        property real inset: spread
        property color color: Theme.fade(ring.tint, Math.min(1, ring.style.glowAlpha * 1.3))
        fragmentShader: "qrc:/shaders/ringglow.frag.qsb"
        SequentialAnimation on opacity {
            running: ring.visible && ring.style.pulse > 0
            paused: running && !Ui.ambient
            loops: Animation.Infinite
            NumberAnimation { from: ring.style.pulseLow; to: 1; duration: ring.style.pulse / 2; easing.type: Easing.InOutSine }
            NumberAnimation { from: 1; to: ring.style.pulseLow; duration: ring.style.pulse / 2; easing.type: Easing.InOutSine }
        }
    }
    Brackets {
        visible: ring.style.shape === "brackets"
        anchors.fill: parent
        size: Math.min(36, Math.min(ring.width, ring.height) / 4)
        thickness: ring.style.width
        color: Theme.lineHighContrast
    }
    Rectangle {   // ring
        visible: ring.style.shape !== "brackets"
        anchors.fill: parent
        radius: ring.radius + ring.style.gap
        color: "transparent"
        border.width: ring.style.width
        border.color: Theme.lineHighContrast
    }
    Rectangle {   // shine along the top of the ring
        visible: ring.style.shine > 0 && ring.style.shape !== "brackets"
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: ring.radius; rightMargin: ring.radius }
        height: 2
        color: Qt.rgba(1, 1, 1, ring.style.shine)
    }
}
