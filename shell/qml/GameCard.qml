import QtQuick
import Mudos

// A focusable game tile. Delegates of game models get the model roles.
Item {
    id: card
    property var game: ({})
    property real progress: -2      // install progress (0..1), -1 busy, -2 none
    property bool selected: false
    readonly property bool blocked: !!card.game.blocked && !card.game.installed
    signal activated()

    // 2:3, the shape of SteamGridDB's portrait grids (600×900): covers fit uncropped.
    width: 240
    height: 360
    scale: selected ? 1.06 : 1.0
    z: selected ? 2 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

    Rounded {
        id: frame
        anchors.fill: parent
        // Cannot be installed yet (a base ROM is missing): greyed out.
        saturation: card.blocked ? -1.0 : 0
        brightness: card.blocked ? -0.2 : 0
        Rectangle { anchors.fill: parent; color: Theme.surface }
        GameArt {
            anchors.fill: parent
            art: card.game.art
            title: card.game.title || ""
            provider: card.game.provider || ""
        }
        Rectangle {   // not installed: dim, with a download badge
            anchors.fill: parent
            visible: card.game.installed === false && card.progress < -1 && !card.blocked
            color: Theme.dim
            Rectangle {
                anchors { right: parent.right; top: parent.top; margins: 12 }
                width: 44; height: 44; radius: 22
                color: Theme.fade(Theme.background, 0.8)
                Text { anchors.centerIn: parent; text: "↓"; color: Theme.text; font.family: Theme.font; font.pixelSize: Theme.textBody; font.bold: true }
            }
        }
        Rectangle {   // install progress
            visible: card.progress > -2
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 10
            color: Theme.scrim
            ProgressStrip { anchors.fill: parent; value: card.progress }
        }
    }
    Rectangle {   // what is missing, along the top (the title stays readable below)
        visible: card.blocked
        anchors { left: frame.left; right: frame.right; top: frame.top }
        height: 48
        // Outside the greyed frame, so it keeps its colour; rounded to match.
        topLeftRadius: frame.chamfer ? 0 : Theme.radius
        topRightRadius: frame.chamfer ? 0 : Theme.radius
        color: Theme.scrim
        Text {
            anchors { fill: parent; leftMargin: 14; rightMargin: 14 }
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
            text: "Needs base ROM"
            color: Theme.warn
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
    }
    FocusRing {
        anchors.fill: parent
        visible: card.selected
    }
}
