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
        bar.choose([3, 3, 4, 5, 6, 2, 1][i] ?? 3)
        if (i === 1 && gameEntries.length) bar.openFolder(gameEntries[0].folder)
        bar.forceActiveFocus()
    }
    Component.onCompleted: { bar.cat = 3 }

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
        return { name: name, icon: icon, make: () => filterMaker.createObject(home, props) }
    }

    GameFilter { id: installed; installedOnly: true; sort: "recent" }
    readonly property var gameEntries: {
        installed.revision
        const list = [{ title: "Library", subtitle: "Every game, by where it comes from", icon: "library",
                        folder: { name: "Library", icon: "library", make: () => libraryFolders() } }]
        for (let i = 0; i < installed.count; i++) list.push({ game: installed.get(i) })
        return list
    }
    function libraryFolders() {
        return Sources.library().map(s => ({
            title: s.name === "All" ? "All games" : s.name, icon: "folder",
            folder: folderOf({ provider: s.id, platform: s.platform, installedOnly: true, sort: "title" },
                             s.name === "All" ? "All games" : s.name, "folder")
        }))
    }
    readonly property var storeEntries: {
        Backend.providers
        const refresh = [{
            title: "Refresh stores",
            subtitle: "Search for newly purchased games",
            icon: "restart",
            action: () => { Backend.call("library.refresh", {}); home.shell.toast("Refreshing your game stores…", "info") }
        }]
        return refresh.concat(Sources.available().map(s => {
            const signedOut = s.provider.needsAccount && !s.provider.account
            return signedOut
                ? { title: Sources.shelfName(s), subtitle: "Sign in to " + s.provider.name, icon: "key",
                    signIn: s.provider }
                : { title: Sources.shelfName(s), icon: "bag",
                    subtitle: s.platform ? s.provider.name + " · " + s.platform.games + " games" : s.provider.name,
                    folder: folderOf({ provider: s.provider.id, platform: s.platform ? s.platform.id : "",
                                       notInstalledOnly: true, sort: "title" },
                                     Sources.shelfName(s), "bag") }
        }))
    }
    readonly property var shopEntries: [
        { title: "Shop every store", subtitle: "Steam, Epic and GOG in one place", icon: "cart",
          action: () => home.shell.push(Qt.resolvedUrl("../../StorePage.qml"), { shell: home.shell }) },
        { title: "Search every store", subtitle: "One search, every store's price", icon: "search",
          action: () => home.shell.push(Qt.resolvedUrl("../../StorePage.qml"), { shell: home.shell, startSearch: true }) },
    ]
    readonly property var friendEntries: {
        const social = home.shell ? home.shell.social : {}
        const state = f => f.state === "ingame" ? "Playing " + (f.game || "a game")
                         : f.state === "online" ? "Online" : f.state === "away" ? "Away"
                         : f.lastSeen ? "Last seen " + Format.ago(f.lastSeen) : "Offline"
        const signIn = (social.networks || []).filter(n => n.state === "signedOut" || n.state === "setup").map(n => ({
            title: "Sign in to " + Format.providerName(n.id), subtitle: "See your friends there", icon: "key",
            action: () => home.shell.push(Qt.resolvedUrl(n.id === "discord" ? "../../DiscordSignInPage.qml" : "../../AccountsPage.qml"),
                                          { shell: home.shell, network: n }) }))
        const friends = (social.friends || []).map(f => ({
            title: f.name + (f.unread ? "  (" + f.unread + " new)" : ""), icon: "user",
            subtitle: state(f) + " · " + Format.providerName(f.network),
            action: () => home.shell.push(Qt.resolvedUrl("../../FriendPage.qml"), { shell: home.shell, friend: f }) }))
        const all = { title: "All friends", subtitle: "Every network, with who's online", icon: "people",
                      action: () => home.shell.push(Qt.resolvedUrl("../../SocialPage.qml"), { shell: home.shell }) }
        return [all].concat(signIn).concat(friends)
    }
    function power(method) {
        Backend.call(method, {}, (r, error) => { if (error) shell.toast(error, "bad") })
    }

    XmbBar {
        id: bar
        anchors.fill: parent
        focus: true
        runningId: home.shell ? home.shell.runningId : ""
        categories: [
            { name: "Power", icon: "power", model: [
                home.shell && home.shell.canSuspend ? { title: "Sleep", icon: "moon", action: () => home.power("system.sleep") } : null,
                { title: "Restart", icon: "restart", action: () => home.power("system.restart") },
                { title: "Turn off", icon: "power", action: () => home.power("system.powerOff") },
            ].filter(x => x) },
            { name: "Settings", icon: "gear", model: system.items.map(x => Object.assign({ title: x.text }, x)) },
            { name: "Tools", icon: "tools", model: tools.items.map(x => Object.assign({ title: x.text }, x)) },
            { name: "Game", icon: "gamepad", model: home.gameEntries },
            { name: "Available", icon: "bag", model: home.storeEntries },
            { name: "Store", icon: "cart", model: home.shopEntries },
            { name: "Friends", icon: "people", model: home.friendEntries },
        ]
        onActivated: (e) => {
            if (e.game) {
                if (e.game.installed) home.shell.launch(e.game.id)
                else home.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: home.shell, gameId: e.game.id })
            } else if (e.signIn) {
                home.shell.push(Qt.resolvedUrl("../../SignInPage.qml"), { shell: home.shell, provider: e.signIn })
            } else if (e.action) e.action()
        }
        onOptions: (e) => {
            if (!e.game) {
                options.open([{ text: e.folder ? "Open" : "Select", action: () => bar.activated(e) }], bar)
                return
            }
            const g = e.game, running = home.shell.runningId === g.id
            options.open([
                g.installed ? { text: running ? "Resume" : "Play", action: () => home.shell.launch(g.id) }
                            : { text: "Install", action: () => home.shell.install(g.id) },
                running ? { text: "Quit game", danger: true, action: () => home.shell.quitGame() } : null,
                { text: "Information", action: () => home.shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"),
                                                                     { shell: home.shell, gameId: g.id }) },
                { text: g.favourite ? "Remove from favourites" : "Add to favourites",
                  action: () => Backend.call("library.setFavourite", { gameId: g.id, favourite: !g.favourite }) },
            ], bar)
        }
    }

    XmbClock { anchors { right: parent.right; top: parent.top; rightMargin: Theme.margin; topMargin: 64 } }
    HintBar {
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.margin; bottomMargin: 56 }
        visible: !options.shown
        hints: [{ button: "y", text: "Options" }].concat(bar.level ? [{ button: "b", text: "Back" }] : [])
    }
    XmbOptions { id: options }
}
