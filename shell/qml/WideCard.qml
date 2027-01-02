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
    readonly property string saying: game && game.id && Busy.text("install:" + game.id) || badge

    Rounded {
        id: frame
        anchors.fill: parent
        GamePicture { anchors.fill: parent; game: card.game }
        Rectangle {   // unselected cards recede slightly so focus stands out
            anchors.fill: parent
            color: "#000000"
            opacity: card.selected ? 0 : Theme.cardDim
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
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
