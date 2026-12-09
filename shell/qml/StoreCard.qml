import QtQuick
import Mudos

// A game in the store: its cover, the lowest price any store asks, a tag for
// a discount or a free game, and a dot for every store that sells it.
Item {
    id: card
    property var game: ({})
    property bool selected: false
    readonly property var offers: game.offers || []
    readonly property var best: offers.find(o => o.store === game.best) || offers[0] || {}
    readonly property bool owned: (game.owned || []).length > 0
    readonly property var port: game.port || null

    width: 220
    height: 330
    scale: selected ? 1.06 : 1.0
    z: selected ? 2 : 1
    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }

    Rounded {
        id: frame
        anchors.fill: parent
        Rectangle {   // until the art arrives: the first store's colour and the title
            anchors.fill: parent
            color: Qt.darker(Theme.providerColor(card.best.store || "other"), 1.6)
            Text {
                anchors { fill: parent; margins: 18 }
                visible: art.status !== Image.Ready
                text: card.game.title || ""
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBody
                font.weight: Font.DemiBold
                wrapMode: Text.WordWrap
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: Text.AlignHCenter
            }
        }
        Image {
            id: art
            // A portrait cover; the wide capsule (cropped) when a game has none.
            property bool wide: false
            anchors.fill: parent
            source: wide ? (card.game.art || {}).wide || "" : (card.game.art || {}).cover || (card.game.art || {}).wide || ""
            onStatusChanged: if (status === Image.Error && !wide) wide = true
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
            cache: true
            sourceSize.height: 330
        }
        Rectangle {   // the price band
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
            height: 58
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.5; color: Theme.fade(Theme.scrim, 0.85) }
                GradientStop { position: 1; color: Theme.fade(Theme.scrim, 0.95) }
            }
            Row {   // a dot per store
                anchors { left: parent.left; leftMargin: 14; verticalCenter: parent.verticalCenter; verticalCenterOffset: 6 }
                spacing: 6
                Repeater {
                    model: card.offers
                    Rectangle {
                        required property var modelData
                        width: 12; height: 12; radius: 6
                        color: Theme.providerColor(modelData.store)
                        border.color: Qt.rgba(1, 1, 1, 0.7)
                        border.width: 1
                    }
                }
            }
            Text {
                anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter; verticalCenterOffset: 6 }
                text: card.port ? (card.port.installed ? "Installed" : card.port.rom === "missing" ? "Needs your copy"
                                   : card.port.rom === "unowned" ? "Needs the PC game"
                                   : card.port.rom === "owned" ? "You own the game"
                                   : card.port.rom === "romm" ? "Game in RomM" : "Ready")
                    : card.owned ? "Owned" : card.best.price || ""
                color: card.port ? (card.port.installed || (card.port.rom !== "missing" && card.port.rom !== "unowned") ? Theme.good : Theme.warn)
                    : card.owned ? Theme.good : card.best.free ? Theme.good : "white"
                font.family: Theme.font
                font.pixelSize: Theme.textSmall
                font.weight: Font.Bold
            }
        }
    }
    Rectangle {   // a port: the console its game comes from
        visible: !!card.port
        anchors { left: frame.left; top: frame.top; margins: 12 }
        width: system.implicitWidth + 20
        height: 34
        radius: Theme.pill(34)
        color: Theme.fade(Theme.scrim, 0.85)
        Text {
            id: system
            anchors.centerIn: parent
            text: card.port ? (card.port.consoles || []).join(" · ") : ""
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.Bold
        }
    }
    Rectangle {   // the biggest discount, or a game free to keep
        visible: !card.owned && !card.port && (card.game.discount > 0 || !!card.game.freeFrom)
        anchors { left: frame.left; top: frame.top; margins: 12 }
        width: tag.implicitWidth + 20
        height: 34
        radius: Theme.pill(34)
        color: card.game.freeFrom ? Theme.accent : Theme.good
        Text {
            id: tag
            anchors.centerIn: parent
            text: card.game.freeFrom ? "Free " + Qt.formatDate(new Date(card.game.freeFrom), "d MMM")
                : card.best.free && card.best.freeToKeep
                    ? "Free until " + Qt.formatDate(new Date(card.best.until), "d MMM") : "−" + card.game.discount + "%"
            color: "white"
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            font.weight: Font.Bold
        }
    }
    FocusRing {
        anchors.fill: parent
        visible: card.selected
    }
}
