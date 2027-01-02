import QtQuick
import QtQuick.Effects
import QtCore
import Mudos

// Every store at once: Steam, Epic and GOG as one shop. Its front page is a
// spotlight on the headline offer (this week's free game, else the biggest
// deal), then a card per category (native versions, free to keep, deals, top
// sellers, new…) that opens it in full (StoreCategoryPage), and Search. Y
// searches every store together and the results fill a grid. A game that
// several stores sell is one card, with a dot per store; its page shows each
// store's price, and buying happens on the phone (a QR code).
// Used by the Store space (StoreTab) and the Store page (StorePage).
FocusScope {
    id: view
    property var shell
    property real sideMargin: Theme.margin    // between the edge and the first card
    property real bottomFade: 110             // soft bottom fade height (px)
    property real footRoom: 110               // below the category grid: the hints' band
    property var sections: []
    property string query: ""
    property var results: null       // null: not searching
    property bool loading: false
    property bool loaded: false
    property real loadedAt: 0
    property string error: ""
    property var unavailable: []
    property string homeRequest: ""
    property bool homeLoading: false
    property string typed: ""
    readonly property bool searching: results !== null
    readonly property bool typing: keyboard.visible || options.visible
    // Hard-edged: the categories are down the left (PaneView), and each fills
    // the right pane (covers, or wide tiles for what is free to keep).
    readonly property bool flat: Theme.panes
    // Or, if the player chose so (Options), what each store sells. (The stores'
    // lists say nothing of genres or how many can play.)
    property string groupBy: "categories"       // as saved: one no longer offered is the categories
    readonly property string grouping: groupings.some(g => g.value === groupBy) ? groupBy : "categories"
    readonly property var groupings: [{ value: "categories", text: qsTr("Categories") }, { value: "source", text: qsTr("Provider") }]
    Settings { category: "browser-store"; property alias groupBy: view.groupBy }
    function openOptions() {
        options.title = qsTr("Options")
        options.rows = [
            { label: qsTr("Group sidebar by"), value: groupings.find(g => g.value === grouping).text, current: grouping, choices: groupings,
              pick: v => { view.groupBy = v; if (!view.categoryRows.some(r => r.id === view.shelfId)) view.arrive() } },
            { label: qsTr("Search"), action: () => view.openKeyboard() },
            { label: qsTr("Refresh"), action: () => { if (!view.homeLoading) view.load(true) } },
        ]
        options.show()
    }
    readonly property var byStore: {
        const out = [], seen = {}
        for (const s of sections) for (const g of s.id === "ports" || s.id === "soon" || s.id === "apps" ? [] : s.items || [])
            for (const o of g.offers || []) {
                let row = out.find(r => r.store === o.store)
                if (!row) out.push(row = { id: "store:" + o.store, store: o.store, title: Format.providerName(o.store), items: [] })
                const key = o.store + "/" + o.id
                if (!seen[key]) { seen[key] = true; row.items.push(g) }
            }
        const order = ["steam", "epic", "gog"]
        return out.sort((a, b) => order.indexOf(a.store) - order.indexOf(b.store))
            .concat(sections.filter(s => (s.id === "ports" || s.id === "apps") && (s.items || []).length))
    }
    readonly property var categoryRows: {
        if (!flat) return []
        if (grouping === "source") return byStore.map(s => Object.assign({ key: s.id, text: s.title }, s))
        const order = ["deals", "free", "soon", "top", "new", "f2p"], at = s => s.id === "ports" ? 100 : s.id === "apps" ? 101 : order.includes(s.id) ? order.indexOf(s.id) : 50
        return sections.filter(s => (s.items || []).length).slice().sort((a, b) => at(a) - at(b)).map(s => Object.assign({ key: s.id, text: s.title }, s))
    }
    property string shelfId: ""
    readonly property int shelfAt: Math.max(0, categoryRows.findIndex(s => s.id === shelfId))
    readonly property var shelf: categoryRows[shelfAt] || ({ id: "", items: [] })
    readonly property bool tiled: !Theme.bladed && (shelf.id === "free" || shelf.id === "soon")
    function openShelf(id) {
        results = null
        query = ""
        shelfId = id
        covers.toStart()
        tiles.currentIndex = 0
    }
    function arrive() { if (categoryRows.length) openShelf(categoryRows[0].id) }
    readonly property Item opening: flat ? flatFront : front
    readonly property var current: flat && !searching ? (shelf.items[tiled ? tiles.currentIndex : covers.currentIndex] || null) : searching
        ? (grid.currentIndex >= 0 && results.length ? results[grid.currentIndex] : null)
        : (front.onSpot && spot ? spot.game : null)
    readonly property var hints: typing ? [] : (current ? [{ button: "a", text: (current.port || current.appStore) ? qsTr("Open") : qsTr("Buy options") }]
                                                : !searching && sections.length ? [{ button: "a", text: qsTr("Open") }] : [])
        .concat(!searching ? [{ button: "x", text: homeLoading ? qsTr("Refreshing…") : (unavailable.length || error) ? qsTr("Retry") : qsTr("Refresh") }] : [])
        .concat(flat && !searching ? [{ button: "start", text: qsTr("Options") }] : [])
        .concat([{ button: "y", text: qsTr("Search") }])
        .concat(searching ? [{ button: "b", text: qsTr("Clear search") }] : flat ? [{ button: "b", text: qsTr("Back") }] : [])

    // Progress (store.homeProgress) brings only the shelves that changed,
    // and every shelf's id in order: the rest are the ones it sent before.
    property var shelves: ({})
    function applyProgress(p) {
        if (!p.order) { applyHome(p); return }
        for (const s of p.sections || []) shelves[s.id] = s
        applyHome({ sections: p.order.map(id => shelves[id]).filter(s => !!s), unavailable: p.unavailable })
    }
    function isExpired(iso) {
        if (!iso) return false
        const t = Date.parse(iso)
        return !isNaN(t) && t <= Date.now()
    }
    function isStale() {
        if (!loaded || sections.length === 0 || (Date.now() - loadedAt >= 30 * 60 * 1000)) return true
        const free = sections.find(x => x.id === "free")
        if (free && (free.items || []).some(it => (it.offers || []).some(o => o.freeToKeep && isExpired(o.until))))
            return true
        const soon = sections.find(x => x.id === "soon")
        if (soon && (soon.items || []).some(it => it.freeFrom && isExpired(it.freeFrom)))
            return true
        return false
    }
    function applyHome(r) {
        // the chosen category stays chosen as the stores answer one by one
        const was = (sections[categories.currentIndex] || {}).id
        const search = sections.length > 0 && categories.currentIndex >= sections.length
        // The daemon's port sections (bring your game, console classics) are
        // one category here: Recomps & Ports, first.
        const all = r.sections || []
        const ports = all.filter(x => String(x.id).startsWith("ports"))
        const rest = all.filter(x => !String(x.id).startsWith("ports"))
        const merged = ports.length ? [{ id: "ports", title: qsTr("Ports and recomps"),
                                         items: [].concat(...ports.map(x => x.items || [])) }] : []
        sections = merged.concat(rest)
        unavailable = r.unavailable || []
        loadedAt = Date.now()
        syncCards()
        const index = search ? sections.length : sections.findIndex(s => s.id === was)
        categories.currentIndex = Math.max(0, index)
    }
    // ---- the category cards, kept in place (no pop-in) -------------------------
    // One entry per card, by key: as the stores answer one by one, a card
    // that is there already keeps its delegate (its art is not reloaded) and a
    // new one takes the place of an empty card. Until the stores answer, the
    // grid shows as many empty cards as it had last time (remembered), so it
    // has its final shape from the start.
    ListModel { id: cardModel }
    property Settings remembered: Settings { category: "store"; property int cards: 8 }
    readonly property var cardKeys: {
        const keys = sections.map(x => String(x.id))
        if (homeLoading)
            for (let i = keys.length; i < remembered.cards - 1; i++) keys.push("wait-" + i)
        keys.push("search")
        return keys
    }
    function syncCards() {
        const keys = cardKeys
        for (let i = 0; i < keys.length; i++) {
            if (i < cardModel.count && cardModel.get(i).key === keys[i]) continue
            let j = -1
            for (let k = i + 1; k < cardModel.count; k++) if (cardModel.get(k).key === keys[i]) { j = k; break }
            if (j >= 0) cardModel.move(j, i, 1)
            else if (i < cardModel.count && String(cardModel.get(i).key).startsWith("wait-")) cardModel.set(i, { key: keys[i] })
            else cardModel.insert(i, { key: keys[i] })
        }
        while (cardModel.count > keys.length) cardModel.remove(cardModel.count - 1)
        // Empty cards go in ahead of Search: the selection stays on the first.
        if (!sections.length) categories.currentIndex = 0
        if (!homeLoading && sections.length) remembered.cards = keys.length
    }
    onCardKeysChanged: syncCards()
    function cardFor(key) {
        if (key === "search") return { search: true, title: qsTr("Search"), line: qsTr("Every store at once"), items: [] }
        const x = sections.find(s => String(s.id) === key)
        return x ? { id: x.id, title: x.title, items: x.items, line: categoryLine(x) } : { wait: true, title: "", line: "", items: [] }
    }

    function load(force) {
        if (homeLoading) return
        force = !!force
        const initial = !view.loaded || view.sections.length === 0
        homeLoading = true
        if (initial) shelves = ({})
        error = ""
        homeRequest = String(Date.now()) + String(Math.random())
        const request = homeRequest
        Backend.call("store.home", { requestId: initial ? request : "", force: force }, (r, err) => {
            if (view.homeRequest !== request) return
            view.homeLoading = false
            view.loaded = true
            if (err) { view.error = err; return }
            view.applyHome(r)
        })
    }
    function search(text) {
        query = text.trim()
        if (!query) { clearSearch(); return }
        loading = true
        // The results' page at once, its cards empty until they come.
        results = []
        grid.forceActiveFocus()
        const asked = query
        Backend.call("store.search", { query: query }, (r, err) => {
            if (view.query !== asked) return
            view.loading = false
            if (err) { view.shell.toast(err, "bad"); view.clearSearch(); return }
            view.results = r.items || []
            grid.currentIndex = 0
            grid.positionViewAtBeginning()
            grid.forceActiveFocus()
            Motion.cue("regroup", { direction: "diagonal" })
        })
    }
    function clearSearch() {
        results = null
        query = ""
        opening.forceActiveFocus()
    }
    function openKeyboard() {
        typed = query
        keyboard.visible = true
        keyboard.forceActiveFocus()
    }
    function open(game) {
        if (!game) return
        const target = game.appStore ? "StoreAppPage.qml" : (game.port ? "PortPage.qml" : "StoreGamePage.qml")
        view.shell.push(Qt.resolvedUrl(target), Object.assign({ shell: view.shell, game: game },
            flat ? { pane: { title: pane.title, rows: categoryRows, at: pane.at, pick: id => { view.shell.pop(); view.openShelf(id) } } } : {}))
    }
    // Which ports' games are at hand changed: their shelves again.
    Connections {
        target: Backend
        function onNotification(method, params) {
            if (method === "store.homeProgress" && (!view.loaded || view.sections.length === 0)
                && params.requestId === view.homeRequest && view.homeLoading)
                view.applyProgress(params)
            if (method === "store.changed" && view.loaded && !view.homeLoading)
                view.load(false)
            if (method === "network.changed" && params && params.online && view.visible && view.loaded
                && !view.homeLoading && (view.isStale() || view.unavailable.length || view.error))
                view.load(false)
            if (view.loaded && !view.homeLoading && (method === "romm.indexChanged" || method === "ports.changed"
                                                 || method === "companion.fulfilled")) view.load(false)
        }
    }
    // The shops are visited the first time the view is shown, and refreshed when stale.
    onVisibleChanged: if (visible && !homeLoading && isStale()) load(false)
    Component.onCompleted: if (visible) load(false)

    Keys.onPressed: (event) => {
        if (keyboard.visible || options.visible) return
        if (flat && event.key === Buttons.start) { openOptions(); event.accepted = true }
        else if (event.key === Buttons.y) { openKeyboard(); event.accepted = true }
        else if (!searching && event.key === Buttons.x) { if (!homeLoading) load(true); event.accepted = true }
        else if (searching && (event.key === Buttons.x || Buttons.is(event, Buttons.b))) { clearSearch(); event.accepted = true }
    }

    // ---- the front page: a spotlight, then a card per category -----------------
    // The headline offer: this week's free game, else the biggest deal, else
    // the top seller, else the first game of the first category.
    readonly property var spot: {
        const sec = id => view.sections.find(x => x.id === id)
        const first = id => { const x = sec(id); return x && x.items.length ? x.items[0] : null }
        const best = g => { const o = g.offers || []; return o.find(x => x.store === g.best) || o[0] || {} }
        const freeSec = sec("free")
        let g = freeSec ? (freeSec.items || []).find(it => {
            const o = best(it)
            return o.freeToKeep ? !view.isExpired(o.until) : !(it.offers || []).some(x => x.freeToKeep && view.isExpired(x.until))
        }) || null : null
        if (g) {
            const o = best(g)
            return { game: g, kicker: freeSec.title,
                     facts: [{ icon: "bag", text: qsTr("Free on %1").arg(Format.providerName(o.store)) },
                             { icon: "calendar", text: o.until ? qsTr("Until %1").arg(Format.date(new Date(o.until))) : "" }] }
        }
        g = first("deals")
        if (g) {
            const o = best(g)
            return { game: g, kicker: qsTr("Deal"),
                     facts: [{ icon: "tag", text: qsTr("%1% off").arg(Format.number(g.discount || o.discount || 0)) },
                             { icon: "cart", text: o.original ? qsTr("%1, was %2").arg(o.price || "").arg(o.original) : o.price || "" },
                             { icon: "bag", text: o.store ? Format.providerName(o.store) : "" }] }
        }
        g = first("top")
        if (g) return { game: g, kicker: qsTr("Top seller"), facts: [{ icon: "cart", text: best(g).price || "" }] }
        const any = view.sections.find(x => x.items.length)
        return any ? { game: any.items[0], kicker: any.title, facts: [{ icon: "cart", text: best(any.items[0]).price || "" }] } : null
    }
    // What a category's card says under its name.
    function categoryLine(sec) {
        const items = sec.items || [], n = items.length
        if (sec.id === "apps")
            return n === 1 ? qsTr("1 app") : qsTr("%1 apps").arg(Format.number(n))
        const count = n === 1 ? qsTr("1 game") : qsTr("%1 games").arg(Format.number(n))
        if (sec.id === "deals") {
            const most = Math.max(0, ...items.map(g => g.discount || 0))
            return most > 0 ? qsTr("Up to %1% off").arg(most) : count
        }
        if (sec.id === "soon" && n && items[0].freeFrom)
            return qsTr("Free from %1").arg(Format.date(new Date(items[0].freeFrom)))
        return count
    }
    function openCategory(i) {
        view.shell.push(Qt.resolvedUrl("StoreCategoryPage.qml"), { shell: view.shell, sections: view.sections, section: i })
    }

    FocusScope {
        id: front
        anchors.fill: parent
        // Shown from the start, in its final shape: empty cards and an empty
        // spotlight until the stores answer (no pop-in).
        visible: !view.flat && !view.searching && (view.sections.length > 0 || view.homeLoading)
        focus: !view.searching && !view.flat
        readonly property bool onSpot: spotlight.activeFocus

        Halo { target: note; visible: note.visible }
        Text {   // stores that could not be reached
            id: note
            // In the foot, beside the hints: it never pushes the page down.
            x: view.sideMargin
            width: Math.min(parent.width * 0.5, parent.width - 2 * view.sideMargin)
            y: parent.height - view.footRoom / 2 - height / 2 - 4
            visible: view.unavailable.length > 0 || !!view.error
            text: view.error || qsTr("Unavailable: %1. Press X to retry.").arg(view.unavailable.join(", "))
            wrapMode: Text.WordWrap   // wrapped, never shrunk or cut (OBS-12)
            maximumLineCount: 2
            elide: Text.ElideRight
            color: Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textSmall
        }

        Spotlight {
            id: spotlight
            focus: !!view.spot
            // Its room is kept while the stores answer (an empty spotlight);
            // only if none of them has a game at all does it go.
            visible: !!view.spot || view.homeLoading
            waiting: view.homeLoading
            x: view.sideMargin
            y: 12
            width: parent.width - 2 * view.sideMargin
            height: visible ? 340 : 0
            game: view.spot ? view.spot.game : null
            kicker: view.spot ? view.spot.kicker : ""
            facts: view.spot ? view.spot.facts : []
            onChosen: view.open(view.spot.game)
            Keys.onDownPressed: categories.forceActiveFocus()
        }

        // The categories as a grid as wide as the spotlight, four across (three
        // where the page is narrow: Blades, between its edges), its
        // rows sharing the height left under it (no sideways scrolling).
        GridView {
            id: categories
            focus: !view.spot
            interactive: false
            x: spotlight.x - gap / 2
            width: spotlight.width + gap
            y: spotlight.y + spotlight.height + (spotlight.visible ? 32 : 0) - gap / 2
            height: Math.max(0, parent.height - y - view.footRoom + gap / 2)
            readonly property real gap: Theme.cardGap
            readonly property int columns: width / 4 - gap < 340 ? 3 : 4
            // Rows as many as last time (remembered): the cards keep their size
            // as the stores answer.
            readonly property int rows: Math.max(1, Math.ceil(Math.max(cardModel.count, view.remembered.cards) / columns))
            cellWidth: width / columns
            cellHeight: Math.min(260, height / rows)
            model: cardModel
            keyNavigationEnabled: true
            CardLens { id: catLens; view: categories }
            delegate: Item {
                readonly property Item lensTarget: catCard
                id: slot
                required property string key
                required property int index
                readonly property var modelData: view.cardFor(key)
                width: categories.cellWidth
                height: categories.cellHeight
                Placeholder {   // a store still to answer
                    visible: !!slot.modelData.wait
                    shape: "card"
                    anchors.centerIn: parent
                    width: parent.width - categories.gap
                    height: parent.height - categories.gap
                }
                StoreCategoryCard {
                    id: catCard
                    visible: !slot.modelData.wait
                    lensed: catLens.wanted
                    anchors.centerIn: parent
                    width: parent.width - categories.gap
                    height: parent.height - categories.gap
                    title: slot.modelData.title
                    line: slot.modelData.line
                    items: slot.modelData.items
                    search: !!slot.modelData.search
                    selected: categories.activeFocus && slot.index === categories.currentIndex
                    onActivated: { categories.currentIndex = slot.index; categories.forceActiveFocus(); categories.activate() }
                }
            }
            function activate() {
                const c = currentIndex >= 0 && currentIndex < cardModel.count ? view.cardFor(cardModel.get(currentIndex).key) : null
                if (!c || c.wait) return
                if (c.search) view.openKeyboard()
                else view.openCategory(currentIndex)
            }
            Keys.onPressed: (event) => {
                Sounds.step(categories, event)
                if (Buttons.is(event, Buttons.a)) { activate(); event.accepted = true }
                else if (event.key === Qt.Key_Up && spotlight.visible && currentIndex < columns) { spotlight.forceActiveFocus(); event.accepted = true }
            }
        }
    }

    function toList() { pane.toCategories() }
    PaneView {
        id: pane
        visible: view.flat
        focus: view.flat
        anchors.fill: parent
        title: qsTr("Store")
        halved: true
        info: !wide || !view.current ? null : ({
            kicker: view.current.appStore ? (view.current.appKind === "apk" ? qsTr("Android APK") : qsTr("Flathub"))
                  : view.current.port ? qsTr("Native version") : heading,
            title: view.current.title || "",
            art: view.current.art,
            facts: view.current.appStore
                   ? [{ icon: "bag", text: view.current.appKind === "apk" ? qsTr("Android APK") : qsTr("Flathub") },
                      { icon: "tools", text: view.current.category || "" },
                      { icon: "check", text: view.current.installed ? qsTr("Installed") : "", tone: "good" }]
                   : Format.offerFacts(view.current),
            about: view.current.appStore ? (view.current.summary || "") : (view.current.description || "")
        })
        rows: view.categoryRows
        at: view.searching ? "" : view.shelf.id
        // In the covers, the chosen game's name.
        heading: !Theme.bladed && (covers.activeFocus || grid.activeFocus) && view.current && view.current.title || (!view.searching ? view.shelf.title || "" : qsTr("Search"))
        detail: !view.searching || !view.query ? "" : view.loading ? qsTr("Searching for “%1”…").arg(view.query) : Format.games(view.results.length)
        hints: view.hints
        hintsOn: !view.typing
        onOpened: key => view.openShelf(key)
        onBack: () => { if (!view.searching) return false; view.clearSearch(); return true }
    }
    FocusScope {
        id: flatFront
        parent: view.flat ? pane.slot : view
        anchors.fill: parent
        visible: view.flat && !view.searching
        focus: view.flat && !view.searching
        ListView {
            id: tiles
            readonly property int many: Math.max(1, Math.min(3, count))
            visible: view.tiled
            focus: view.tiled
            x: 24
            width: 1332                  // the chosen one's shadow shows past its edge
            height: parent.height - 24
            clip: true
            bottomMargin: 12
            spacing: 36
            model: view.tiled ? view.shelf.items : []
            preferredHighlightBegin: topMargin
            preferredHighlightEnd: height - bottomMargin
            highlightRangeMode: ListView.ApplyRange
            highlightMoveDuration: Theme.normal
            delegate: FreeTile {
                required property var modelData
                required property int index
                width: tiles.width - 12
                height: (tiles.height - 12 - (tiles.many - 1) * 36) / tiles.many
                game: modelData
                selected: ListView.isCurrentItem && tiles.activeFocus
                onActivated: { tiles.currentIndex = index; view.open(modelData) }
            }
            Keys.onPressed: (event) => {
                if (event.key === Qt.Key_Left) return
                Sounds.step(tiles, event)
                if (Buttons.is(event, Buttons.a)) { view.open(view.current); event.accepted = true }
            }
        }
        BlockGrid {
            id: covers
            foot: Theme.bladed ? 0 : 48
            visible: !view.tiled && (count > 0 || view.homeLoading)
            focus: !view.tiled
            clip: true
            model: view.flat && !view.tiled ? view.shelf.items : []
            delegate: storeBlock
            Keys.onPressed: (event) => {
                if (Nav.fromGrid(covers, covers.columns, event, pane.toCategories)) return
                Sounds.step(covers, event)
                if (Buttons.is(event, Buttons.a)) { view.open(view.current); event.accepted = true }
            }
            Grid {   // empty cards until the stores answer (no pop-in)
                parent: covers.contentItem
                visible: view.homeLoading && covers.count === 0
                columns: covers.columns
                Repeater {
                    model: 21
                    Item { width: covers.cellWidth; height: covers.cellHeight
                           Placeholder { anchors.centerIn: parent; shape: "card"; width: covers.cardWidth; height: covers.cardHeight } }
                }
            }
        }
    }
    Component {
        id: storeBlock
        Item {
            id: blockCell
            required property var modelData
            required property int index
            readonly property var offer: Format.offerTag(modelData)
            width: GridView.view ? GridView.view.cellWidth : 0
            height: GridView.view ? GridView.view.cellHeight : 0
            z: block.selected ? 2 : 1
            BlockCard {
                id: block
                anchors.centerIn: parent
                readonly property var fit: blockCell.GridView.view ? blockCell.GridView.view.fit : null
                width: fit ? fit.cardWidth : 0
                height: fit ? fit.cardHeight : 0
                foot: Theme.bladed ? 0 : 48
                art: ({ cover: (blockCell.modelData.art || {}).cover || (blockCell.modelData.art || {}).wide || "" })
                title: blockCell.modelData.title || ""
                tag: blockCell.modelData.appStore
                     ? (blockCell.modelData.installed ? qsTr("Installed")
                        : blockCell.modelData.appKind === "apk" ? qsTr("APK") : qsTr("Flatpak"))
                     : blockCell.offer.tag
                deal: blockCell.modelData.appStore ? false : blockCell.offer.deal
                price: blockCell.modelData.appStore ? "" : blockCell.offer.price
                selected: blockCell.GridView.isCurrentItem && blockCell.GridView.view.activeFocus
                onActivated: { blockCell.GridView.view.currentIndex = blockCell.index; view.open(blockCell.modelData) }
            }
        }
    }

    // ---- search results: a grid that fits the view -----------------------------
    // Search results scroll in a band above the hints: a card on its way out
    // is cut at the band's edge, never drawn over the tabs or the hints.
    Item {
        id: resultsBand
        parent: view.flat ? pane.slot : view
        clip: true
        anchors { fill: parent; topMargin: view.flat ? -grid.fit.gapY / 2 : 0; bottomMargin: view.flat ? 0 : view.footRoom - 8 }
        visible: view.searching
    GridView {
        id: grid
        // Under its heading, as many whole rows as the Library's.
        readonly property var fit: view.flat ? Ui.paneFit(pane.slot.width, 48, pane.slot.height)
                                 : Ui.gridFit(resultsBand.width - 2 * view.sideMargin, resultsBand.height - 56, Theme.cardGap)
        x: Theme.bladed ? 0 : (view.flat ? 24 : view.sideMargin) - fit.gapX / 2
        width: fit.width
        height: Theme.bladed ? Ui.wholeRows(parent.height, activeFocus) : parent.height
        readonly property int headRoom: view.flat ? 0 : 56      // its heading
        visible: view.searching
        focus: view.searching
        model: view.results || []
        cellWidth: fit.cellWidth
        cellHeight: fit.cellHeight
        keyNavigationEnabled: true
        bottomMargin: Theme.bladed ? 44 : view.flat ? Ui.rest(height, cellHeight) : 0
        highlightRangeMode: GridView.ApplyRange
        preferredHighlightBegin: headRoom
        preferredHighlightEnd: Math.max(headRoom + cellHeight, height - bottomMargin)
        highlightMoveDuration: Theme.normal
        cacheBuffer: 1200
        header: Item {
            width: grid.width
            height: grid.headRoom
            visible: !view.flat       // the pane's title says it
            Halo { target: resultsFor }   // a label: a soft glow behind it
            Text {
            id: resultsFor
            width: grid.width
            height: 56
            leftPadding: grid.fit.gapX / 2
            verticalAlignment: Text.AlignVCenter
            text: view.loading ? qsTr("Searching for “%1”…").arg(view.query)
                  : view.results && view.results.length ? qsTr("Results for “%1”").arg(view.query) : qsTr("Nothing found for “%1”").arg(view.query)
            color: Theme.text
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Math.round(Theme.textSmall * 0.8)
            elide: Text.ElideRight
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            font.weight: Font.DemiBold
        }
        }
        CardLens { id: resultLens; view: grid }
        // Empty cards while the stores are searched (no pop-in).
        Grid {
            parent: grid.contentItem
            visible: view.loading && grid.count === 0
            y: grid.headRoom
            columns: grid.fit.columns
            Repeater {
                model: grid.fit.columns * grid.fit.rows
                Item {
                    width: grid.cellWidth
                    height: grid.cellHeight
                    Placeholder {
                        anchors.centerIn: parent
                        shape: "card"
                        width: grid.fit.cardWidth
                        height: grid.fit.cardHeight
                    }
                }
            }
        }
        delegate: view.flat ? storeBlock : resultPlain
        Component {
        id: resultPlain
        Item {
            readonly property Item lensTarget: resultCard
            required property var modelData
            required property int index
            // Never clipped (docs/themes/README.md): shown while all of it is in view.
            opacity: Ui.fits(y, height, grid.contentY, grid.height) ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fast } }
            width: grid.cellWidth
            height: grid.cellHeight
            StoreCard {
                id: resultCard
                lensed: resultLens.wanted
                anchors.centerIn: parent
                width: grid.fit.cardWidth
                height: grid.fit.cardHeight
                game: parent.modelData
                selected: grid.activeFocus && parent.index === grid.currentIndex
            }
        }
        }
        Keys.onPressed: (event) => {
            if (view.flat && Nav.fromGrid(grid, grid.fit.columns, event, pane.toCategories)) return
            Sounds.step(grid, event)
            if (Buttons.is(event, Buttons.a)) { view.open(view.current); event.accepted = true }
        }
    }
    }

    Notice {
        parent: resultsBand
        anchors.centerIn: parent
        visible: view.flat && view.searching && !view.loading && grid.count === 0 && !view.typing
        text: qsTr("Nothing found for “%1”").arg(view.query)
    }
    Notice {   // failed, or nothing at all (while loading: the empty cards)
        anchors.centerIn: parent
        visible: !view.searching && view.sections.length === 0 && !view.homeLoading
        text: view.error ? qsTr("Could not load the Store. Press X to retry.")
                : view.unavailable.length ? qsTr("Unavailable: %1. Press X to retry.").arg(view.unavailable.join(", "))
                : qsTr("No offers right now. Press Y to search every store.")
    }
    BusyDots {   // a search or background refresh on its way, over what is shown
        anchors { right: parent.right; rightMargin: view.sideMargin; top: parent.top }
        visible: !view.flat && (view.searching && view.loading) || !view.flat && (view.homeLoading && view.loaded && view.sections.length > 0)
    }

    Rectangle {
        visible: view.flat && keyboard.visible
        anchors { fill: parent; topMargin: Theme.barHeight }
        color: Theme.fade("#000000", 0.8)
    }
    Rectangle {   // what is being typed
        visible: keyboard.visible
        z: 5
        anchors { horizontalCenter: parent.horizontalCenter; bottom: keyboard.top; bottomMargin: 24 - keyboard.height * (1 - keyboard.scale) }
        width: Math.min(parent.width - 2 * view.sideMargin, 1100)
        height: 84
        radius: Theme.pill(84)
        color: Theme.background
        border.color: Theme.hard ? Theme.text : Theme.accent
        border.width: 2
        Text {
            anchors { fill: parent; leftMargin: 28; rightMargin: 28 }
            verticalAlignment: Text.AlignVCenter
            text: view.typed ? view.typed + "▏" : qsTr("Search every store")
            color: view.typed ? Theme.text : Theme.textDim
            font.family: Theme.font
            font.pixelSize: Theme.textLarge
            elide: Text.ElideLeft
        }
    }
    OnScreenKeyboard {
        id: keyboard
        visible: false
        z: 5
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: view.flat ? 147 : 0 }
        // never wider than the room it is in
        scale: Math.min(1, view.width / width)
        transformOrigin: Item.Bottom
        function close() { visible = false; (view.searching ? grid : view.opening).forceActiveFocus() }
        onTyped: (text) => view.typed = view.typed + text
        onBackspace: view.typed = view.typed.slice(0, -1)
        onEnter: { close(); view.search(view.typed) }
        onClosed: close()
    }
    OptionsSheet { id: options; anchors.fill: parent; returnFocus: view.searching ? grid : view.opening }
}
