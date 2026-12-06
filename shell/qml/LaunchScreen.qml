import QtQuick
import Mudos

// Shown between "Play" and the game's first window, so the player is never
// looking at a frozen home screen wondering whether anything happened.
Rectangle {
    id: root
    property var game: ({})
    color: Theme.background

    GameArt {
        anchors.fill: parent
        art: root.game.art || {}
        title: ""
        provider: root.game.provider || ""
        kind: "hero"
        opacity: 0.35
    }
    Column {
        anchors { left: parent.left; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 140 }
        spacing: 28
        Text {
            text: root.game.title || ""
            color: Theme.text
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
        }
        Row {
            spacing: 24
            BusyDots { anchors.verticalCenter: parent.verticalCenter }
            Text {
                text: "Starting…"
                color: Theme.textDim
                font.family: Theme.font
                font.pixelSize: Theme.textLarge
            }
        }
    }
}
