import QtQuick
import Mudos

// A game in the store or ports catalogue: matches the unified Home GameCard
// design (240×360, Rounded + GameArt + FocusRing + top-left pill badge +
// crisp bottom gradient caption/price band).
Item {
    id: card
    property var game: ({})
    property bool selected: false
    readonly property var offers: game.offers || []
    readonly property var best: offers.find(o => o.store === game.best) || offers[0] || {}
    readonly property bool owned: (game.owned || []).length > 0
    readonly property var port: game.port || null
    signal activated()

    width: 240
    height: 360
    // Where it is beside the chosen card (-1, 1), and the selection's speed
    // (the view's lens): Liquid's cards step aside and lean (CardMotion).
    property int neighbour: 0
    property real lean: 0
    // The view draws the focus as a lens flowing between cards (CardLens).
    property bool lensed: false
    readonly property real chosenScale: 1.06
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
        id: frame
        anchors.fill: parent
        Rectangle { anchors.fill: parent; color: Theme.surface }
        GameArt {
            anchors.fill: parent
            art: ({
                cover: (card.game.art || {}).cover || (card.game.art || {}).wide || "",
                landscape: (card.game.art || {}).wide || "",
                hero: (card.game.art || {}).hero || "",
            })
            title: card.game.title || ""
            provider: card.port ? "ports" : (card.best.store || "other")
        }
        Rectangle {   // bottom title/price band
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: card.selected ? Math.max(92, infoCol.implicitHeight + 66) : 56
            Behavior on height { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.42; color: Theme.fade(Theme.scrim, 0.84) }
                GradientStop { position: 1; color: Theme.fade(Theme.scrim, 0.96) }
            }
            Column {
                id: infoCol
                visible: card.selected
                anchors { left: parent.left; right: parent.right; bottom: footerRow.top; margins: 12; bottomMargin: 4 }
                spacing: 2
                Text {
                    width: parent.width
                    text: card.game.title || ""
                    color: "white"
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall
                    font.weight: Font.DemiBold
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    visible: text !== ""
                    text: (card.port && card.port.subheading) || card.game.subheading || ""
                    color: Qt.rgba(1, 1, 1, 0.78)
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall - 4
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                    elide: Text.ElideRight
                }
            }
            Item {
                id: footerRow
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 12; rightMargin: 12; bottomMargin: 10 }
                height: 26
                Row {   // a dot per store
                    anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                    spacing: 6
                    Repeater {
                        model: card.offers
                        Rectangle {
                            required property var modelData
                            width: 11; height: 11; radius: 6
                            color: Theme.providerColor(modelData.store)
                            border.color: Qt.rgba(1, 1, 1, 0.7)
                            border.width: 1
                        }
                    }
                }
                Text {
                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                    text: card.port ? (card.port.installed ? "Installed"
                                       : card.port.rom === "missing" ? "Add game copy"
                                       : card.port.rom === "unowned" ? "Needs PC game"
                                       : card.port.rom === "owned" ? "Ready"
                                       : card.port.rom === "romm" ? "Ready (RomM)" : "Ready")
                        : card.owned ? "Owned" : card.best.price || ""
                    color: card.port ? (card.port.installed || (card.port.rom !== "missing" && card.port.rom !== "unowned") ? Theme.good : Theme.warn)
                        : card.owned ? Theme.good : card.best.free ? Theme.good : "white"
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall - 2
                    font.weight: Font.Bold
                }
            }
        }
    }

    // Port designation pill ("Recomp", "Native Port", "Engine Port")
    Rectangle {
        visible: !!card.port
        anchors { left: frame.left; top: frame.top; margins: 12 }
        width: system.implicitWidth + 22
        height: 32
        radius: Theme.pill(32)
        color: Theme.accent
        Text {
            id: system
            anchors.centerIn: parent
            text: card.port ? (card.port.designation || (card.port.consoles || []).join(" · ") || "Port") : ""
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textSmall - 2
            font.weight: Font.Bold
        }
    }

    // Discount / Free tag
    Rectangle {
        visible: !card.owned && !card.port && (card.game.discount > 0 || !!card.game.freeFrom)
        anchors { left: frame.left; top: frame.top; margins: 12 }
        width: tag.implicitWidth + 22
        height: 32
        radius: Theme.pill(32)
        color: card.game.freeFrom ? Theme.accent : Theme.good
        Text {
            id: tag
            anchors.centerIn: parent
            text: card.game.freeFrom ? qsTr("Free %1").arg(Format.date(new Date(card.game.freeFrom)))
                : card.best.free && card.best.freeToKeep
                    ? qsTr("Free until %1").arg(Format.date(new Date(card.best.until))) : "−" + card.game.discount + "%"
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textSmall - 2
            font.weight: Font.Bold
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
