import QtQuick
import Mudos

// The unified Mudos game card used across Home, Library, Available, and Store.
// 2:3 portrait cover (240×360), optional top-left status badge ("New",
// "Installed", "Playing", etc.), optional subheading, and crisp FocusRing.
Item {
    id: card
    property var game: ({})
    property real progress: -2      // install progress (0..1), -1 busy, -2 none
    property bool selected: false
    // The focused card names its game (artwork often shows another title, or
    // none). Off where the screen already shows the name large.
    property bool caption: true
    property string badge: ""       // e.g. "New", "Installed", "Playing"
    property string badgeTone: "accent"  // "accent" | "good" | "warn"
    property string subheading: ""
    // Where the game comes from, bottom-left: the store, or the system for
    // an emulated game (a PS2 game from RomM reads "PS2"). Left out where the
    // page already says it (a row or filter of one store, or one system).
    property bool showSource: true
    // The warning (may have problems), bottom-right: off where the page says it.
    property bool showCompat: true
    property bool storeShown: false
    property bool systemShown: false
    // Dimmed, with an arrow, when it is not installed: for where installed
    // games are listed with it.
    property bool markMissing: true
    signal activated()

    // 2:3, the shape of SteamGridDB's portrait grids (600×900): covers fit uncropped.
    width: 240
    height: 360
    // The view draws the focus as a lens sliding between cards (CardLens).
    property bool lensed: false
    readonly property real chosenScale: 1.03
    CardMotion { id: moves; selected: card.selected; chosenScale: card.chosenScale }
    function reused() { moves.replay() }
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
            art: card.game.art
            title: card.game.title || ""
            provider: card.game.provider || ""
            footReserve: compatPill.visible || sourcePill.visible ? Theme.badgeHeight + 8 : 0   // the title clears the badges
        }
        Rectangle {   // unselected cards recede slightly so focus stands out
            anchors.fill: parent
            color: "#000000"
            opacity: card.selected ? 0 : (notInstalledDim.visible ? Theme.cardDim * 0.5 : Theme.cardDim)
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        }
        Rectangle {   // not installed: subtle dim, with a download badge
            id: notInstalledDim
            anchors.fill: parent
            visible: card.markMissing && card.game.installed === false && card.progress < -1
            color: Theme.dim
            Rectangle {
                anchors { right: parent.right; top: parent.top; margins: 8 }
                width: 40; height: 40; radius: Theme.corner(20)
                color: Theme.fade(Theme.background, 0.82)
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

    // Status badge pill (top-left): "Installed", "New", "Playing", "Unplugged",
    // or "Unsupported" (its anti-cheat refuses Linux: said before a download).
    readonly property bool unsupported: !!(card.game && card.game.unsupported)
    // Install pressed on the card itself (X): it says so at once.
    readonly property string busy: card.game && card.game.id ? Busy.text("install:" + card.game.id) : ""
    readonly property string effectiveBadge: card.busy !== "" ? card.busy : card.badge !== "" ? card.badge
        : (card.game && card.game.driveDisconnected ? qsTr("Drive unplugged")
           : card.unsupported ? qsTr("Unsupported") : "")
    readonly property string effectiveBadgeTone: card.busy !== "" ? "accent" : card.badge !== "" ? card.badgeTone
        : (card.game && card.game.driveDisconnected ? "warn" : card.unsupported ? "bad" : "accent")
    // Played through a subscription rather than owned (a Game Pass title
    // under its publisher, Battle.net, Ubisoft or the EA app).
    readonly property bool gamePass: !!(card.game && card.game.entitlement === "gamepass")
    Column {
        anchors { left: frame.left; top: frame.top; margins: 8 }
        spacing: 8
        Rectangle {
            visible: card.effectiveBadge !== ""
            width: badgeLabel.implicitWidth + 24
            height: Math.max(32, badgeLabel.implicitHeight + 4)
            radius: Theme.pill(32)
            color: card.effectiveBadgeTone === "good" ? Theme.good
                 : card.effectiveBadgeTone === "warn" ? Theme.warn
                 : card.effectiveBadgeTone === "bad" ? Theme.bad
                 : Theme.accent
            Text {
                id: badgeLabel
                anchors.centerIn: parent
                text: card.effectiveBadge
                color: Theme.on(parent.color)
                font.family: Theme.font
                font.pixelSize: Theme.textSmall - 2
                font.weight: Font.Bold
            }
        }
        Rectangle {
            visible: card.gamePass
            width: gamePassLabel.implicitWidth + 16
            height: Theme.badgeHeight
            radius: Theme.pill(Theme.badgeHeight)
            color: "#107c10"          // Xbox green: the subscription's own colour
            Text {
                id: gamePassLabel
                anchors.centerIn: parent
                text: qsTr("Game Pass")
                color: "white"
                font.family: Theme.font
                font.pixelSize: Theme.textBadge
                font.weight: Font.Bold
            }
        }
    }

    // Compact compatibility badge pill (bottom-right when caption isn't covering it)
    readonly property var compatInfo: (card.game && card.game.compat && card.game.compat.label) ? card.game.compat : null
    // Only a warning is worth a place on the cover: most games run well.
    readonly property string compatTone: !compatInfo ? "" : (compatInfo.plainTone || compatInfo.tone || "")
    // No room for both pills' words: the warning matters more than the store.
    readonly property bool pillsTight: compatPill.visible
        && sourceText.implicitWidth + 16 + compatWords.implicitWidth + 32 + 24 > frame.width
    Rectangle {
        id: compatPill
        visible: card.showCompat && (card.compatTone === "warn" || card.compatTone === "bad") && !(card.caption && card.selected) && card.progress < -1
        anchors { right: frame.right; bottom: frame.bottom; margins: 8 }
        width: compatRow.width + 16
        height: Theme.badgeHeight
        radius: Theme.pill(Theme.badgeHeight)
        color: Theme.fade(Theme.background, 0.84)
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.16)
        Row {
            id: compatRow
            anchors.centerIn: parent
            spacing: 8
            Rectangle {
                width: 8; height: 8; radius: 4
                anchors.verticalCenter: parent.verticalCenter
                color: card.compatTone === "bad" ? Theme.bad : Theme.warn
            }
            Text {
                id: compatWords
                anchors.verticalCenter: parent.verticalCenter
                // The plain answer (May have problems); the exact rating is in Launch options.
                text: card.compatInfo ? (card.compatInfo.plain || card.compatInfo.label) : ""
                width: Math.min(implicitWidth, frame.width - 52)   // never wider than the cover
                elide: Text.ElideRight
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.textBadge
                font.weight: Font.DemiBold
            }
        }
    }

    readonly property string sourceLabel: {
        const g = card.game || {}
        if (g.partnerLauncher) return Format.providerName(g.partnerLauncher)
        if (g.gamePass && !card.gamePass) return qsTr("Game Pass")   // else its own badge says so
        const stores = { steam: "Steam", epic: "Epic", gog: "GOG", itchio: "itch.io", amazon: "Amazon", android: "Android", xodus: "Xbox", kyty_ps5: "PS5",
                         flatpak: "Flathub", ports: "Port", steam_desktop: "Steam", local: qsTr("Added by you") }
        if (stores[g.provider]) return card.storeShown ? "" : stores[g.provider]
        if (["battlenet", "ubisoft", "ea"].includes(g.provider))
            return card.storeShown ? "" : Format.providerName(g.provider)
        if (card.systemShown) return ""
        const systems = { psx: "PS1", ps2: "PS2", ps3: "PS3", psp: "PSP", n64: "N64", nes: "NES",
                          snes: "SNES", gb: "Game Boy", gbc: "GBC", gba: "GBA", nds: "DS",
                          gamecube: "GameCube", wii: "Wii", switch: "Switch", dreamcast: "Dreamcast",
                          genesis: "Mega Drive", saturn: "Saturn", segacd: "Sega CD",
                          mastersystem: "Master System", gamegear: "Game Gear", pcengine: "PC Engine",
                          atari2600: "Atari 2600", arcade: "Arcade" }
        return systems[g.platform] || ""
    }
    Rectangle {
        id: sourcePill
        visible: card.showSource && card.sourceLabel !== "" && !card.pillsTight && !(card.caption && card.selected) && card.progress < -1
        anchors { left: frame.left; bottom: frame.bottom; margins: 8 }
        width: Math.min(sourceText.implicitWidth + 16, frame.width - (compatPill.visible ? compatPill.width + 24 : 16))
        height: Theme.badgeHeight
        radius: Theme.pill(Theme.badgeHeight)
        color: Theme.fade(Theme.background, 0.84)
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.16)
        Text {
            id: sourceText
            anchors { fill: parent; leftMargin: 8; rightMargin: 8 }
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
            text: card.sourceLabel
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.textBadge
            font.weight: Font.DemiBold
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
        }
    }

    Rectangle {   // the focused card's title, over the foot of its artwork
        id: captionBand
        anchors { left: frame.left; right: frame.right; bottom: frame.bottom
                  bottomMargin: card.progress > -2 ? 10 : 0 }   // above a download's progress strip
        bottomLeftRadius: frame.chamfer || card.progress > -2 ? 0 : Theme.radius
        bottomRightRadius: frame.chamfer || card.progress > -2 ? 0 : Theme.radius
        height: captionCol.implicitHeight + 48
        visible: opacity > 0
        opacity: card.caption && card.selected ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.fast } }
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.4; color: Theme.fade(Theme.scrim, 0.78) }
            GradientStop { position: 1.0; color: Theme.fade(Theme.scrim, 0.96) }
        }
        Column {
            id: captionCol
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 16 }
            spacing: 4
            // Laid out only while shown (fitting a wrapped title is the
            // costliest text on a card, and only the chosen card shows it).
            Text {
                width: parent.width
                text: captionBand.visible ? card.game.title || "" : ""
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
                horizontalAlignment: Text.AlignHCenter
            }
            Text {
                width: parent.width
                visible: card.subheading !== "" || !!(card.game && card.game.subheading)
                text: captionBand.visible ? card.subheading || (card.game && card.game.subheading) || "" : ""
                color: Qt.rgba(1, 1, 1, 0.78)
                font.family: Theme.font
                font.pixelSize: Theme.textSmall - 4
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Math.round(Theme.textSmall * 0.8)
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
            }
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
