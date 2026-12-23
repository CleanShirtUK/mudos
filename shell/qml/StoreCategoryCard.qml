import QtQuick
import Mudos

// One of the Store's categories on its front page (Free to keep, Deals, Top
// sellers…): three of its covers fanned out, its name, and a line on what is
// in it. A opens the category in full (StoreCategoryPage). Also the Search
// card at the end of the row (`search`: a magnifier instead of covers).
Item {
    id: card
    property string title: ""
    property string line: ""
    property var items: []           // the category's games: the first three are shown
    property bool search: false
    property bool selected: false
    signal activated()

    width: 300
    height: 300
    scale: selected ? 1.06 : 1.0
    z: selected ? 2 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

    LiquidGlass {
        visible: Theme.surfaceStyle.material === "liquid"
        anchors { fill: parent; margins: -8 }
        radius: Theme.radius + 8
        bevel: 18
        refraction: card.selected ? 64 : 36
        aberration: card.selected ? 1.1 : 0.6
        frost: 2
        shine: card.selected ? 1.3 : 0.8
        tint: card.selected ? Theme.fade(Theme.accent, 0.16) : Qt.rgba(1, 1, 1, 0.05)
    }
    Rounded {
        anchors.fill: parent
        Glass {   // Liquid: the lens around the card is its glass
            anchors.fill: parent
            visible: Theme.surfaceStyle.material !== "liquid"
            radius: Theme.radius
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Theme.fade(Theme.accent, card.selected ? 0.22 : 0.08) }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }
    }

    // Three covers, fanned: the middle one in front.
    Item {
        id: fan
        visible: !card.search
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 26 }
        width: 220; height: 168
        Repeater {
            model: [2, 0, 1]   // drawn back to front: right, left, then the middle
            Rounded {
                id: cover
                required property int modelData
                readonly property var game: card.items[modelData] || null
                readonly property int place: modelData === 0 ? 0 : modelData === 1 ? -1 : 1
                visible: !!game
                width: 104; height: 156
                x: (fan.width - width) / 2 + place * 62
                y: place === 0 ? 0 : 10
                rotation: place * 7
                z: place === 0 ? 2 : 1
                radius: Theme.radius / 2
                GameArt {
                    anchors.fill: parent
                    art: cover.game ? ({
                        cover: (cover.game.art || {}).cover || (cover.game.art || {}).wide || "",
                        landscape: (cover.game.art || {}).wide || "",
                        hero: (cover.game.art || {}).hero || "",
                    }) : ({})
                    title: cover.game ? cover.game.title || "" : ""
                    provider: cover.game && cover.game.port ? "ports" : "other"
                }
            }
        }
    }
    Item {   // the Search card's magnifier
        visible: card.search
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 52 }
        width: 120; height: 120
        Rectangle {
            width: 80; height: 80; radius: 40
            color: "transparent"
            border.width: 10
            border.color: card.selected ? Theme.accent : Theme.textDim
        }
        Rectangle {
            x: 68; y: 74
            width: 48; height: 12; radius: 6
            rotation: 45
            transformOrigin: Item.Left
            color: card.selected ? Theme.accent : Theme.textDim
        }
    }

    Column {
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 20; bottomMargin: 22 }
        spacing: 4
        Text {
            width: parent.width
            text: card.title
            color: Theme.text
            font.family: Theme.displayFont
            font.pixelSize: Theme.textBody + 2
            font.weight: Font.Bold
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
        }
        Text {
            width: parent.width
            visible: text !== ""
            text: card.line
            color: card.selected ? Theme.accent : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
        }
    }
    FocusRing {
        anchors.fill: parent
        visible: card.selected
    }
    TapHandler {
        onTapped: {
            Ui.touchMode = true
            card.activated()
        }
    }
}
