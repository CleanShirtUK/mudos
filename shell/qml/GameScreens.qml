import QtQuick
import Mudos

// A game's own screens, hard-edged, from More... on its page (`owner`, the
// GameDetailPage): its categories on the left, as Settings has.
FocusScope {
    id: page
    readonly property bool wholeScreen: true
    readonly property string zone: "installed"
    property var shell
    property var owner
    property string at: "manage"
    readonly property var game: owner && owner.game || ({})
    focus: true
    Component.onCompleted: {
        view.at = at
        view.forceActiveFocus()
        // In tiers, More... is the list of them; one asked for by name is that one.
        if (Nav.tiers && at === "manage") view.toList()
    }
    Keys.onPressed: (event) => {
        if (Buttons.is(event, Buttons.b)) { shell.pop(); event.accepted = true }
        else if (event.key === Qt.Key_Up && !event.isAutoRepeat) { bar.enter(); event.accepted = true }
    }
    Backdrop { anchors.fill: parent }
    PagesView {
        id: view
        anchors.fill: parent
        focus: true
        shell: page.shell
        title: page.game.title || ""
        backLeaves: Nav.tiers && page.at !== "manage"
        readonly property string name: page.game.title || ""
        readonly property var mine: ({ owner: page.owner, gameTitle: name })
        readonly property var extra: ({ manage: mine, performance: mine, controls: mine, mods: { gameTitle: name },
                                        launch: { gameTitle: name, provider: page.game.provider || "", platform: page.game.platform || "" } })
        pages: Panes.game({ mods: !!page.game.supportsMods && !page.game.unsupported,
                            achievements: !!(page.owner && page.owner.achievements && page.owner.achievements.supported) }).map(p => Object.assign({}, p, { props: Object.assign({}, p.props, extra[p.key]) }))
        props: ({ gameId: page.owner && page.owner.gameId || "" })
    }
    TopBar {
        id: bar
        width: parent.width
        area: "installed"
        onLeaving: view.forceActiveFocus()
        onOpened: where => page.shell.openArea(where)
        onPower: page.shell.openPowerMenu()
        onDownloads: page.shell.openDownloads()
    }
}
