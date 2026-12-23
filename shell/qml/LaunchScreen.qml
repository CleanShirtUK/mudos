import QtQuick
import Mudos

// Shown between "Play" and the game's first window (and briefly while closing),
// with live progress stages (save sync, Proton prefix, shader compilation).
Rectangle {
    id: root
    property var game: ({})
    property string mode: "starting"     // "starting" | "stopping"
    property string stage: ""
    property string detail: ""
    color: Theme.background
    PanelSurface { anchors.fill: parent }

    GameArt {
        id: art
        // Liquid: whole and shaded, never see-through to the glass under it.
        readonly property bool liquid: Theme.surfaceStyle.material === "liquid"
        anchors.fill: parent
        art: root.game.art || {}
        title: ""
        provider: root.game.provider || ""
        kind: "hero"
        opacity: liquid ? 1 : 0.35
    }
    Rectangle {
        anchors.fill: parent
        visible: art.liquid
        color: Theme.fade(Theme.background, 0.65)
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(0, 0, 0, 0.25) }
            GradientStop { position: 0.55; color: Qt.rgba(0, 0, 0, 0.55) }
            GradientStop { position: 1.0; color: Qt.rgba(0, 0, 0, 0.90) }
        }
    }
    Column {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 132 }
        spacing: 20
        Text {
            width: parent.width
            text: root.game.title || ""
            color: "white"
            font.family: Theme.displayFont
            font.capitalization: Theme.displayCaps
            font.letterSpacing: Theme.displaySpacing
            font.pixelSize: Theme.textHero
            font.weight: Font.Bold
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
        }
        Row {
            spacing: 24
            BusyDots { anchors.verticalCenter: parent.verticalCenter }
            Column {
                spacing: 6
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    text: root.stage || (root.mode === "stopping" ? "Closing…" : "Starting…")
                    color: Qt.rgba(1, 1, 1, 0.92)
                    font.family: Theme.font
                    font.pixelSize: Theme.textLarge
                    font.weight: Font.Medium
                }
                Text {
                    visible: root.detail !== ""
                    text: root.detail
                    color: Qt.rgba(1, 1, 1, 0.72)
                    font.family: Theme.font
                    font.pixelSize: Theme.textBody
                }
            }
        }
    }
}
