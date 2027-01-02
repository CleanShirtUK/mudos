import QtQuick
import Mudos

// The top level as a cross bar: Power, Settings, Tools, Game, Available,
// Store, Friends across. Game lists installed games, most recent first, after
// a Library folder (one folder per source); Available has a folder per store
// or system to install from; Store shops every store; Friends lists them.
// A plays or opens, Y shows what else can be done with the selected entry.
FocusScope {
    id: home
    property var shell

    // Spaces (see HomePage) to columns.
    function showTab(i) {
        options.close()
        bar.closeAll()
        bar.choose([3, 3, 4, 5, 6, 1][i] ?? 3)
        if (i === 1 && gameEntries.length) bar.openFolder(gameEntries[0].folder)
        bar.forceActiveFocus()
    }
    Component.onCompleted: { bar.cat = 3; Ui.openBlade = Qt.binding(() => Qt.rect(504, 0, home.width - 504, home.height)) }

    // What Settings and Tools list: the same entries as everywhere else.
    Item {
        visible: false
        SystemTab { id: system; shell: home.shell }
        ToolsTab { id: tools; shell: home.shell }
    }
    Connections {
        target: bar
        function onCatChanged() {
            if (bar.cat === 1) system.refresh()
            if (bar.cat === 2) tools.refresh()
        }
    }

    Component { id: filterMaker; GameFilter {} }
    function folderOf(props, name, icon) {
        return { name: name, icon: icon, tall: true, make: () => filterMaker.createObject(home, props) }
    }

    GameFilter { id: installed; installedOnly: true; sort: "recent" }
    readonly property var gameEntries: {
        installed.revision
        const list = [{ title: qsTr("Installed"), subtitle: qsTr("Every game, by where it comes from"), icon: "library",
                        folder: { name: qsTr("Installed"), icon: "library", make: () => libraryFolders() } }]
        for (let i = 0; i < installed.count; i++) list.push({ game: installed.get(i) })
        return list
    }
    function libraryFolders() {
        return Sources.library().map(s => ({
            title: s.name === "All" ? qsTr("All games") : s.name, icon: "folder",
            folder: folderOf({ provider: s.id, platform: s.platform, installedOnly: true, sort: "title" },
                             s.name === "All" ? qsTr("All games") : s.name, "folder")
        }))
    }
    readonly property var storeEntries: {
        Backend.providers
        const refresh = [{
            title: qsTr("Refresh stores"),
            subtitle: qsTr("Search for newly purchased games"),
            icon: "restart",
            action: () => home.shell.refreshStores()
        }]
        return refresh.concat(Sources.available().map(s => {
            const signedOut = s.provider.needsAccount && !s.provider.account
            return signedOut
                ? { title: Sources.shelfName(s), subtitle: qsTr("Sign in to %1").arg(s.provider.name), icon: "key",
                    signIn: s.provider }
                : { title: Sources.shelfName(s), icon: "bag",
                    subtitle: s.platform ? s.provider.name + "\n" + qsTr("%1 games").arg(Format.number(s.platform.games)) : s.provider.name,
                    folder: folderOf({ provider: s.provider.id, platform: s.platform ? s.platform.id : "",
                                       notInstalledOnly: true, sort: "title" },
                                     Sources.shelfName(s), "bag") }
        }))
    }
    readonly property var shopEntries: [
        { title: qsTr("Shop every store"), subtitle: qsTr("Steam, Epic and GOG in one place"), icon: "cart",
          action: () => home.shell.push(Qt.resolvedUrl("../../StorePage.qml"), { shell: home.shell }) },
        { title: qsTr("Search every store"), subtitle: qsTr("One search, every store's price"), icon: "search",
          action: () => home.shell.push(Qt.resolvedUrl("../../StorePage.qml"), { shell: home.shell, startSearch: true }) },
    ]
    readonly property var friendEntries: {
        const social = home.shell ? home.shell.social : {}
        const state = f => f.state === "ingame" ? qsTr("Playing %1").arg(f.game || qsTr("a game"))
                         : f.state === "online" ? qsTr("Online") : f.state === "away" ? qsTr("Away")
                         : f.lastSeen ? qsTr("Last seen %1").arg(Format.ago(f.lastSeen)) : qsTr("Offline")
        const signIn = (social.networks || []).filter(n => n.state === "signedOut" || n.state === "setup").map(n => ({
            title: qsTr("Sign in to %1").arg(Format.providerName(n.id)), subtitle: qsTr("See your friends there"), icon: "key",
            action: () => home.shell.push(Qt.resolvedUrl(n.id === "discord" ? "../../DiscordSignInPage.qml" : "../../AccountsPage.qml"),
                                          { shell: home.shell, network: n }) }))
        const friends = (social.friends || []).map(f => ({
            title: f.name + (f.unread ? "  " + qsTr("%1 new").arg(Format.number(f.unread)) : ""), icon: "user",
            subtitle: state(f) + "\n" + Format.providerName(f.network),
            action: () => home.shell.push(Qt.resolvedUrl("../../FriendPage.qml"), { shell: home.shell, friend: f }) }))
        const all = { title: qsTr("All friends"), subtitle: qsTr("Every network, with who's online"), icon: "people",
                      action: () => home.shell.push(Qt.resolvedUrl("../../SocialPage.qml"), { shell: home.shell }) }
        return [all].concat(signIn).concat(friends)
    }
    function power(method) {
        shell.power(method)
    }

    Item {   // the game whose page is open, or rested on a while, behind it all
        id: scene
        readonly property var open: Ui.onBlade && home.pageOn && home.pageOn.game && home.pageOn.game.art ? home.pageOn.game : null
        readonly property var at: !Ui.onBlade && !home.away && bar.current && bar.current.game && bar.current.game.art ? bar.current.game : null
        readonly property string atId: at ? at.id : ""
        property var last: null
        property string rested: ""       // the one it was rested on for a second
        onOpenChanged: if (open) { last = open; rested = open.id }
        onAtIdChanged: { if (atId !== rested || !atId) rested = ""; load.restart(); rest.restart() }
        Timer { id: load; interval: 520; onTriggered: if (scene.at && !scene.open) scene.last = scene.at }     // once the one before has gone: ready in time
        Timer { id: rest; interval: 1000; onTriggered: if (scene.at) { scene.last = scene.at; scene.rested = scene.atId } }
        anchors.fill: parent
        opacity: open || rested !== "" && rested === atId ? 1 : 0
        visible: opacity > 0.01
        Behavior on opacity { NumberAnimation { duration: Motion.reduced ? 0 : Motion.ms(500) } }
        Rectangle { anchors.fill: parent; color: "#0f0f0f" }
        GameArt { anchors.fill: parent; kind: "hero"; title: ""; art: scene.last ? scene.last.art : ({}); provider: scene.last ? scene.last.provider : "" }
        Rectangle { anchors.fill: parent; color: Qt.rgba(0.03, 0.03, 0.04, 0.78) }
    }
    XmbBar {
        id: bar
        anchors.fill: parent
        focus: true
        runningId: home.shell ? home.shell.runningId : ""
        opened: Ui.onBlade
        openedName: !home.pageOn ? "" : home.pageOn.title || (home.pageOn.game ? home.pageOn.game.title : "") || ""
        opacity: home.away ? 0 : 1
        Behavior on opacity { XmbSlide { } }
        categories: [
            { name: qsTr("Power"), icon: "power", model: [
                home.shell && home.shell.canSuspend ? { title: qsTr("Sleep"), icon: "moon", action: () => home.power("system.sleep") } : null,
                { title: qsTr("Restart"), icon: "restart", action: () => home.power("system.restart") },
                { title: qsTr("Turn off"), icon: "power", action: () => home.power("system.powerOff") },
            ].filter(x => x) },
            { name: qsTr("Settings"), icon: "gear", badges: true, model: system.items.map(x => Object.assign({ title: x.text }, x)) },
            { name: qsTr("Tools"), icon: "tools", model: tools.items.map(x => Object.assign({ title: x.text }, x)) },
            { name: qsTr("Game"), icon: "gamepad", tall: true, model: home.gameEntries },
            { name: qsTr("Owned"), icon: "bag", model: home.storeEntries },
            { name: qsTr("Store"), icon: "cart", model: home.shopEntries },
            { name: qsTr("Friends"), icon: "people", model: home.friendEntries },
        ]
        onActivated: (e) => {
            if (e.game) {   // OBS-01: the page; Play is in its options (Y)
                home.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: home.shell, gameId: e.game.id })
            } else if (e.signIn) {
                home.shell.push(Qt.resolvedUrl("../../SignInPage.qml"), { shell: home.shell, provider: e.signIn })
            } else if (e.action) e.action()
        }
        onOptions: (e) => {
            if (!e.game) {
                options.open([{ text: e.folder ? qsTr("Open") : qsTr("Select"), action: () => bar.activated(e) }], bar)
                return
            }
            const g = e.game, running = home.shell.runningId === g.id
            options.open([
                g.installed ? { text: running ? qsTr("Resume") : qsTr("Play"), action: () => home.shell.launch(g.id) }
                            : { text: qsTr("Install"), action: () => home.shell.install(g.id) },
                running ? { text: qsTr("Quit game"), danger: true, action: () => home.shell.askQuitGame() } : null,
                { text: qsTr("Information"), action: () => home.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"),
                                                                     { shell: home.shell, gameId: g.id }) },
                { text: g.favourite ? qsTr("Remove from favourites") : qsTr("Add to favourites"),
                  action: () => home.shell.setFavourite(g) },
            ], bar)
        }
    }

    // ---- a page opened from it ----
    // It takes the place of a folder: the cross moves over for it and stays.
    Component.onDestruction: Ui.openBlade = Qt.rect(0, 0, 0, 0)
    readonly property bool away: Ui.pagesOpen > 0 && Ui.covered
    readonly property var pageOn: Ui.onBlade && home.shell ? home.shell.pageOnTop : null

    XmbClock {
        anchors { right: parent.right; top: parent.top; rightMargin: Theme.margin; topMargin: 48 }
        opacity: bar.depth < 0.5 && !home.away ? 1 : 0
        Behavior on opacity { XmbSlide { } }
    }
    XmbOptions { id: options }
}
