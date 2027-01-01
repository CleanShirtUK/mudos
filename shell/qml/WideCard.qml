import QtQuick
import Mudos

// A game as a wide picture with its logo on it (Home's rows): its hero art,
// or without a logo its name. As GameCard: a badge, and an install's progress.
Item {
    id: card
    property var game: ({})
    property real progress: -2      // install progress (0..1), -1 busy, -2 none
    property bool selected: false
    property bool lensed: false     // the view draws the focus (CardLens)
    property string badge: ""
    property string badgeTone: "accent"
    signal activated()
    width: 320
    height: 180
    readonly property real chosenScale: Theme.panes ? 1 : 1.06
    CardMotion { id: moves; selected: card.selected; chosenScale: card.chosenScale }
    readonly property real moveY: moves.dy
    scale: moves.scale
    transform: moves.transforms
    opacity: moves.fade
    z: selected ? 2 : 1
    readonly property var pictures: (game && game.art) || ({})
    readonly property string saying: game && game.id && Busy.text("install:" + game.id) || badge

    // In here a thing is hidden by its opacity: Rounded draws from a hidden
    // item, where one whose `visible` comes later is never drawn.
    Rounded {
        id: frame
        anchors.fill: parent
        Rectangle { anchors.fill: parent; color: Theme.surface }
        GameArt {
            id: art
            anchors.fill: parent
            kind: "hero"
            art: card.pictures
            provider: (card.game && card.game.provider) || ""
            decodeSize: Qt.size(640, 360)
        }
        // A picture chosen for the hero has no name on it; the others do.
        readonly property bool bare: !art.ready || art.source === card.pictures.hero
        Rectangle {
            anchors.fill: parent
            opacity: frame.bare ? 1 : 0
            color: Qt.rgba(0, 0, 0, logo.usable ? 0.3 : 0.42)
        }
        Image {
            id: logo
            readonly property string address: card.pictures.logo && !Ui.artMissing(card.pictures.logo) ? card.pictures.logo : ""
            readonly property bool usable: status === Image.Ready
            opacity: frame.bare && usable ? 1 : 0
            anchors.centerIn: parent
            width: parent.width * 0.68
            height: parent.height * 0.6
            source: art.artUrl(address)
            sourceSize: Qt.size(440, 220)
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            mipmap: true
            onStatusChanged: if (status === Image.Error) Ui.markArtMissing(address)
        }
        Text {
            opacity: frame.bare && (logo.address === "" || logo.status === Image.Error) ? 1 : 0
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 16 }
            text: (card.game && card.game.title) || ""
            textFormat: Text.PlainText
            color: "white"
            font.family: Theme.headingFont
            font.pixelSize: Theme.textBody
            font.weight: Font.Bold
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            elide: Text.ElideRight
        }
    }
    Rectangle {
        visible: card.saying !== ""
        anchors { left: frame.left; top: frame.top; margins: 8 }
        width: said.implicitWidth + 20
        height: Math.max(32, said.implicitHeight + 4)
        radius: Theme.pill(32)
        color: card.badgeTone === "good" ? Theme.good : card.badgeTone === "warn" ? Theme.warn : Theme.badge
        Text {
            id: said
            anchors.centerIn: parent
            text: card.saying
            color: Theme.on(parent.color)
            font.family: Theme.font
            font.pixelSize: Theme.textBadge
            font.weight: Font.Bold
        }
    }
    ProgressStrip {
        visible: card.progress > -2
        anchors { left: frame.left; right: frame.right; bottom: frame.bottom; margins: Theme.panes ? Theme.edge : 12 }
        height: 10
        value: card.progress
    }
    Rectangle {
        visible: Theme.surfaceStyle.cardRim > 0 && !card.selected
        anchors.fill: frame
        radius: Theme.radius
        color: "transparent"
        border.width: Theme.surfaceStyle.cardRim
        border.color: Theme.surfaceStyle.rim
    }
    CoverGlass { anchors.fill: parent; picture: frame; shown: card.selected }
    CardChosen { anchors.fill: parent; selected: card.selected && !Theme.glassy; lensed: card.lensed }
    TapHandler { onTapped: { Ui.touchMode = true; card.activated() } }
}
