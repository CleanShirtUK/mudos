import QtQuick
import Mudos

// A focusable game tile. Delegates of game models get the model roles.
Item {
    id: card
    property var game: ({})
    property real progress: -2      // install progress (0..1), -1 busy, -2 none
    property bool selected: false
    signal activated()

    width: 264
    height: 352
    scale: selected ? 1.06 : 1.0
    z: selected ? 2 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

    Rectangle {
        id: frame
        anchors.fill: parent
        radius: Theme.radius
        color: Theme.surface
        clip: true
        layer.enabled: true    // rounded clip for the artwork

        GameArt {
            anchors.fill: parent
            art: card.game.art
            title: card.game.title || ""
            provider: card.game.provider || ""
        }
        Rectangle {   // not installed: dim, with a download badge
            anchors.fill: parent
            visible: card.game.installed === false && card.progress < -1
            color: "#66000000"
            Rectangle {
                anchors { right: parent.right; top: parent.top; margins: 12 }
                width: 44; height: 44; radius: 22
                color: "#cc0b0e14"
                Text { anchors.centerIn: parent; text: "↓"; color: Theme.text; font.pixelSize: 26; font.bold: true }
            }
        }
        Rectangle {   // install progress
            visible: card.progress > -2
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 10
            color: "#aa000000"
            ProgressStrip { anchors.fill: parent; value: card.progress }
        }
    }
    Rectangle {
        anchors.fill: parent
        anchors.margins: -Theme.focusWidth - 2
        radius: Theme.radius + Theme.focusWidth + 2
        color: "transparent"
        border.width: Theme.focusWidth
        border.color: Theme.accent
        visible: card.selected
    }
}
