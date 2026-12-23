import QtQuick
import Mudos

// One of the Store's categories on its front page (Free to keep, Deals, Top
// sellers…), a wide card in its grid: three of its covers fanned out at the
// left, its name and a line on what is in it beside them. A opens the category in full (StoreCategoryPage). Also the Search
// card at the end of the row (`search`: a magnifier instead of covers).
Item {
    id: card
    property string title: ""
    property string line: ""
    property var items: []           // the category's games: the first three are shown
    property bool search: false
    property bool selected: false
    signal activated()

    width: 420
    height: 200
    // Where it is beside the chosen card (-1, 1), and the selection's speed
    // (the view's lens): Liquid's cards step aside and lean (CardMotion).
    property int neighbour: 0
    property real lean: 0
    // The view draws the focus as a lens flowing between cards (CardLens).
    property bool lensed: false
    readonly property real chosenScale: 1.04
    CardMotion { id: moves; selected: card.selected; neighbour: card.neighbour; lean: card.lean; chosenScale: card.chosenScale }
    readonly property real moveX: moves.dx
    readonly property real moveY: moves.dy
    scale: moves.scale
    transform: moves.transforms
    opacity: moves.fade
    z: selected ? 2 : 1

    CardGlass {
        anchors { fill: parent; margins: -8 }
        selected: card.selected
        lensed: card.lensed
    }
    Rounded {
        anchors.fill: parent
        Glass {   // Liquid: the lens around the card is its glass
            anchors.fill: parent
            visible: Theme.surfaceStyle.material !== "liquid"
            radius: Theme.radius
        }
        Rectangle {   // Liquid: shaded as the panels are (Ui.liquidPanelShade)
            anchors.fill: parent
            visible: Theme.surfaceStyle.material === "liquid"
            color: Ui.liquidPanelShade
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Theme.fade(Theme.accent, card.selected ? 0.22 : 0.08) }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }
    }

    // Three covers, fanned (the middle one in front) at the left; the words
    // beside them. Sized from the card's height: the grid gives the room.
    readonly property real coverH: Math.max(40, height - 56)
    readonly property real coverW: coverH * 2 / 3
    Item {
        id: fan
        visible: !card.search
        anchors { left: parent.left; leftMargin: 22; verticalCenter: parent.verticalCenter }
        width: card.coverW * 1.55; height: card.coverH
        Repeater {
            model: [2, 0, 1]   // drawn back to front: right, left, then the middle
            Rounded {
                id: cover
                required property int modelData
                readonly property var game: card.items[modelData] || null
                readonly property int place: modelData === 0 ? 0 : modelData === 1 ? -1 : 1
                visible: !!game
                width: card.coverW * 0.86; height: card.coverH * 0.86
                x: (fan.width - width) / 2 + place * card.coverW * 0.36
                y: (fan.height - height) / 2 + (place === 0 ? -4 : 6)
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
    Item {   // the Search card's magnifier, in the covers' place
        id: glass
        visible: card.search
        anchors { left: parent.left; leftMargin: 22; verticalCenter: parent.verticalCenter }
        width: card.coverW * 1.55; height: card.coverH
        Item {
            anchors.centerIn: parent
            width: 104; height: 104
            Rectangle {
                width: 72; height: 72; radius: 36
                color: "transparent"
                border.width: 9
                border.color: card.selected ? Theme.accent : Theme.textDim
            }
            Rectangle {
                x: 62; y: 66
                width: 42; height: 11; radius: 5.5
                rotation: 45
                transformOrigin: Item.Left
                color: card.selected ? Theme.accent : Theme.textDim
            }
        }
    }

    Column {
        anchors { left: fan.right; leftMargin: 18; right: parent.right; rightMargin: 20; verticalCenter: parent.verticalCenter }
        spacing: 6
        Text {
            width: parent.width
            text: card.title
            color: Theme.text
            font.family: Theme.displayFont
            font.pixelSize: Theme.textBody + 2
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        Text {
            width: parent.width
            text: card.line
            color: card.selected ? Theme.accent : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.DemiBold
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
    }
    CardSheen {   // light across it as it is chosen (Liquid)
        anchors.fill: parent
        selected: card.selected
        lensed: card.lensed
        lean: card.lean
    }
    FocusRing {
        anchors.fill: parent
        visible: card.selected && !card.lensed
    }
    TapHandler {
        onTapped: {
            Ui.touchMode = true
            card.activated()
        }
    }
}
