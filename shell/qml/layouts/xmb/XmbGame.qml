import QtQuick
import Mudos

// A game's page on the cross: what can be done with it, in the place of a
// folder's list, and beside that what there is to know, a fact a line. Its
// picture is behind it all (XmbHome). `owner` is the GameDetailPage, which
// knows the game and its actions.
FocusScope {
    id: page
    property var owner
    readonly property var game: owner.game || ({})
    readonly property var won: owner.achievements
    FocusScope {
        id: body
        readonly property bool crossesLists: true
        property bool flowing: false
        focus: true
        x: 25; y: 120
        width: page.width - 25 - Theme.margin
        height: page.height - 220
        MenuList {
            id: actions
            width: 700
            height: parent.height
            focus: true
            settle: 600   // Install turns into Pause under the finger
            items: (page.owner.settled ? page.owner.actionItems : page.owner.actionItems.slice(0, 1))
                .map(i => Object.assign({}, i, { icon: i.icon || "more" }))
                .concat(page.owner.settled && page.won && page.won.total > 0 ? [{ key: "achievements", icon: "trophy", text: qsTr("Achievements"),
                    subtitle: qsTr("%1 of %2").arg(Format.number(page.won.unlocked)).arg(Format.number(page.won.total)), action: () => page.owner.openAchievements() }] : [])
        }
    }
    Column {
        x: 796; y: 505 - 18
        width: page.width - x - Theme.margin
        spacing: 24
        Facts { width: parent.width; room: 400; items: Format.gameFacts(page.game, true) }
        Text {
            visible: text !== ""
            width: parent.width
            text: page.owner.notice
            textFormat: Text.PlainText
            color: page.game.unsupported ? Theme.bad : Theme.warn
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            elide: Text.ElideRight
        }
        Text {
            visible: text !== ""
            width: parent.width
            text: page.owner.fullText
            textFormat: Text.PlainText
            color: Theme.text
            opacity: 0.8
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
            lineHeight: 31
            lineHeightMode: Text.FixedHeight
            wrapMode: Text.WordWrap
            maximumLineCount: 7
            elide: Text.ElideRight
        }
    }
}
