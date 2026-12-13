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

    Rectangle {   // glow
        id: glow
        visible: ring.style.glowWidth > 0
        anchors.fill: parent
        anchors.margins: -ring.style.glowWidth * 0.75
        radius: ring.radius + ring.style.gap + ring.style.glowWidth * 0.75
        color: "transparent"
        border.width: ring.style.glowWidth
        border.color: Theme.fade(ring.tint, ring.style.glowAlpha)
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
