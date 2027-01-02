import QtQuick
import Mudos

// Search, an area of the hard-edged bar: the player's own games and every
// store at once. What is theirs narrows with every letter; the stores are
// asked once the typing pauses, and what they sell follows. A game the player
// has is shown once, as theirs. (Y in Installed, Owned and the Store searches
// only there.)
FocusScope {
    id: view
    property var shell
    property string typed: ""
    readonly property string query: typed.trim()
    property string at: "all"
    readonly property bool typing: keyboard.visible
    readonly property var categories: [{ key: "all", text: qsTr("All") }, { key: "installed", text: qsTr("Installed") },
                                       { key: "owned", text: qsTr("Owned") }, { key: "store", text: qsTr("Store") },
                                       { key: "web", text: qsTr("Web") }]

    // A new search, each time the area is opened.
    function arrive() { typed = ""; at = "all" }
    function openKeyboard() {
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }

    // ---- the player's own ------------------------------------------------------
    // Titles that start as asked come first, then those with a word that does
    // ("red": Red Dead, Pokémon Red, then Altered Beast).
    function ranked(list, titleOf) {
        const q = " " + query.toLowerCase(), tiers = [[], [], []]
        for (const x of list) {
            const title = " " + (titleOf(x) || "").toLowerCase().replace(/[^0-9a-z\u00c0-\uffff']+/g, " ").trim()
            tiers[title.startsWith(q) ? 0 : title.includes(q) ? 1 : 2].push(x)
        }
        return tiers[0].concat(tiers[1], tiers[2])
    }
    // (A letter or two can match thousands: those stay by title.)
    function rankedIds(ids) { return ids.length > 400 ? ids : ranked(ids, id => Backend.games.get(id).title) }
    component Own: GameFilter {
        provider: view.query ? "" : "-"      // nothing asked: none, at no cost
        search: view.query
        sort: "title"
        readonly property var keys: { revision; return view.query ? view.rankedIds(ids()).map(id => "g:" + id) : [] }
    }
    Own { id: installed; installedOnly: true }
    Own { id: owned; notInstalledOnly: true }

    // ---- the stores ------------------------------------------------------------
    property var offers: []
    property string asked: ""          // what `offers` are for, or will be
    property bool loading: false
    property bool failed: false
    readonly property bool web: at === "web"      // a page of its own, with what was asked here
    readonly property bool storesIn: at === "all" || at === "store"
    onQueryChanged: {
        if (query === asked) return
        asked = ""
        offers = []
        failed = false
        loading = query !== ""
        pause.restart()
    }
    Timer { id: pause; interval: 600; onTriggered: if (view.query.length > 1) view.askStores() }
    function askStores() {
        pause.stop()
        if (!query || asked === query) return
        const q = query
        asked = q
        loading = true
        failed = false
        Backend.call("store.search", { query: q }, (r, err) => {
            if (view.asked !== q) return       // typed on since
            view.loading = false
            view.failed = !!err
            view.offers = view.ranked(!err && r && r.items || [], o => o.title)
        })
    }

    // ---- what is shown: "g:<game id>" and "s:<place in offers>" ------------------
    function plain(title) { return (title || "").toLowerCase().replace(/[™®©]/g, "").replace(/[\s\-–—:;'’".,!?&_()]+/g, "") }
    readonly property var keys: {
        const sold = []
        if (storesIn) {
            // Under All, what is already there as the player's own is not sold again.
            const mine = at === "all" && offers.length ? new Set(installed.keys.concat(owned.keys).map(k => plain(Backend.games.get(k.slice(2)).title))) : new Set()
            offers.forEach((o, i) => { if (o.port || !mine.has(plain(o.title))) sold.push("s:" + i) })
        }
        return (at === "all" || at === "installed" ? installed.keys : []).concat(at === "all" || at === "owned" ? owned.keys : [], sold)
    }
    property string shownFor: ""
    onKeysChanged: Qt.callLater(show)
    // More of the same search goes on at the end (the stores answering); the
    // choice stays where it was. Another search starts from its first.
    function show() {
        const same = shownFor === at + " " + query, was = same && grid.currentIndex >= 0 && grid.currentIndex < cards.count ? cards.get(grid.currentIndex).key : ""
        shownFor = at + " " + query
        let kept = same && cards.count <= keys.length
        for (let i = 0; kept && i < cards.count; i++) kept = cards.get(i).key === keys[i]
        if (!kept) cards.clear()
        const more = keys.slice(cards.count).map(k => ({ key: k }))
        if (more.length) cards.append(more)
        if (!kept) {
            grid.toStart()
            const i = was ? keys.indexOf(was) : -1
            if (i > 0) grid.currentIndex = i
        }
        shows++
    }
    ListModel { id: cards }
    function entryOf(key) { return !key ? null : key[0] === "g" ? Backend.games.get(key.slice(2)) : offers[parseInt(key.slice(2))] || null }
    property int shows: 0
    readonly property string currentKey: shows >= 0 && grid.currentIndex >= 0 && grid.currentIndex < cards.count ? cards.get(grid.currentIndex).key : ""
    readonly property var current: { Backend.games.revision; return entryOf(currentKey) }
    readonly property bool mine: currentKey[0] === "g"

    function open(game, own) {
        if (!game) return
        if (own) shell.push(Qt.resolvedUrl("GameDetailPage.qml"), { shell: shell, gameId: game.id })
        else shell.push(Qt.resolvedUrl(game.port ? "PortPage.qml" : "StoreGamePage.qml"), { shell: shell, game: game,
            pane: { title: pane.title, rows: categories, at: at, pick: key => { view.shell.pop(); view.at = key } } })
    }

    Keys.onPressed: (event) => {
        if (keyboard.visible) return
        if (web && Buttons.is(event, Buttons.a)) { if (!event.isAutoRepeat) shell.openBrowser(query); event.accepted = true }
        else if (event.key === Buttons.y || !query && Buttons.is(event, Buttons.a)) { if (!event.isAutoRepeat) openKeyboard(); event.accepted = true }
        else if (event.key === Buttons.x && mine && !current.unsupported) {
            if (current.installed) shell.launch(current.id); else shell.install(current.id)
            event.accepted = true
        }
    }

    function toList() { pane.toCategories() }
    signal emptied()                   // closed with nothing to look for (tiers)
    PaneView {
        id: pane
        anchors.fill: parent
        focus: true
        title: qsTr("Search")
        halved: view.keys.length > 0
        info: !wide || !view.current ? null : view.mine
            ? { kicker: Format.madeFor(view.current), title: view.current.title, art: view.current.art, provider: view.current.provider, facts: Format.facts(view.current), about: view.current.description || "" }
            : { kicker: qsTr("Store"), title: view.current.title || "", art: view.current.art, facts: Format.offerFacts(view.current), about: view.current.description || "" }
        rows: view.categories
        at: view.at
        heading: !Theme.bladed && grid.activeFocus && view.current && view.current.title || view.categories.find(c => c.key === view.at).text
        detail: !view.query ? "" : view.web ? "“" + view.query + "”" : ["“" + view.query + "”", view.storesIn && view.loading ? qsTr("searching the stores…") : Format.games(view.keys.length),
                                    view.storesIn && view.failed ? qsTr("the stores can't be reached") : ""].filter(x => x).join(", ")
        hintsOn: !view.typing
        hints: view.web ? [{ button: "a", text: qsTr("Open") }, { button: "y", text: qsTr("Search") }, { button: "b", text: qsTr("Back") }]
             : !view.query ? [{ button: "a", text: qsTr("Search") }, { button: "b", text: qsTr("Back") }]
             : (!view.current ? [] : [{ button: "a", text: view.mine ? qsTr("Details") : view.current.port ? qsTr("Open") : qsTr("Buy options") }]
                .concat(view.mine && !view.current.unsupported ? [{ button: "x", text: view.current.installed ? qsTr("Play") : qsTr("Install") }] : []))
               .concat([{ button: "y", text: qsTr("Search") }, { button: "b", text: Nav.tiers ? qsTr("Back") : qsTr("Clear search") }])
        onOpened: key => view.at = key
        onBack: () => { if (Nav.tiers || !view.typed) return false;   // (in tiers B leads out as anywhere)
                         view.typed = ""; return true }

        BlockGrid {
            id: grid
            focus: true
            clip: true
            model: cards
            delegate: Item {
                id: cell
                required property string key
                required property int index
                readonly property bool own: key[0] === "g"
                readonly property var entry: { Backend.games.revision; return view.entryOf(key) || ({}) }
                readonly property var offer: own ? ({ tag: "", price: "", deal: false }) : Format.offerTag(entry)
                readonly property var job: own && view.shell ? view.shell.jobFor(entry.id) : null
                width: grid.cellWidth
                height: grid.cellHeight
                z: cover.selected ? 2 : 1
                BlockCard {
                    id: cover
                    anchors.centerIn: parent
                    width: grid.cardWidth
                    height: grid.cardHeight
                    readonly property var pictures: cell.entry.art || ({})
                    art: cell.own ? pictures : ({ cover: pictures.cover || pictures.wide || "" })
                    title: cell.entry.title || ""
                    // Whose it is, only where both are together.
                    tag: !cell.own ? cell.offer.tag : Busy.text("install:" + cell.entry.id) || (cell.entry.driveDisconnected ? qsTr("Drive unplugged")
                         : cell.entry.unsupported ? qsTr("Unsupported") : view.at !== "all" ? "" : cell.entry.installed ? qsTr("Installed") : qsTr("Owned"))
                    deal: cell.offer.deal
                    price: cell.offer.price
                    progress: cell.job ? cell.job.progress : -2
                    selected: cell.GridView.isCurrentItem && grid.activeFocus
                    onActivated: { grid.currentIndex = cell.index; grid.forceActiveFocus(); view.open(cell.entry, cell.own) }
                }
            }
            Keys.onPressed: (event) => {
                if (Nav.fromGrid(grid, grid.columns, event, pane.toCategories)) return
                Sounds.step(grid, event)
                if (Buttons.is(event, Buttons.a) && view.current) { view.open(view.current, view.mine); event.accepted = true }
            }
            Grid {   // empty cards until the stores answer (no pop-in)
                parent: grid.contentItem
                visible: view.storesIn && view.loading && view.query !== "" && grid.count === 0
                columns: grid.columns
                Repeater {
                    model: 15
                    Item { width: grid.cellWidth; height: grid.cellHeight
                           Placeholder { anchors.centerIn: parent; shape: "card"; width: grid.cardWidth; height: grid.cardHeight } }
                }
            }
        }
        Notice {
            anchors.centerIn: parent
            visible: !view.typing && (!view.query || !view.keys.length && !(view.storesIn && view.loading))
            text: view.web ? view.query ? qsTr("Search the web for “%1”").arg(view.query) : qsTr("Open the web browser")
                 : view.query ? qsTr("Nothing found for “%1”").arg(view.query) : qsTr("Search your games and every store")
        }
    }

    // The results above stay in view while typing.
    Rectangle {
        visible: keyboard.visible
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; top: field.top; topMargin: -120 }
        gradient: Gradient {
            GradientStop { position: 0.0; color: "transparent" }
            GradientStop { position: 0.35; color: Theme.scrim }
            GradientStop { position: 1.0; color: Theme.scrim }
        }
    }
    Rectangle {
        id: field
        visible: keyboard.visible
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 }
        width: 1100
        height: 84
        radius: Theme.pill(height)
        color: Theme.background
        border.color: Theme.hard ? Theme.text : Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: view.typed ? view.typed + "▏" : qsTr("Search your games and every store")
            textFormat: Text.PlainText
            color: view.typed ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: keyboard
        visible: false
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 147 }
        function done() {
            visible = false
            if (Nav.tiers && !view.typed) { view.emptied(); return }
            view.askStores(); pane.enter()
        }
        onTyped: (text) => view.typed += text
        onBackspace: view.typed = view.typed.slice(0, -1)
        onEnter: done()
        onClosed: done()
    }
}
