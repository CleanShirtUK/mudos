import QtQuick
import Mudos

// The top level as teletext pages. P100 is the index; every list leads to
// more pages by number, and a game has a page of its own. Up and down choose
// a line, A (green) goes to it, B (red) back, the bumpers turn a long page's
// sub-pages. Asking for a page rolls the header's counter while it is found.
FocusScope {
    id: home
    property var shell

    // ---- pages ------------------------------------------------------------
    // A page: { num, kind, title, args }. history holds where B goes back to.
    property var current: ({ num: 100, kind: "index" })
    property var history: []
    property int sel: 0
    property int sub: 0
    readonly property int perPage: 15

    function go(p) {
        history = history.concat([{ page: current, sel: sel, sub: sub }])
        arrive(p, 0, 0)
    }
    function back() {
        // With nothing to go back to, B still leaves a page for the index
        // (found by the UI fuzzer: a game page with an empty history left the
        // controller with no way out, its D-pad doing nothing).
        if (!history.length) { if (current.kind !== "index") arrive({ num: 100, kind: "index" }, 0, 0); return }
        const h = history[history.length - 1]
        history = history.slice(0, -1)
        arrive(h.page, h.sel, h.sub)
    }
    function arrive(p, s, su) {
        if (current.made && current.made.destroy && current !== p) {
            // a list's filter is made for its page; drop it when the page goes
            // (unless it is the page we come back to)
            if (!history.some(h => h.page === current)) Qt.callLater(current.made.destroy)
        }
        target = p.num
        searching.restart()
        current = p; sel = s; sub = su
    }
    function showTab(i) {
        history = []
        const pages = [{ num: 101, kind: "recent" }, { num: 200, kind: "sources" }, { num: 300, kind: "stores" },
                       { num: 400, kind: "shop" }, { num: 500, kind: "friends" },
                       { num: 700, kind: "system" }]   // 5 System; Tools (600) is on the index
        current = { num: 100, kind: "index" }
        if (i > 0 && pages[i]) go(pages[i]); else arrive(current, 0, 0)
    }

    Component { id: filterMaker; GameFilter {} }
    function gamesPage(num, title, props) {
        return { num: num, kind: "games", title: title, made: filterMaker.createObject(home, props) }
    }

    GameFilter { id: recent; installedOnly: true; sort: "recent" }
    Item { visible: false; SystemTab { id: system; shell: home.shell } ToolsTab { id: tools; shell: home.shell } }

    // The lines of the current page: [{ text, num?, fg?, open: page | action }]
    readonly property string friendsDetail: {
        const s = home.shell ? home.shell.social : null
        return !s ? "" : s.unread ? s.unread + " NEW" : home.shell.friendsOnline ? home.shell.friendsOnline + " ON" : ""
    }
    readonly property var lines: {
        const p = current
        Backend.games.revision
        if (p.kind === "index") return [
            { text: "Recently played", num: 101, open: { num: 101, kind: "recent" } },
            { text: "Library", num: 200, open: { num: 200, kind: "sources" } },
            { text: "Available to install", num: 300, open: { num: 300, kind: "stores" } },
            { text: "Store", num: 400, open: { num: 400, kind: "shop" } },
            { text: "Friends", num: 500, detail: home.friendsDetail, open: { num: 500, kind: "friends" } },
            { text: "Tools", num: 600, open: { num: 600, kind: "tools" } },
            { text: "System", num: 700, open: { num: 700, kind: "system" } },
            { text: "Power", num: 800, open: { num: 800, kind: "power" } },
        ]
        if (p.kind === "recent") { recent.revision; return listGames(recent, 110) }
        if (p.kind === "games") { p.made.revision; return listGames(p.made, p.num + 1) }
        if (p.kind === "sources")
            return Sources.library().map((s, i) => ({
                text: s.name === "All" ? "All games" : s.name, num: 201 + i,
                open: () => gamesPage(201 + i, s.name === "All" ? "All games" : s.name,
                                      { provider: s.id, platform: s.platform, installedOnly: true, sort: "title" }) }))
        if (p.kind === "shop") return [
            { text: "Shop every store", num: 401, detail: "BUY",
              open: () => { home.shell.push(Qt.resolvedUrl("../../StorePage.qml"), { shell: home.shell }); return null } },
            { text: "Search every store", num: 402,
              open: () => { home.shell.push(Qt.resolvedUrl("../../StorePage.qml"), { shell: home.shell, startSearch: true }); return null } },
        ]
        if (p.kind === "friends") {
            const social = home.shell ? home.shell.social : {}
            const friends = (social.friends || []).map((f, i) => ({
                text: f.name, num: 501 + i, fg: f.state === "ingame" ? "#00ff00" : f.state === "offline" ? "" : "#ffff00",
                detail: f.unread ? f.unread + " NEW" : f.state === "ingame" ? "PLAYING" : f.state === "offline" ? "" : f.state.toUpperCase(),
                open: () => { home.shell.push(Qt.resolvedUrl("../../FriendPage.qml"), { shell: home.shell, friend: f }); return null } }))
            const signIn = (social.networks || []).filter(n => n.state === "signedOut" || n.state === "setup").map(n => ({
                text: "Sign in to " + Format.providerName(n.id), fg: "#ff0000", detail: "SIGN IN",
                open: () => { home.shell.push(Qt.resolvedUrl(n.id === "discord" ? "../../DiscordSignInPage.qml" : "../../AccountsPage.qml"),
                                              { shell: home.shell, network: n }); return null } }))
            return signIn.concat(friends)
        }
        if (p.kind === "stores")
            return [{
                text: "Refresh stores", num: 300, fg: "#00ffff", detail: "SYNC",
                open: () => { Backend.call("library.refresh", {}); home.shell.toast("Refreshing your game stores…", "info"); return null }
            }].concat(Sources.available().map((s, i) => {
                const signedOut = s.provider.needsAccount && !s.provider.account
                return { text: Sources.shelfName(s), num: 301 + i, fg: signedOut ? "#ff0000" : "",
                         detail: signedOut ? "SIGN IN" : "",
                         open: signedOut ? (() => { home.shell.push(Qt.resolvedUrl("../../SignInPage.qml"), { shell: home.shell, provider: s.provider }); return null })
                                         : () => gamesPage(301 + i, Sources.shelfName(s),
                                               { provider: s.provider.id, platform: s.platform ? s.platform.id : "",
                                                 notInstalledOnly: true, sort: "title" }) }
            }))
        if (p.kind === "tools") return tools.items.map((x, i) => ({ text: x.text, num: 601 + i, detail: x.detail || "", open: () => { x.action(); return null } }))
        if (p.kind === "system") return system.items.map((x, i) => ({ text: x.text, num: 701 + i, detail: x.detail || "", open: () => { x.action(); return null } }))
        if (p.kind === "power") return [
            home.shell && home.shell.canSuspend ? { text: "Sleep", num: 801, open: () => { home.power("system.sleep"); return null } } : null,
            { text: "Restart", num: 802, open: () => { home.power("system.restart"); return null } },
            { text: "Turn off", num: 803, open: () => { home.power("system.powerOff"); return null } },
        ].filter(x => x)
        return []
    }
    function listGames(filter, first) {
        const out = []
        for (let i = 0; i < filter.count; i++) {
            const g = filter.get(i)
            out.push({ text: g.title, num: first + i, game: g, open: { num: first + i, kind: "game", game: g } })
        }
        return out
    }
    function power(method) { Backend.call(method, {}, (r, error) => { if (error) shell.toast(error, "bad") }) }
    function openLine(l) {
        if (!l) return
        const t = typeof l.open === "function" ? l.open() : l.open
        if (t) go(t)
    }
    readonly property int pages: Math.max(1, Math.ceil(lines.length / perPage))
    readonly property var shown: lines.slice(sub * perPage, sub * perPage + perPage)
    readonly property var game: current.kind === "game" ? current.game : null
    readonly property bool running: !!game && shell && shell.runningId === game.id

    Keys.onPressed: (event) => {
        // A key during the page-number roll finishes it and counts: thrown
        // away, a Down pressed just after arriving did nothing.
        if (searching.running) { searching.stop(); home.rolling = home.target }
        const k = event.key
        if (game) {
            // OBS-01: A opens the page; Y is the shortcut (Play or Install).
            if (Buttons.is(event, Buttons.a)) shell.push(Qt.resolvedUrl("../../GameDetailPage.qml"), { shell: shell, gameId: game.id })
            else if (k === Buttons.y) { game.installed ? shell.launch(game.id) : shell.install(game.id) }
            else if (k === Buttons.x) {
                if (running) shell.quitGame()
                else Backend.call("library.setFavourite", { gameId: game.id, favourite: !game.favourite })
            } else if (Buttons.is(event, Buttons.b)) back()
            else return
            event.accepted = true
            return
        }
        const i = sub * perPage + sel
        if (k === Qt.Key_Down) { if (i + 1 < lines.length) { if (sel + 1 >= perPage) { sub++; sel = 0 } else sel++ } }
        else if (k === Qt.Key_Up) { if (i > 0) { if (sel === 0) { sub--; sel = perPage - 1 } else sel-- } }
        else if (k === Buttons.rb || k === Qt.Key_Right) { if (sub + 1 < pages) { sub++; sel = 0 } }
        else if (k === Buttons.lb || k === Qt.Key_Left) { if (sub > 0) { sub--; sel = 0 } }
        else if (Buttons.is(event, Buttons.a)) openLine(lines[i])
        else if (Buttons.is(event, Buttons.b)) back()
        else if (k === Buttons.y) { if (sub + 1 < pages) { sub++; sel = 0 } }
        else if (k === Buttons.x) showTab(0)
        else if (k === Buttons.start) showTab(5)
        else return
        event.accepted = true
    }

    // ---- the header's search ------------------------------------------------
    property int target: 100
    readonly property bool busy: searching.running   // the UI probe reads this
    property int rolling: 100
    Timer {
        id: searching
        interval: 45; repeat: true
        property int ticks: 0
        onRunningChanged: if (running) ticks = 0
        onTriggered: {
            home.rolling = 100 + Math.floor(Math.random() * 800)
            if (++ticks > 9) { stop(); home.rolling = home.target }
        }
    }
    property date now: new Date()
    Timer { interval: 1000; running: !Gamescope.gameInFront; repeat: true; onTriggered: home.now = new Date() }

    // ---- the screen ------------------------------------------------------------
    TeletextScreen {
        // Header: the page asked for, the service, the page being passed, the time.
        TT { col: 1; row: 0; text: "P" + home.target }
        TT { col: 7; row: 0; text: "MUDOS"; fg: "#ffff00" }
        TT { col: 14; row: 0; text: String(searching.running ? home.rolling : home.target); fg: searching.running ? "#00ff00" : "white" }
        TT { col: 19; row: 0; text: Qt.formatDate(home.now, "ddd dd MMM") }
        TTNetwork {}
        TT { col: 38; row: 0; text: Qt.formatTime(home.now, "hh:mm") + "/" + Qt.formatTime(home.now, "ss"); fg: "#ffff00" }

        Item {   // the page itself, once found
            anchors.fill: parent
            visible: !searching.running || home.history.length === 0 && home.current.kind === "index" && searching.ticks > 6

            // Banner: blue band y=20..100 (height 80). Center MUDOS (165px) + gap (36px) + controller (80px)
            // horizontally inside 480px (x=100, x=301) and vertically (y=37, giving 17px breathing room above & 16px below).
            Rectangle { y: 20; width: 480; height: 80; color: home.current.kind === "index" ? "#0000ff" : home.game ? "#000000" : "#0000ff" }
            TTMosaic {
                visible: home.current.kind === "index"
                x: 100; y: 37; fg: "#ffff00"
                picture: [
                    "#...#..#...#..####....###....####",
                    "##.##..#...#..#...#..#...#..#....",
                    "#.#.#..#...#..#...#..#...#..#....",
                    "#...#..#...#..#...#..#...#...###.",
                    "#...#..#...#..#...#..#...#......#",
                    "#...#..#...#..#...#..#...#......#",
                    "#...#...###...####....###...####.",
                ]
            }
            TTMosaic {
                visible: home.current.kind === "index"
                x: 301; y: 37; fg: "#00ffff"; separated: true
                picture: [
                    "..####....####..",
                    ".##############.",
                    "##.###########.#",
                    "#...########.#.#",
                    "##.##########.##",
                    "######....######",
                    ".####......####.",
                ]
            }
            TT {
                visible: home.current.kind !== "index" && !home.game
                col: 2; row: 2; big: true; fg: "#ffff00"
                text: ({ recent: "RECENTLY PLAYED", sources: "LIBRARY", stores: "AVAILABLE", shop: "STORE", friends: "FRIENDS", tools: "TOOLS",
                         system: "SYSTEM", power: "POWER" })[home.current.kind] || (home.current.title || "").toUpperCase().slice(0, 40)
            }
            TT {
                visible: home.pages > 1 && !home.game
                col: 41; row: 3; text: (home.sub + 1) + "/" + home.pages; fg: "white"
            }

            // A list page
            Repeater {
                model: home.game ? [] : home.shown
                Item {
                    required property var modelData
                    required property int index
                    readonly property bool chosen: index === home.sel
                    readonly property string colour: modelData.fg || ["#ffffff", "#00ffff"][index % 2]
                    TT {
                        col: 1; row: 6 + index; span: 46
                        bg: parent.chosen ? "#0000ff" : "transparent"
                        fg: parent.chosen ? "#ffff00" : parent.colour
                        text: {
                            const name = parent.modelData.text.slice(0, 34)
                            const right = parent.modelData.detail ? String(parent.modelData.detail).slice(0, 10)
                                        : parent.modelData.num ? String(parent.modelData.num) : ""
                            return (parent.chosen ? ">" : " ") + name + " " + ".".repeat(Math.max(1, 43 - name.length - right.length)) + " " + right
                        }
                    }
                }
            }
            TT {
                visible: !home.game && home.lines.length === 0
                col: 2; row: 8; fg: "#ffffff"
                text: home.current.kind === "recent" ? "No games installed yet: see page 300." : "Nothing on this page yet."
            }

            // A game's page
            TT { visible: !!home.game; col: 1; row: 2; big: true; fg: "#00ff00"; text: home.game ? home.game.title.toUpperCase().slice(0, 28) : "" }
            TT { visible: !!home.game; col: 1; row: 5; fg: "#ffffff"; text: home.game ? Format.sourceName(home.game).slice(0, 28) : "" }
            TT {
                visible: !!home.game; col: 1; row: 7; fg: "#00ffff"
                text: !home.game ? "" : Busy.text("install:" + home.game.id) ? Busy.text("install:" + home.game.id).slice(0, 28) : home.running ? "PAUSED" : home.game.lastPlayed ? ("Played " + Format.ago(home.game.lastPlayed)).slice(0, 28)
                    : home.game.installed ? "Not played yet" : "Not installed"
            }
            TT { visible: !!home.game && home.game.playtime >= 60; col: 1; row: 8; fg: "#00ffff"
                 text: home.game && home.game.playtime >= 60 ? ("Time played " + Format.duration(home.game.playtime)).slice(0, 28) : "" }
            TT { visible: !!home.game && !!home.game.favourite; col: 1; row: 10; fg: "#ff00ff"; text: "* A FAVOURITE *"; flash: true }
            TTArt { visible: !!home.game; game: home.game; col: 30; row: 3; cols: 16; rows: 18 }

            // Fastext: coloured choices, the colours of the controller's buttons
            Repeater {
                model: home.game
                    ? [{ t: "Back", c: "#ff0000" }, { t: qsTr("Details"), c: "#00ff00" },
                       { t: home.running ? qsTr("Resume") : home.game.installed ? qsTr("Play") : qsTr("Install"), c: "#ffff00" }, { t: home.running ? "Quit game" : home.game.favourite ? "Unfavourite" : "Favourite", c: "#00ffff" }]
                    : [{ t: "Back", c: "#ff0000" }, { t: "Go", c: "#00ff00" }, { t: home.pages > 1 ? "More (RB)" : "", c: "#ffff00" }, { t: "Index", c: "#00ffff" }]
                TT { required property var modelData; required property int index
                     col: 1 + index * 12; row: 24; text: modelData.t; fg: modelData.c }
            }
        }
    }
}
