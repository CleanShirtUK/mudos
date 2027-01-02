import QtQuick
import Mudos

// A game's page on the cross: what can be done with it, in the place of a
// folder's list, with anything to know first under Play. What the game is, is
// under Manage game. Its picture is behind it all (XmbHome). `owner` is the GameDetailPage, which
// knows the game and its actions.
FocusScope {
    id: page
    property var owner
    readonly property var game: owner.game || ({})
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
            width: parent.width
            height: parent.height
            focus: true
            settle: 600   // Install turns into Pause under the finger
            items: (page.owner.settled ? page.owner.actionItems : page.owner.actionItems.slice(0, 1))
                .map(i => Object.assign({}, i, { icon: i.icon || "more" }, i.key === "main" ? { notice: { text: page.owner.notice, tone: page.owner.noticeTone } } : {}))
        }
    }
}
