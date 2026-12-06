import QtQuick
import Mudos

// The focus: a gel-coloured ring with a glow that gently breathes, so the
// selected thing is findable from across the room. Put it in the item and
// anchors.fill the item; it draws just outside.
Item {
    id: ring
    property real radius: Theme.radius
    property color tint: Theme.accent
    property int gap: 6
    anchors.margins: -gap

    Rectangle {   // glow
        id: glow
        anchors.fill: parent
        anchors.margins: -6
        radius: ring.radius + ring.gap + 6
        color: "transparent"
        border.width: 8
        border.color: Theme.fade(ring.tint, 0.35)
        SequentialAnimation on opacity {
            running: ring.visible
            loops: Animation.Infinite
            NumberAnimation { from: 0.35; to: 1; duration: Theme.pulse / 2; easing.type: Easing.InOutSine }
            NumberAnimation { from: 1; to: 0.35; duration: Theme.pulse / 2; easing.type: Easing.InOutSine }
        }
    }
    Rectangle {   // ring
        anchors.fill: parent
        radius: ring.radius + ring.gap
        color: "transparent"
        border.width: Theme.focusWidth
        border.color: Qt.lighter(ring.tint, 1.15)
    }
    Rectangle {   // shine along the top of the ring
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: ring.radius; rightMargin: ring.radius }
        height: 2
        color: Qt.rgba(1, 1, 1, 0.7)
    }
}
