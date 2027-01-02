import QtQuick
import Mudos

// A game in the store or ports catalogue: matches the unified Home GameCard
// design (240×360, Rounded + GameArt + FocusRing + top-left pill badge +
// crisp bottom gradient caption/price band).
Item {
    id: card
    property var game: ({})
    property bool selected: false
    // The artwork alone, where the page says the rest beside it.
    property bool plain: false
    // The chosen card names its game: off where the page does.
    property bool caption: true
    readonly property var offers: game.offers || []
    readonly property var best: offers.find(o => o.store === game.best) || offers[0] || {}
    readonly property bool owned: (game.owned || []).length > 0
    readonly property var port: game.port || null
    signal activated()

    width: 240
    height: 360
    // The view draws the focus as a lens sliding between cards (CardLens).
    property bool lensed: false
    readonly property real chosenScale: 1.03
    CardMotion { id: moves; selected: card.selected; chosenScale: card.chosenScale }
    readonly property real moveY: moves.dy
    scale: moves.scale
    transform: moves.transforms
    opacity: moves.fade
    z: selected ? 2 : 1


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
            title: card.selected && card.caption && !card.plain ? "" : card.game.title || ""   // the band says it then
            footReserve: card.plain ? 0 : 44
            provider: card.port ? "ports" : (card.best.store || "other")
        }
        Rectangle {   // bottom title/price band
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            visible: !card.plain
            height: card.selected && card.caption ? Math.max(92, infoCol.implicitHeight + 66) : 56
            Behavior on height { NumberAnimation { duration: Motion.moveTime; easing.type: Motion.curve } }
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.42; color: Theme.fade(Theme.scrim, 0.84) }
                GradientStop { position: 1; color: Theme.fade(Theme.scrim, 0.96) }
            }
            Column {
                id: infoCol
                visible: card.selected && card.caption
                anchors { left: parent.left; right: parent.right; bottom: footerRow.top; margins: 12; bottomMargin: 4 }
                spacing: 2
                Text {
                    width: parent.width
                    text: card.game.title || ""
                    textFormat: Text.PlainText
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
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }
            }
            Item {
                id: footerRow
                anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 12; rightMargin: 12; bottomMargin: 10 }
                height: 26
                Text {   // where it is sold
                    anchors { left: parent.left; right: price.left; rightMargin: 8; verticalCenter: parent.verticalCenter }
                    text: card.offers.length > 1 ? qsTr("%1 stores").arg(Format.number(card.offers.length))
                        : card.offers.length ? (card.offers[0].store === "epic" ? "Epic" : Format.providerName(card.offers[0].store)) : ""
                    color: Qt.rgba(1, 1, 1, 0.8)
                    font.family: Theme.font
                    font.pixelSize: Theme.textBadge
                    elide: Text.ElideRight
                }
                Text {
                    id: price
                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                    width: Math.min(implicitWidth, parent.width)
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Theme.textBadge - 2
                    elide: Text.ElideRight
                    text: card.port ? (card.port.installed ? qsTr("Installed")
                                       : card.port.rom === "missing" ? qsTr("Add game copy")
                                       : card.port.rom === "unowned" ? qsTr("Needs PC game")
                                       : card.port.rom === "owned" ? qsTr("Ready")
                                       : card.port.rom === "romm" ? qsTr("Ready (RomM)") : qsTr("Ready"))
                        : card.owned ? qsTr("Owned") : card.best.price || ""
                    color: card.port ? (card.port.installed || (card.port.rom !== "missing" && card.port.rom !== "unowned") ? Theme.good : Theme.warn)
                        : card.owned ? Theme.good : card.best.free ? Theme.good : "white"
                    font.family: Theme.font
                    font.pixelSize: Theme.textSmall - 2
                    font.weight: Font.Bold
                }
            }
        }
        Rectangle {   // unselected cards recede slightly so focus stands out
            anchors.fill: parent
            color: "#000000"
            opacity: card.selected ? 0 : Theme.cardDim
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        }
    }

    // Port designation pill ("Recomp", "Native Port", "Engine Port")
    Rectangle {
        visible: !!card.port && !card.plain
        anchors { left: frame.left; top: frame.top; margins: 12 }
        width: system.implicitWidth + 22
        height: Math.max(32, system.implicitHeight + 4)
        radius: Theme.pill(32)
        color: Theme.badge
        Text {
            id: system
            anchors.centerIn: parent
            text: card.port ? (card.port.designation || (card.port.consoles || []).join(", ") || qsTr("Port")) : ""
            color: Theme.on(parent.color)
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
        height: Math.max(32, tag.implicitHeight + 4)
        radius: Theme.pill(32)
        color: card.game.freeFrom ? Theme.accent : Theme.good
        Text {
            id: tag
            anchors.centerIn: parent
            text: card.game.freeFrom ? qsTr("Free %1").arg(Format.date(new Date(card.game.freeFrom)))
                : card.best.free && card.best.freeToKeep
                    ? qsTr("Free until %1").arg(Format.date(new Date(card.best.until))) : "−" + card.game.discount + "%"
            color: Theme.on(parent.color)
            font.family: Theme.font
            font.pixelSize: Theme.textSmall - 2
            font.weight: Font.Bold
        }
    }
    Rectangle {   // a hard edge round the cover (surface.cardRim), under the focus ring
        visible: Theme.surfaceStyle.cardRim > 0 && !card.selected
        anchors.fill: frame
        radius: Theme.radius
        color: "transparent"
        border.width: Theme.surfaceStyle.cardRim
        border.color: Theme.surfaceStyle.rim
    }
    CardChosen { anchors.fill: parent; selected: card.selected; lensed: card.lensed }
    TapHandler {
        onTapped: {
            Ui.touchMode = true
            card.activated()
        }
    }
}
